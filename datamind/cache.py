"""Inspect parser storage or collect released artifacts: python -m datamind.cache --help."""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

import portalocker

from .cache_paths import ROOT, cache_root

DAY = 86400
MANAGED = {'formula': ('tmp/formula', DAY, 32), 'pdf': ('checkpoints/pdf', 30 * DAY, 64)}
PROTECTED = ('models', 'fastembed', 'ocr_models', 'formula_models', 'formula',
             'pdf_page_checkpoints', 'api')


def confined(root, path):
    return not root.is_symlink() and path.resolve() == root.resolve() / path.relative_to(root)


@contextmanager
def lock(root, name, *, shared=False, wait=True):
    # Stable lock inodes outside the removable directories. Stripes bound lifetime overhead.
    directory = root / '.locks'
    path = directory / name
    if not confined(root, path):
        raise ValueError('unsafe_lock_path')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        flags = portalocker.LOCK_SH if shared else portalocker.LOCK_EX
        portalocker.lock(stream, flags if wait else flags | portalocker.LOCK_NB)
        try:
            yield
        finally:
            portalocker.unlock(stream)


def stripe(path):
    return 'use-' + hashlib.sha256(str(path).encode()).hexdigest()[:2]


@contextmanager
def using(kind, identity, document, digest):
    root = cache_root()
    parent, _, length = MANAGED[kind]
    if not re.fullmatch('[0-9a-f]{%d}' % length, identity):
        raise ValueError('invalid_cache_identity')
    path = root / parent / identity
    with lock(root, stripe(path), shared=True):
        if not confined(root, path):
            raise ValueError('unsafe_cache_path')
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker = path / 'owner.json'
        with tempfile.NamedTemporaryFile(mode='w', dir=path, delete=False) as out:
            json.dump(dict(kind=kind, identity=identity, document=document, sha256=digest), out)
        os.replace(out.name, marker)
        try:
            yield path
        finally:
            if kind == 'formula':
                shutil.rmtree(path)
            else:
                marker.touch()


def formula_workspace(document, digest):
    return using('formula', uuid.uuid4().hex, document, digest)


@contextmanager
def job_guard(dsn, owner, cutoff, kind):
    """Hold the upload job row lock across the decision and deletion."""
    import psycopg2
    with closing(psycopg2.connect(dsn, connect_timeout=3)) as conn, conn, conn.cursor() as cur:
        cur.execute("""SELECT j.status, extract(epoch FROM j.finished_at), a.object_uri, a.sha256
                       FROM ingest_jobs j JOIN document_assets a USING(document_id)
                       WHERE j.document_id=%s AND j.job_type='upload_parse' FOR SHARE OF j,a NOWAIT""",
                    (owner['document'],))
        rows = cur.fetchall()
        reason = 'unknown_owner'
        if len(rows) == 1:
            status, finished, uri, digest = rows[0]
            if digest != owner['sha256']:
                reason = 'source_changed'
            elif status != 'succeeded' or not finished:
                reason = 'recoverable_job'
            elif kind == 'pdf' and float(finished) > cutoff:
                reason = 'recent_completion'
            else:
                source = (ROOT / (uri or '')).resolve()
                reason = 'source_unavailable'
                if source.is_relative_to(ROOT) and source.is_file():
                    with source.open('rb') as stream:
                        if hashlib.file_digest(stream, 'sha256').hexdigest() == digest:
                            reason = 'eligible'
        yield reason


def contents(path):
    """Account for regular files without following links, including nested links."""
    size = 0
    unsafe = path.is_symlink()
    if not unsafe:
        for directory, dirs, files in os.walk(path):
            for name in dirs + files:
                item = Path(directory) / name
                if item.is_symlink():
                    unsafe = True
                elif name in files:
                    size += item.stat().st_size
    return size, unsafe


def collect(dsn, *, apply=False, guard=job_guard):
    root = cache_root()
    now = time.time()
    report = dict(scanned_at=now, items=[], eligible_bytes=0, reclaimed_bytes=0, deleted=0)
    def record(category, reason, size=0, identity=None):
        report['items'].append(dict(category=category, reason=reason, bytes=size, identity=identity))
    if not root.exists():
        return report
    with lock(root, 'collection', wait=False):
        for name in PROTECTED:
            path = root / name
            if path.exists() or path.is_symlink():
                record(name, 'protected', contents(path)[0])
        for kind, (relative, ttl, length) in MANAGED.items():
            parent = root / relative
            if not confined(root, parent):
                record(kind, 'unsafe_path')
                continue
            if not parent.is_dir():
                continue
            for path in sorted(parent.iterdir()):
                size = 0
                try:
                    reason = 'unregistered'
                    if not re.fullmatch('[0-9a-f]{%d}' % length, path.name) or not confined(root, path):
                        record(kind, reason, identity=path.name)
                        continue
                    with lock(root, stripe(path), wait=False):
                        size, unsafe = contents(path)
                        marker = path / 'owner.json'
                        if unsafe or not marker.is_file() or marker.stat().st_size > 4096:
                            reason = 'unregistered'
                        elif marker.stat().st_mtime > now - ttl:
                            reason = 'recent_use'
                        else:
                            owner = json.loads(marker.read_text())
                            if (owner.get('kind') == kind and owner.get('identity') == path.name
                                    and isinstance(owner.get('document'), str)
                                    and re.fullmatch('[0-9a-f]{64}', owner.get('sha256', ''))):
                                with guard(dsn, owner, now - ttl, kind) as reason:
                                    if reason == 'eligible':
                                        report['eligible_bytes'] += size
                                        if apply:
                                            shutil.rmtree(path)
                                            report['deleted'] += 1
                                            report['reclaimed_bytes'] += size
                except portalocker.exceptions.LockException:
                    reason = 'in_use'
                except Exception as error:
                    reason = 'skipped_' + type(error).__name__
                record(kind, reason, size, path.name)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('inspect')
    mode = sub.add_parser('gc').add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    from datamind.agent import _write_dsn
    try:
        result = collect(_write_dsn(), apply=getattr(args, 'apply', False))
    except portalocker.exceptions.LockException:
        result = {'status': 'collector_busy'}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
