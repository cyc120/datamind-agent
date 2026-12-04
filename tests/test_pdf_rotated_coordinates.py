"""PDF evidence boxes must match rendered page images, including rotated crops."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pymupdf

from ingestion import ingest, ocr
from ingestion.pdf_geometry import displayed_native_bbox
from ingestion.plugins import pdf_plugin


def make_pdf(path, angle, *, crop=False, table=False):
    with pymupdf.open() as doc:
        page = doc.new_page(width=320, height=520)
        for x, y, label in ((55, 85, 'TOPLEFT'), (200, 85, 'TOPRIGHT'),
                            (55, 440, 'BOTTOMLEFT'), (200, 440, 'BOTTOMRIGHT')):
            page.insert_text((x, y), label, fontsize=9)
        if table:
            page.draw_rect(pymupdf.Rect(60, 150, 260, 220))
            page.draw_line((160, 150), (160, 220))
            page.draw_line((60, 185), (260, 185))
            for x, y, label in ((70, 173, 'ALPHA'), (170, 173, 'BETA'),
                                (70, 208, 'GAMMA'), (170, 208, 'DELTA')):
                page.insert_text((x, y), label, fontsize=10)
        if crop:
            page.set_cropbox(pymupdf.Rect(30, 40, 290, 480))
        page.set_rotation(angle)
        doc.save(str(path))


class RotatedGeometryTests(unittest.TestCase):
    def test_all_corners_and_crop_match_page_render(self):
        for crop in (False, True):
            for angle in (0, 90, 180, 270):
                with self.subTest(crop=crop, angle=angle), tempfile.TemporaryDirectory() as temp:
                    path = Path(temp) / 'rotation.pdf'
                    make_pdf(path, angle, crop=crop)
                    with pymupdf.open(path) as pdf:
                        page = pdf[0]
                        pix = page.get_pixmap(dpi=72, alpha=False)
                        pixels = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                        width, height = page.cropbox.width, page.cropbox.height
                        words = [w for w in page.get_text('words') if w[4] in
                                 {'TOPLEFT', 'TOPRIGHT', 'BOTTOMLEFT', 'BOTTOMRIGHT'}]
                        self.assertEqual(len(words), 4)
                        for x0, y0, x1, y1, *_ in words:
                            expected = {
                                0: [x0, y0, x1, y1],
                                90: [height - y1, x0, height - y0, x1],
                                180: [width - x1, height - y1, width - x0, height - y0],
                                270: [y0, width - x1, y1, width - x0],
                            }[angle]
                            actual = displayed_native_bbox(page, [x0, y0, x1, y1])
                            np.testing.assert_allclose(actual, expected, atol=.01)
                            xlo, ylo = max(0, int(actual[0])), max(0, int(actual[1]))
                            xhi, yhi = min(pix.width, int(np.ceil(actual[2]))), min(pix.height, int(np.ceil(actual[3])))
                            self.assertTrue(np.any(pixels[ylo:yhi, xlo:xhi, :3] < 200))

    def test_scanned_page_ocr_uses_displayed_coordinates_without_second_rotation(self):
        for angle in (90, 180, 270):
            with self.subTest(angle=angle), pymupdf.open() as pdf:
                page = pdf.new_page(width=320, height=520)
                page.set_cropbox(pymupdf.Rect(30, 40, 290, 480))
                page.set_rotation(angle)
                box = np.array([[100, 200], [200, 200], [200, 250], [100, 250]], dtype=np.float32)
                recognize = lambda image: SimpleNamespace(boxes=[box], txts=['SCAN'], scores=[.99])
                with patch.object(ocr, 'deskew', side_effect=lambda image: (
                        image, np.array([[1., 0., 0.], [0., 1., 0.]]), 0.)):
                    blocks, _ = ocr.page_blocks(page, 1, ocr=recognize)
                np.testing.assert_allclose(blocks[0]['bbox'], [30, 60, 60, 75], atol=.02)
                self.assertLessEqual(blocks[0]['bbox'][2], page.rect.width)
                self.assertLessEqual(blocks[0]['bbox'][3], page.rect.height)

    def test_invalid_and_invisible_native_boxes_are_not_given_fake_locators(self):
        with pymupdf.open() as doc:
            page = doc.new_page(width=320, height=520)
            for bbox in (None, [0, 0, 0, 4], [float('nan'), 0, 10, 10], [900, 900, 950, 950]):
                self.assertIsNone(displayed_native_bbox(page, bbox))


class RotatedPdfIntegrationTests(unittest.TestCase):
    def test_parsed_locators_align_with_four_corners_on_rotated_crop(self):
        for angle in (90, 180, 270):
            with self.subTest(angle=angle), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path = root / 'rotation.pdf'
                make_pdf(path, angle, crop=True)
                with patch.object(ingest, 'PAGE_IMG_DIR', root / 'page-images'):
                    result, _ = pdf_plugin.parse(path, 'doc-rotation', 'unused')
                with pymupdf.open(path) as pdf:
                    page = pdf[0]
                    expected = {word[4]: displayed_native_bbox(page, word[:4])
                                for word in page.get_text('words')}
                    for label in ('TOPLEFT', 'TOPRIGHT', 'BOTTOMLEFT', 'BOTTOMRIGHT'):
                        block = next(b for b in result.payload['blocks'] if label in b['text'])
                        locator = block['locator']
                        # A PyMuPDF text block can contain multiple words on one line;
                        # its locator must enclose the corresponding word, not pretend
                        # that a block-level box is an exact word-level locator.
                        word = expected[label]
                        box = locator['bbox']
                        self.assertLessEqual(box[0], word[0] + .15)
                        self.assertLessEqual(box[1], word[1] + .15)
                        self.assertGreaterEqual(box[2], word[2] - .15)
                        self.assertGreaterEqual(box[3], word[3] - .15)
                        self.assertEqual(locator['rotation_degrees'], 0)
                        self.assertAlmostEqual(locator['page_width'], page.rect.width)
                        self.assertAlmostEqual(locator['page_height'], page.rect.height)
                        img = pymupdf.Pixmap(str(root / 'page-images/doc-rotation/page_001.png'))
                        self.assertAlmostEqual(img.width / img.height, page.rect.width / page.rect.height, places=2)

    def test_rotated_table_does_not_duplicate_native_cells(self):
        for angle in (90, 180, 270):
            with self.subTest(angle=angle), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path = root / 'table.pdf'
                make_pdf(path, angle, table=True)
                with patch.object(ingest, 'PAGE_IMG_DIR', root / 'page-images'):
                    result, _ = pdf_plugin.parse(path, 'doc-table', 'unused')
                tables = [b for b in result.payload['blocks'] if b['block_type'] == 'table']
                self.assertTrue(tables)
                for word in ('ALPHA', 'BETA', 'GAMMA', 'DELTA'):
                    self.assertEqual(sum(word in b['text'] for b in result.payload['blocks']), 1)

    def test_rotated_cropped_page_keeps_complete_table_and_original_crop(self):
        for angle in (90, 180, 270):
            with self.subTest(angle=angle), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                path = root / 'cropped-table.pdf'
                make_pdf(path, angle, crop=True, table=True)
                with patch.object(ingest, 'PAGE_IMG_DIR', root / 'page-images'):
                    result, _ = pdf_plugin.parse(path, 'doc-crop-table', 'unused')
                tables = [b for b in result.payload['blocks'] if b['block_type'] == 'table']
                self.assertEqual(len(tables), 1)
                for word in ('ALPHA', 'BETA', 'GAMMA', 'DELTA'):
                    self.assertIn(word, tables[0]['text'])
                    self.assertEqual(sum(word in b['text'] for b in result.payload['blocks']), 1)
                with pymupdf.open(path) as pdf:
                    locator = tables[0]['locator']
                    self.assertEqual((locator['page_width'], locator['page_height']),
                                     (pdf[0].rect.width, pdf[0].rect.height))


if __name__ == '__main__':
    unittest.main()
