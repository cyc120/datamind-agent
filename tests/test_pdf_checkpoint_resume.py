"""A killed parser must resume only fully committed, validated PDF pages."""
import contextlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import pymupdf

from ingestion import ingest, pdf_checkpoint


def slow_parse(pdf_path, cache_root, image_root, audit_path):
    """Child process target; delay immediately after each durable page commit."""
    original = pdf_checkpoint.PageCheckpoints

    class TestCache(original):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, root=cache_root, **kwargs)

        def save(self, page, payload, *, validate=None):
            super().save(page, payload, validate=validate)
            with open(audit_path, 'a', encoding='utf-8') as output:
                output.write(str(page) + '\n')
                output.flush()
                os.fsync(output.fileno())
            time.sleep(1.7)

    with patch.object(pdf_checkpoint, 'current_settings', return_value={'models': [], 'versions': {}}), \
            patch.object(pdf_checkpoint, 'PageCheckpoints', TestCache), \
            patch.object(ingest, 'PAGE_IMG_DIR', Path(image_root)), \
            contextlib.redirect_stdout(__import__('sys').stderr):
        blocks, pages, detail = ingest.parse_pdf(Path(pdf_path), 'doc-checkpoint',
                                                 include_quality=True, checkpoint=True)
    return {'pages': pages, 'blocks': len(blocks), 'contract': detail['parse_contract']['validation'],
            'status': detail['parse_status']}


