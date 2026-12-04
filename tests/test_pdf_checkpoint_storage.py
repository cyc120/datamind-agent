"""Private page cache must not mix documents/configurations or expose partial writes."""
import concurrent.futures
import json
from pathlib import Path
import tempfile
import unittest

from ingestion.pdf_checkpoint import PageCheckpoints, checkpoint_progress


def write_page(root, value):
    cache = PageCheckpoints('a' * 64, 'test-parser', document_id='doc-a', root=root,
                            settings={'ocr': 'test-v1'})
    cache.save(1, {'text': value})
    return cache.load(1)


class PageCheckpointStorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def cache(self, document_id='doc-a', settings=None, version='test-parser'):
        return PageCheckpoints('a' * 64, version, document_id=document_id, root=self.root,
                               settings={'ocr': 'test-v1'} if settings is None else settings)

    def test_complete_pages_are_private_and_counted_without_returning_content(self):
        cache = self.cache()
        cache.save(1, {'blocks': [{'text': 'private'}]})
        self.assertEqual(cache.load(1)['blocks'][0]['text'], 'private')
        self.assertEqual(cache.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual((cache.directory / '000001.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual(checkpoint_progress('a' * 64, 'test-parser', 2, document_id='doc-a',
                         root=self.root, settings={'ocr': 'test-v1'}),
                         {'completed_pages': 1, 'total_pages': 2})

    def test_no_reuse_across_document_version_or_options(self):
        self.cache().save(1, {'blocks': []})
        self.assertIsNone(self.cache(document_id='doc-b').load(1))
        self.assertIsNone(self.cache(version='new-parser').load(1))
        self.assertIsNone(self.cache(settings={'ocr': 'other-v2'}).load(1))

    def test_corruption_is_ignored_and_rebuilt(self):
        cache = self.cache()
        cache.save(1, {'text': 'original'})
        path = cache.directory / '000001.json'
        data = json.loads(path.read_text())
        data['payload']['text'] = 'modified without matching digest'
        path.write_text(json.dumps(data))
        self.assertIsNone(cache.load(1))
        cache.save(1, {'text': 'recomputed'})
        self.assertEqual(cache.load(1), {'text': 'recomputed'})

    def test_concurrent_writers_publish_one_complete_page(self):
        with concurrent.futures.ProcessPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write_page, [str(self.root)] * 2, ['first', 'second']))
        self.assertEqual(results[0], results[1])
        self.assertIn(results[0], ({'text': 'first'}, {'text': 'second'}))


if __name__ == '__main__':
    unittest.main()
