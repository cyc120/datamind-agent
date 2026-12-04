"""Exercise the parser/collector protocol entirely inside a disposable cache."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from datamind import cache, cache_paths
from ingestion.pdf_checkpoint import PageCheckpoints


@contextmanager
def released(*_):
    yield 'eligible'


class CacheLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, DATAMIND_CACHE_ROOT=str(self.root)))

    def test_model_precedence(self):
        old = self.root / 'fastembed'
        old.mkdir()
        self.assertEqual(cache_paths.model_dir('fastembed'), old)
        new = self.root / 'models/fastembed'
        new.mkdir(parents=True)
        self.assertEqual(cache_paths.model_dir('fastembed'), new)
        with patch.dict(os.environ, DATAMIND_EMBED_CACHE=str(old)):
            self.assertEqual(cache_paths.model_dir('fastembed'), old)

    def test_crashed_parser_and_dry_run_match(self):
        child = """from datamind.cache import formula_workspace
import os
with formula_workspace('doc', 'a'*64) as folder:
    (folder/'crop').write_bytes(b'pixels')
    os._exit(17)
"""
        self.assertEqual(subprocess.run([sys.executable, '-c', child]).returncode, 17)
        orphan, = (self.root / 'tmp/formula').iterdir()
        self.assertEqual(cache.collect(None, apply=True, guard=released)['deleted'], 0)
        os.utime(orphan / 'owner.json', (1, 1))
        with cache.formula_workspace('doc', 'a'*64) as active:
            self.assertNotEqual(orphan, active)
            os.utime(active / 'owner.json', (1, 1))
            # Hash stripes can collide; either outcome must protect the live process.
            report = cache.collect(None, guard=released)
            self.assertEqual(next(i for i in report['items'] if i['identity'] == active.name)['reason'], 'in_use')
        self.assertFalse(active.exists())
        offline = cache.collect('host=127.0.0.1 port=1', apply=True)
        self.assertEqual(offline['deleted'], 0)
        self.assertTrue(orphan.exists())
        dry = cache.collect(None, guard=released)
        applied = cache.collect(None, apply=True, guard=released)
        self.assertEqual(dry['items'], applied['items'])
        self.assertEqual(dry['eligible_bytes'], applied['reclaimed_bytes'])
        self.assertEqual(applied['deleted'], 1)

    def test_legacy_read_new_write_and_locked_checkpoint(self):
        params = dict(source_sha256='b'*64, parser_version='v1', document_id='doc', settings={})
        old = PageCheckpoints(**params, root=self.root / 'pdf_page_checkpoints')
        old.save(1, {'page': 1})
        current = PageCheckpoints(**params)
        with current.lease():
            self.assertEqual(current.load(1), {'page': 1})
            current.save(2, {'page': 2})
            self.assertFalse((old.directory / '000002.json').exists())
            os.utime(current.directory / 'owner.json', (1, 1))
            self.assertEqual(cache.collect(None, apply=True, guard=released)['deleted'], 0)
        os.utime(current.directory / 'owner.json', (1, 1))
        (current.directory / 'link').symlink_to(old.directory)
        self.assertEqual(cache.collect(None, apply=True, guard=released)['deleted'], 0)
        self.assertTrue(old.directory.exists())
