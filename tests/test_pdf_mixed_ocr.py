"""Mixed-page image OCR must preserve source text, provenance and limits.

All PDFs are synthetic and the recognizer is stubbed: no model or network is needed.
"""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np
import pymupdf

from ingestion import ingest, ocr


def make_pdf(path, pages=1, *, rotation=0):
    with pymupdf.open() as pdf:
        for _ in range(pages):
            page = pdf.new_page(width=400, height=400)
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 220, 140), 0)
            pix.clear_with(220)
            page.insert_image(pymupdf.Rect(80, 100, 300, 240), stream=pix.tobytes('png'))
            page.insert_text((30, 45), 'A sufficiently long native PDF text heading for this test')
            page.insert_text((90, 190), 'OVERLAY NATIVE TEXT')
            if rotation:
                page.set_rotation(rotation)
        pdf.save(str(path))


def block(page, bbox, text):
    return {'page_no': page, 'bbox': list(bbox), 'block_type': 'paragraph',
            'text': text, 'ocr_confidence': .99, 'table_cells': None,
            'heading_level': None}


class MixedImageOCRTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'mixed.pdf'
        self.screenshot_patch = patch.object(ingest, 'PAGE_IMG_DIR', self.root / 'pages')
        self.screenshot_patch.start()
        self.addCleanup(self.screenshot_patch.stop)

    def parse(self, **kwargs):
        return ingest.parse_pdf(self.source, 'mixed-test', include_quality=True,
                                image_ocr_budget_seconds=20, **kwargs)

    def test_image_text_is_added_with_page_coordinates_without_duplicates(self):
        make_pdf(self.source)
        with pymupdf.open(self.source) as pdf:
            native = next(b for b in pdf[0].get_text('blocks') if 'OVERLAY NATIVE' in b[4])
        original_bbox = [float(v) for v in native[:4]]
        blocks_in = [block(1, [95, 115, 220, 135], 'OCR IMAGE WORDS'),
                     block(1, original_bbox, 'OVERLAY NATIVE TEXT')]
        with patch.object(ocr, 'region_blocks_bounded', return_value=(blocks_in, {})) as recognize:
            blocks, count, quality = self.parse()
        self.assertEqual(count, 1)
        self.assertEqual(recognize.call_count, 1)
        image_text = [b for b in blocks if b['text'] == 'OCR IMAGE WORDS']
        self.assertEqual(len(image_text), 1)
        np.testing.assert_allclose(image_text[0]['bbox'], [95, 115, 220, 135], atol=.1)
        self.assertEqual(image_text[0]['page_no'], 1)
        self.assertEqual(sum('OVERLAY NATIVE TEXT' in b['text'] for b in blocks), 1)
        self.assertTrue(any('sufficiently long native' in b['text'] for b in blocks))
        self.assertTrue(any(b['block_type'] == 'figure' for b in blocks))
        self.assertEqual(quality['parse_status'], 'partial')
        self.assertEqual(quality['parse_contract']['validation'], 'parsed')
        self.assertEqual(quality['image_ocr']['recognized_blocks'], 1)

    def test_region_limit_records_skips_and_keeps_native_text(self):
        make_pdf(self.source, pages=3)
        def recognize(path, page, bbox, **kwargs):
            return [block(page, [95, 115, 220, 135], f'IMAGE {page}')], {}
        with patch.object(ocr, 'region_blocks_bounded', side_effect=recognize) as call:
            blocks, _, quality = self.parse(image_ocr_max_regions=1)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(quality['image_ocr']['total_regions'], 3)
        self.assertEqual(quality['image_ocr']['attempted_regions'], 1)
        self.assertEqual(quality['image_ocr']['skipped_regions'], 2)
        self.assertTrue(all(any(b['page_no'] == p and 'sufficiently long native' in b['text']
                                for b in blocks) for p in (1, 2, 3)))
        self.assertEqual(quality['parse_status'], 'partial')

    def test_exhausted_time_budget_is_reported_without_calling_ocr(self):
        make_pdf(self.source)
        with patch.object(ocr, 'region_blocks_bounded') as call:
            _, _, quality = ingest.parse_pdf(self.source, 'mixed-test', include_quality=True,
                                              image_ocr_budget_seconds=0)
        call.assert_not_called()
        self.assertTrue(any(r['reason'] == 'OCR_REGION_BUDGET_EXHAUSTED'
                            for r in quality['image_ocr']['regions']))
        self.assertEqual(quality['parse_status'], 'partial')

    def test_ocr_text_outside_region_is_not_published(self):
        make_pdf(self.source)
        candidates = [block(1, [5, 5, 25, 25], 'OUTSIDE'),
                      block(1, [95, 115, 220, 135], 'INSIDE')]
        with patch.object(ocr, 'region_blocks_bounded', return_value=(candidates, {})):
            blocks, _, _ = self.parse()
        self.assertTrue(any(b['text'] == 'INSIDE' for b in blocks))
        self.assertFalse(any(b['text'] == 'OUTSIDE' for b in blocks))

    def test_ocr_exception_is_reported_and_preserves_original_figure_and_text(self):
        make_pdf(self.source)
        with patch.object(ocr, 'region_blocks_bounded', side_effect=ocr.OcrWorkerError('OCR_TIMEOUT')):
            blocks, _, quality = self.parse()
        self.assertEqual(quality['image_ocr']['failed_regions'], 1)
        self.assertTrue(any(r['status'] == 'failed' and r['reason'] == 'OCR_TIMEOUT'
                            for r in quality['image_ocr']['regions']))
        self.assertTrue(any('sufficiently long native' in b['text'] for b in blocks))
        self.assertTrue(any(b['block_type'] == 'figure' and not b['text'] for b in blocks))
        self.assertEqual(quality['parse_status'], 'partial')

    def test_rotated_page_is_reported_as_skipped_without_incorrect_coordinates(self):
        make_pdf(self.source, rotation=90)
        with patch.object(ocr, 'region_blocks_bounded') as recognize:
            blocks, _, quality = self.parse()
        recognize.assert_not_called()
        self.assertGreaterEqual(quality['image_ocr']['skipped_regions'], 1)
        self.assertTrue(any(r['status'] == 'skipped' for r in quality['image_ocr']['regions']))
        self.assertFalse(any('OCR IMAGE WORDS' in b['text'] for b in blocks))
        self.assertEqual(quality['parse_status'], 'partial')


