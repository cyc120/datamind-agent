"""Private, immutable-per-page PDF parsing checkpoints.

The final document is still published only after all pages and the parse contract
have completed. Checkpoints are temporary, untrusted local data, never evidence on
their own. Each entry is keyed by the source digest and parser/runtime configuration,
and is committed by atomic replacement under a per-page interprocess lock.
"""
from __future__ import annotations

import portalocker
import contextlib
import contextvars
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import sys
import tempfile

from datamind.cache_paths import model_dir, cache_root

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = cache_root() / 'checkpoints/pdf'
FORMAT_VERSION = 'pdf-page-checkpoint-v2'
MAX_PAGE_BYTES = 16 * 1024 * 1024
MAX_PAGES = 10000
_REPORTER = contextvars.ContextVar('pdf_checkpoint_progress_reporter', default=None)


@contextlib.contextmanager
def progress_reporter(callback):
    """Install a process-local progress callback for the currently claimed job.

    The caller owns generation fencing. Reporting failures must never turn an otherwise
    successful page parse into a failure; only source-free integer metadata travels.
    """
    token = _REPORTER.set(callback)
    try:
        yield
    finally:
        _REPORTER.reset(token)


def report_progress(cache, completed_pages, total_pages, *, state='in_progress', final=False):
    reporter = _REPORTER.get()
    if reporter is None:
        return
    if (type(completed_pages) is not int or type(total_pages) is not int
            or not 0 <= completed_pages <= total_pages <= MAX_PAGES
            or state not in ('in_progress', 'complete')):
        raise ValueError('PDF_CHECKPOINT_PROGRESS_INVALID')
    progress = {'completed_pages': completed_pages, 'total_pages': total_pages,
                'state': state, 'identity': cache.identity_hash,
                'parser_version': cache.identity['parser_version'], '_final': bool(final)}
    try:
        reporter(progress)
    except Exception:
        # Progress is descriptive only and can be retried at the next page boundary.
        pass


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def _digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def current_settings():
    """Capture all locally installed OCR/table models and relevant runtime versions."""
    versions = {}
    for name in ('PyMuPDF', 'pymupdf-layout', 'rapidocr', 'onnxruntime', 'opencv-python',
                 'opencv-python-headless', 'rapid-table', 'numpy', 'Pillow'):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    paths = []
    rapid_models = []
    try:
        spec = importlib.util.find_spec('rapidocr')
        if spec and spec.origin:
            package = Path(spec.origin).parent
            rapid_models = sorted((package / 'models').glob('*.onnx'))
            paths.extend(rapid_models)
            paths.extend([package / 'config.yaml', package / 'default_models.yaml'])
    except (ImportError, ValueError, AttributeError):
        pass
    paths.extend(sorted(model_dir('ocr_models').glob('*.onnx')))
    models = []
    for path in paths:
        if path.is_file():
            try:
                models.append({'name': path.name, 'sha256': _digest(path)})
            except OSError:
                # A changing/unreadable model must not share a reusable cache key.
                models.append({'name': path.name, 'sha256': None})
    return {'format': FORMAT_VERSION, 'versions': versions, 'models': models,
            'python': list(sys.version_info[:3]), 'machine': platform.machine(), 'system': platform.system(),
            'fingerprint_complete': versions['rapidocr'] is None or bool(rapid_models)}


class PageCheckpoints:
    def __init__(self, source_sha256, parser_version, *, document_id, root=None, settings=None):
        if not isinstance(source_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', source_sha256):
            raise ValueError('PDF_CHECKPOINT_SOURCE_INVALID')
        if not isinstance(parser_version, str) or not parser_version or len(parser_version) > 128:
            raise ValueError('PDF_CHECKPOINT_VERSION_INVALID')
        if not isinstance(document_id, str) or not document_id or len(document_id) > 64:
            raise ValueError('PDF_CHECKPOINT_DOCUMENT_INVALID')
        self.identity = {'source_sha256': source_sha256, 'parser_version': parser_version,
                         'document_id': document_id,
                         'settings': current_settings() if settings is None else settings}
        self.identity_hash = hashlib.sha256(_json(self.identity)).hexdigest()
        self.managed = root is None
        self.directory = (cache_root() / 'checkpoints/pdf' if self.managed else Path(root)) / self.identity_hash
        self.legacy = cache_root() / 'pdf_page_checkpoints' / self.identity_hash if self.managed else None

    def lease(self):
        from datamind.cache import using
        if not self.managed:
            return contextlib.nullcontext()
        return using('pdf', self.identity_hash, self.identity['document_id'], self.identity['source_sha256'])

    @staticmethod
    def _validate_number(page):
        if type(page) is not int or not 1 <= page <= MAX_PAGES:
            raise ValueError('PDF_CHECKPOINT_PAGE_INVALID')

    def _path(self, page):
        self._validate_number(page)
        return self.directory / f'{page:06d}.json'

    def load(self, page):
        path = self._path(page)
        result = self._load_path(path, page)
        if result is None and self.legacy:
            return self._load_path(self.legacy / path.name, page)
        return result

    def _load_path(self, path, page):
        try:
            if not path.is_file() or path.stat().st_size > MAX_PAGE_BYTES:
                return None
            with path.open('rb') as stream:
                raw = stream.read(MAX_PAGE_BYTES + 1)
            if len(raw) > MAX_PAGE_BYTES:
                return None
            record = json.loads(raw)
            if (not isinstance(record, dict) or record.get('format') != FORMAT_VERSION
                    or record.get('identity') != self.identity_hash or record.get('page') != page
                    or not isinstance(record.get('payload'), dict)):
                return None
            if hashlib.sha256(_json(record['payload'])).hexdigest() != record.get('sha256'):
                return None
            return record['payload']
        except (OSError, ValueError, TypeError, RecursionError):
            return None

    def save(self, page, payload, *, validate=None):
        """Commit a complete page. A valid concurrent writer wins; never expose partial JSON."""
        path = self._path(page)
        if not isinstance(payload, dict):
            raise ValueError('PDF_CHECKPOINT_PAYLOAD_INVALID')
        raw_payload = _json(payload)
        record = _json({'format': FORMAT_VERSION, 'identity': self.identity_hash,
                        'page': page, 'payload': payload,
                        'sha256': hashlib.sha256(raw_payload).hexdigest()})
        if len(record) > MAX_PAGE_BYTES:
            raise ValueError('PDF_CHECKPOINT_PAGE_TOO_LARGE')
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = self.directory / f'{page:06d}.lock'
        with lock_path.open('a+b') as lock:
            os.chmod(lock_path, 0o600)
            portalocker.lock(lock, portalocker.LOCK_EX)
            existing = self.load(page)
            if existing is not None and (validate is None or validate(existing)):
                return
            fd, temporary = tempfile.mkstemp(prefix='.page-', suffix='.tmp', dir=self.directory)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(record)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, path)
            finally:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass

    def progress(self, total_pages):
        if type(total_pages) is not int or not 0 <= total_pages <= MAX_PAGES:
            raise ValueError('PDF_CHECKPOINT_PAGE_INVALID')
        return {'completed_pages': sum(self.load(page) is not None for page in range(1, total_pages + 1)),
                'total_pages': total_pages}


def checkpoint_progress(source_sha256, parser_version, total_pages, *, document_id, root=None, settings=None):
    """Read only validated page count; never return cached document text to callers."""
    cache = PageCheckpoints(source_sha256, parser_version, document_id=document_id, root=root, settings=settings)
    with cache.lease():
        return cache.progress(total_pages)
