"""PDF image OCR coverage must survive the upload plugin boundary."""
from pathlib import Path
import os
import unittest
from unittest.mock import MagicMock, patch, sentinel

from datamind import parse_contract
from ingestion import ingest
from ingestion.plugins import pdf_plugin
from ingestion import upload_pipeline
import pymupdf


class PdfCoverageReportingTest(unittest.TestCase):
    def test_pdf_plugin_returns_image_ocr_coverage(self):
        coverage = {
            'total_regions': 3, 'attempted_regions': 1, 'recognized_regions': 1,
            'recognized_blocks': 2, 'skipped_regions': 2, 'failed_regions': 0,
            'regions': [], 'limits': {'max_regions': 1, 'budget_seconds': 2.0, 'max_pixels': 100},
        }
        document = MagicMock()
        document.__iter__.return_value = iter([])
        with patch.object(ingest, 'parse_pdf', return_value=([], 1, {'image_ocr': coverage})), \
                patch.object(ingest, '_ensure_pdf_adapter'), \
                patch.object(pymupdf, 'open', return_value=document), \
                patch.object(parse_contract, 'dispatch', return_value=sentinel.result):
            result, extra = pdf_plugin.parse(Path('example.pdf'), 'doc-test', 'sha')
        self.assertIs(result, sentinel.result)
        self.assertEqual(extra, {'pages': 1, 'image_ocr': coverage})
        document.close.assert_called_once()

    def test_worker_passes_actual_wave_deadline_to_pdf_parser(self):
        outcome = {'status': 'ok', 'value': {'status': 'succeeded', 'finalized': True}}
        with patch.object(upload_pipeline.time, 'monotonic', return_value=100.0), \
                patch.object(upload_pipeline.task_budget, 'effective_dsn', return_value='fake'), \
                patch.object(upload_pipeline.task_budget, 'run_bounded', return_value=outcome) as run:
            result = upload_pipeline._execute('fake', {}, deadline_s=12.0)
        self.assertEqual(result['outcome'], 'succeeded')
        env = run.call_args.kwargs['env']
        self.assertEqual(env['DATAMIND_UPLOAD_BUDGET_SECONDS'], '12.0')
        self.assertEqual(env['DATAMIND_UPLOAD_DEADLINE_MONOTONIC'], '112.0')

    def test_optional_ocr_leaves_time_before_custom_wave_deadline(self):
        with patch.dict(os.environ, {'DATAMIND_UPLOAD_DEADLINE_MONOTONIC': '110',
                                    'DATAMIND_UPLOAD_BUDGET_SECONDS': '10'}):
            self.assertEqual(ingest._image_ocr_deadline(100), 104)