class RegionCoordinateTest(unittest.TestCase):
    def test_region_ocr_maps_pixel_boxes_to_original_page(self):
        box = np.array([[40, 70], [140, 70], [140, 100], [40, 100]], dtype=np.float32)
        recognizer = lambda image: SimpleNamespace(boxes=[box], txts=['diagram text'], scores=[.98])
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=400, height=400)
            # OCR coordinates here are local to the crop, at 240 DPI.
            with patch.object(ocr, 'deskew', side_effect=lambda image: (
                    image, np.array([[1., 0., 0.], [0., 1., 0.]]), 0.)):
                blocks, _ = ocr.region_blocks(page, 1, [60, 100, 330, 260], ocr=recognizer)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]['text'], 'diagram text')
        np.testing.assert_allclose(blocks[0]['bbox'], [72, 121, 102, 130], atol=.1)

    def test_region_ocr_undoes_deskew_before_adding_page_offset(self):
        original = np.array([[100., 100.], [250., 100.], [250., 140.], [100., 140.]])
        transform = cv2.getRotationMatrix2D((400, 400), 2., 1.)
        rotated = cv2.transform(original[None].astype(np.float32), transform)[0]
        recognizer = lambda image: SimpleNamespace(boxes=[rotated], txts=['rotated scan'], scores=[.99])
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=400, height=400)
            with patch.object(ocr, 'deskew', side_effect=lambda image: (image, transform, 2.)):
                blocks, _ = ocr.region_blocks(page, 1, [60, 100, 330, 260], ocr=recognizer)
        np.testing.assert_allclose(blocks[0]['bbox'], [90, 130, 135, 142], atol=.1)


if __name__ == '__main__':
    unittest.main()