class PDFResumeTest(unittest.TestCase):
    def test_repeated_real_kills_resume_saved_pages_and_complete_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.pdf'
            with pymupdf.open() as doc:
                for page_no in range(8):
                    page = doc.new_page(width=400, height=400)
                    page.insert_text((20, 60), f'Page {page_no} contains enough native text to avoid OCR entirely.')
                doc.save(source)
            audit = root / 'audit.txt'
            args = [str(source), str(root / 'cache'), str(root / 'images'), str(audit)]
            program = ('import json,sys; from tests.test_pdf_checkpoint_resume import slow_parse; '
                       'print(json.dumps(slow_parse(*json.loads(sys.argv[1]))))')
            def launch():
                return subprocess.Popen([sys.executable, '-c', program, json.dumps(args)],
                    cwd=str(Path(__file__).resolve().parents[1]), stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, start_new_session=True)
            for target in range(1, 9):
                child = launch()
                try:
                    end = time.monotonic() + 15
                    while time.monotonic() < end:
                        saved = audit.read_text().splitlines() if audit.exists() else []
                        if len(saved) >= target:
                            break
                        self.assertIsNone(child.poll(), 'child exited before checkpoint was saved')
                        time.sleep(.02)
                    else:
                        self.fail('child did not commit its next page before the deadline')
                    os.killpg(child.pid, signal.SIGKILL)
                    child.communicate(timeout=5)
                    self.assertNotEqual(child.returncode, 0)
                finally:
                    if child.poll() is None:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.communicate(timeout=5)
            child = launch()
            stdout, stderr = child.communicate(timeout=15)
            self.assertEqual(child.returncode, 0, stderr)
            final = json.loads(stdout)
            self.assertEqual(final, {'pages': 8, 'blocks': 8, 'contract': 'parsed', 'status': 'parsed'})
            # A page that was successfully checkpointed is never parsed and saved twice.
            saved = (root / 'audit.txt').read_text().splitlines()
            self.assertEqual(saved, [str(page) for page in range(1, 9)])

    def test_bad_cached_payload_is_replaced_and_then_reused(self):
        with tempfile.TemporaryDirectory() as directory, pymupdf.open() as doc:
            page = doc.new_page(width=200, height=200)
            cache = pdf_checkpoint.PageCheckpoints('a' * 64, 'test', document_id='doc', root=directory,
                                                   settings={'models': []})
            invalid = {'blocks': [{'page_no': 1, 'bbox': [0, 0, 50, 50], 'text': 'bad',
                                   'block_type': 'paragraph', 'ocr_confidence': 12}],
                       'detail': {'page_no': 1}, 'formula_candidates': [],
                       'page_image_sha256': 'a' * 64, 'ocr_model': None, 'image_page': None}
            cache.save(1, invalid)
            self.assertIsNone(ingest._valid_pdf_checkpoint(cache.load(1), page, 1))
            block = {'page_no': 1, 'bbox': [0, 0, 50, 50], 'text': 'good',
                     'block_type': 'paragraph', 'ocr_confidence': .9}
            self.assertTrue(ingest._save_pdf_checkpoint(cache, page, 1, [block],
                            {'page_no': 1}, None, None, [], 'b' * 64))
            self.assertEqual(cache.load(1)['blocks'][0]['text'], 'good')

    def test_ocr_failure_is_not_cached(self):
        with tempfile.TemporaryDirectory() as directory, pymupdf.open() as doc:
            page = doc.new_page(width=200, height=200)
            cache = pdf_checkpoint.PageCheckpoints('a' * 64, 'test', document_id='doc', root=directory,
                                                   settings={'models': []})
            self.assertFalse(ingest._save_pdf_checkpoint(cache, page, 1, [],
                {'page_no': 1, 'error_code': 'OCR_FAILED'}, None, None, [], 'a' * 64))
            self.assertIsNone(cache.load(1))

    def test_ocr_failure_is_retried_and_success_then_cached(self):
        from ingestion import ocr
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'scan.pdf'
            with pymupdf.open() as doc:
                page = doc.new_page(width=200, height=200)
                pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), 0)
                pix.clear_with(200)
                page.insert_image(pymupdf.Rect(0, 0, 200, 200), stream=pix.tobytes('png'))
                doc.save(source)
            original = pdf_checkpoint.PageCheckpoints
            class LocalCache(original):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, root=root / 'cache', **kwargs)
            block = {'page_no': 1, 'bbox': [10, 10, 150, 30], 'text': 'recognised words',
                     'block_type': 'paragraph', 'ocr_confidence': .9}
            page_detail = {'page_no': 1, 'route': 'pixel_ocr', 'warnings': []}
            with patch.object(pdf_checkpoint, 'current_settings', return_value={'models': [], 'versions': {}}), \
                    patch.object(pdf_checkpoint, 'PageCheckpoints', LocalCache), \
                    patch.object(ingest, 'PAGE_IMG_DIR', root / 'images'), \
                    patch.object(ocr, 'model_manifest', return_value={'model': 'test'}), \
                    patch.object(ocr, 'page_blocks', side_effect=[RuntimeError('transient'), ([block], page_detail)]) as read:
                first = ingest.parse_pdf(source, 'doc-ocr', checkpoint=True, include_quality=True)
                second = ingest.parse_pdf(source, 'doc-ocr', checkpoint=True, include_quality=True)
                third = ingest.parse_pdf(source, 'doc-ocr', checkpoint=True, include_quality=True)
            self.assertEqual(first[2]['parse_status'], 'failed')
            self.assertEqual(second[2]['parse_status'], 'parsed')
            self.assertEqual(third[0], second[0])
            self.assertEqual(read.call_count, 2)

    def test_missing_screenshot_is_rebuilt_without_reparsing_cached_page(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.pdf'
            with pymupdf.open() as doc:
                page = doc.new_page(width=400, height=400)
                page.insert_text((20, 60), 'Native text long enough to avoid OCR during this checkpoint test.')
                doc.save(source)
            original = pdf_checkpoint.PageCheckpoints
            class LocalCache(original):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, root=root / 'cache', **kwargs)
            with patch.object(pdf_checkpoint, 'current_settings', return_value={'models': [], 'versions': {}}), \
                    patch.object(pdf_checkpoint, 'PageCheckpoints', LocalCache), \
                    patch.object(ingest, 'PAGE_IMG_DIR', root / 'images'):
                first = ingest.parse_pdf(source, 'doc-screenshot', checkpoint=True, include_quality=True)
                image = root / 'images' / 'doc-screenshot' / 'page_001.png'
                image.unlink()
                with patch.object(pymupdf.Page, 'find_tables', side_effect=AssertionError('page reparsed')) as tables:
                    second = ingest.parse_pdf(source, 'doc-screenshot', checkpoint=True, include_quality=True)
                tables.assert_not_called()
                self.assertTrue(image.is_file())
                self.assertEqual(first[0], second[0])

    def test_bad_formula_image_digest_is_replaced(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory, pymupdf.open() as doc:
            page = doc.new_page(width=200, height=200)
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 30), 0)
            pix.clear_with(200)
            page.insert_image(pymupdf.Rect(20, 20, 100, 50), stream=pix.tobytes('png'))
            raw = page.get_text('dict')['blocks']
            image_index = next(i for i, block in enumerate(raw) if block['type'] == 1)
            image = raw[image_index]
            block = {'page_no': 1, 'bbox': list(image['bbox']), 'text': '', 'block_type': 'figure'}
            cache = pdf_checkpoint.PageCheckpoints('a' * 64, 'test', document_id='doc', root=directory,
                                                   settings={'models': []})
            bad = {'block_index': 0, 'image_index': image_index, 'image_sha256': '0' * 64}
            good = dict(bad, image_sha256=hashlib.sha256(image['image']).hexdigest())
            payload = {'blocks': [block], 'detail': {'page_no': 1}, 'formula_candidates': [bad],
                       'page_image_sha256': 'a' * 64, 'ocr_model': None, 'image_page': None}
            cache.save(1, payload)
            self.assertTrue(ingest._save_pdf_checkpoint(cache, page, 1, [block],
                            {'page_no': 1}, None, None, [good], 'a' * 64))
            self.assertEqual(cache.load(1)['formula_candidates'][0]['image_sha256'], good['image_sha256'])


if __name__ == '__main__':
    unittest.main()
