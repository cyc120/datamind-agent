"""Coverage and fairness of bounded image OCR on mixed PDF pages."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

from ingestion import ingest, ocr


def fixture(path, pages):
    with pymupdf.open() as pdf:
        for _ in range(pages):
            page = pdf.new_page(width=400, height=400)
            page.insert_text((20, 30), 'More than thirty native characters to select the mixed text path')
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 150, 90), 0)
            pix.clear_with(230)
            for bbox in ([25, 100, 175, 190], [220, 100, 370, 190]):
                page.insert_image(pymupdf.Rect(bbox), stream=pix.tobytes('png'))
        pdf.save(str(path))


def recognize(path, page_no, bbox, **kwargs):
    x0, y0, x1, y1 = bbox
    return ([{'page_no': page_no, 'bbox': [x0 + 2, y0 + 2, x1 - 2, y1 - 2],
              'block_type': 'paragraph', 'heading_level': None, 'table_cells': None,
              'ocr_confidence': .9, 'text': f'image page {page_no} at {x0}'}], {})


class ImageCoverageTest(unittest.TestCase):
    def run_case(self, pages, **options):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'fixture.pdf'
            fixture(source, pages)
            with patch.object(ingest, 'PAGE_IMG_DIR', Path(folder) / 'screens'), \
                 patch.object(ocr, 'region_blocks_bounded', side_effect=recognize) as call:
                blocks, _, detail = ingest.parse_pdf(source, 'coverage-test', include_quality=True,
                                                      formula_engine=lambda crops: {'results': []}, **options)
            return blocks, detail['image_ocr'], [args.args[1] for args in call.call_args_list]

    def test_default_limit_is_twelve(self):
        self.assertEqual(ingest._image_ocr_settings(None, None)[0], 12)

    def test_single_page_can_process_both_separate_images(self):
        _, info, pages = self.run_case(1)
        self.assertEqual(pages, [1, 1])
        self.assertEqual(info['limits']['max_regions_per_page'], 2)
        self.assertEqual((info['total_regions'], info['attempted_regions'],
                          info['recognized_regions'], info['skipped_regions']), (2, 2, 2, 0))

    def test_multiple_pages_distribute_attempts_across_pages(self):
        _, info, pages = self.run_case(3, image_ocr_max_regions=3)
        self.assertEqual(pages, [1, 2, 3])
        self.assertEqual(info['limits']['max_regions_per_page'], 1)
        self.assertEqual((info['total_regions'], info['attempted_regions'],
                          info['recognized_regions'], info['skipped_regions']), (6, 3, 3, 3))
        self.assertEqual(sum(r['reason'] == 'OCR_REGION_PAGE_LIMIT' for r in info['regions']), 3)

    def test_default_can_cover_more_than_four_pages(self):
        _, info, pages = self.run_case(6)
        self.assertEqual(pages, [1, 2, 3, 4, 5, 6])
        self.assertEqual(info['attempted_regions'], 6)
        self.assertEqual(info['recognized_regions'], 6)

    def test_budget_exhaustion_is_reported_for_all_regions(self):
        _, info, pages = self.run_case(1, image_ocr_budget_seconds=0)
        self.assertEqual(pages, [])
        self.assertEqual((info['total_regions'], info['attempted_regions'],
                          info['skipped_regions'], info['failed_regions']), (2, 0, 2, 0))
        self.assertTrue(all(r['reason'] == 'OCR_REGION_BUDGET_EXHAUSTED' for r in info['regions']))


if __name__ == '__main__':
    unittest.main()
