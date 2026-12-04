"""Pixel OCR in the private prepare chain: opt-in, provenance and its refusals.

The private chain's frozen property was "native text only, no model calls". This feature
does not relax that by default: a scanned page is still refused with `PDF_OCR_REQUIRED`
unless the request asks for OCR, and a document with no scanned page must produce a
**byte-identical** bundle whether the option is on or off. What changes when the option is
used is that the bundle has to say so — which pages were read by a model, which build and
which exact weights, and how much text each of those pages yielded.

The OCR engine is injected through `ingestion.ocr.page_blocks`, so these tests are about the
chain's own bookkeeping, not about recognition quality. One test does run the real engine on
the real scanned fixture, and skips if the model cannot be loaded.
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ingestion import ocr, pdf_prepare as prepared

SAMPLE = Path(__file__).resolve().parents[1] / 'data/knowledge_base/07_门店巡检记录_2025年12月_扫描版.pdf'
MODEL_MANIFEST = {'models': [{'name': 'PP-OCRv6_det_small.onnx', 'sha256': 'a' * 64},
                             {'name': 'PP-OCRv6_rec_small.onnx', 'sha256': 'b' * 64}]}


def _recognizer(rows):
    """A `page_blocks` stand-in: rows are ``(bbox, text, confidence)`` in rendered points."""
    def call(page, page_no):
        blocks = [{'page_no': page_no, 'bbox': list(box), 'block_type': 'paragraph',
                   'heading_level': None, 'table_cells': None, 'text': text,
                   'ocr_confidence': confidence} for box, text, confidence in rows]
        scores = [confidence for _, _, confidence in rows]
        return blocks, {'page_no': page_no, 'route': 'pixel_ocr',
                        'recognized_lines': len(rows),
                        'model_confidence_min': min(scores) if scores else None,
                        'model_confidence_mean': sum(scores) / len(scores) if scores else None,
                        'skew_degrees': 0.5, 'warnings': ['OCR_CONFIDENCE_UNCALIBRATED']}
    return call


class PdfPrepareOcrTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.storage = self.base / 'prepared'

    # ── fixtures ────────────────────────────────────────────────────────────────
    def make_pdf(self, name, *, text='Synthetic native source page: measured value 20.04 mm.',
                 rows=None, rotation=0):
        path = self.base / name
        with pymupdf.open() as doc:
            page = doc.new_page(width=300, height=220)
            if rotation:
                page.set_rotation(rotation)
            content = rows if rows is not None else text
            if content:
                page.insert_text((10, 20), content, fontsize=8)
            path.write_bytes(doc.tobytes(garbage=4, deflate=True))
        return path

    def request(self, source, **overrides):
        value = {'document_id': 'pdf-ocr-demo', 'document_version': 1,
                 'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                 'job_id': 'job-ocr', 'attempt_token': 'attempt-1'}
        value.update(overrides)
        return value

    def prepare(self, source, **overrides):
        return prepared.prepare_pdf(source, self.storage, self.request(source, **overrides))

    def bundle(self, result):
        return json.loads((self.storage / result['bundle_path']).read_bytes())

    def manifest(self, result):
        return json.loads((self.storage / result['bundle_path']).parent.joinpath('manifest.json').read_bytes())

    def assert_error(self, code, function, *args, **kwargs):
        with self.assertRaises(prepared.PdfPrepareError) as raised:
            function(*args, **kwargs)
        self.assertEqual(raised.exception.code, code)

    # ── the opt-in itself ───────────────────────────────────────────────────────
    def test_a_scanned_document_is_still_refused_without_the_opt_in(self):
        source = self.make_pdf('scanned.pdf', text='')
        self.assert_error('PDF_OCR_REQUIRED', self.prepare, source)

    def test_a_native_document_is_byte_identical_whether_ocr_is_off_or_on(self):
        source = self.make_pdf('native.pdf')
        # Two storage roots with the *same* request: the attempt path (and therefore every
        # `image_path` inside the bundle) is part of the bytes, so comparing two roots is what
        # isolates the option itself.
        other = self.base / 'prepared-with-ocr'
        off = prepared.prepare_pdf(source, self.storage, self.request(source))
        on = prepared.prepare_pdf(source, other, self.request(source, pixel_ocr=True))

        off_bytes = (self.storage / off['bundle_path']).read_bytes()
        on_bytes = (other / on['bundle_path']).read_bytes()
        self.assertEqual(off_bytes, on_bytes,
                         'turning the option on must not change a document that needs no OCR')
        self.assertNotIn('pixel_ocr', json.loads(on_bytes))
        self.assertEqual(on['ocr_executed'], False)
        self.assertEqual(on['model_calls'], 0)
        # The manifest records the opt-in for the request that asked for it, and keeps its
        # historical shape for the one that did not.
        on_request = json.loads((other / on['bundle_path']).parent.joinpath('manifest.json').read_bytes())['request']
        off_request = json.loads((self.storage / off['bundle_path']).parent.joinpath('manifest.json').read_bytes())['request']
        self.assertEqual(on_request['pixel_ocr'], True)
        self.assertNotIn('pixel_ocr', off_request)

    def test_the_opt_in_is_recorded_in_the_request_and_its_digest(self):
        base = {'document_id': 'pdf-ocr-demo', 'document_version': 1, 'source_sha256': 'c' * 64,
                'job_id': 'job-ocr', 'attempt_token': 'attempt-1'}
        implicit = prepared._request(dict(base))
        explicit_off = prepared._request({**base, 'pixel_ocr': False})
        opted_in = prepared._request({**base, 'pixel_ocr': True})

        self.assertEqual(prepared._request_digest(implicit), prepared._request_digest(explicit_off))
        self.assertNotEqual(prepared._request_digest(implicit), prepared._request_digest(opted_in))

    # ── a scanned page that is read ─────────────────────────────────────────────
    def test_a_scanned_page_is_prepared_and_carries_its_provenance(self):
        source = self.make_pdf('scanned.pdf', text='')
        rows = [((10, 20, 200, 40), '门店巡检记录 2025年12月', .97),
                ((10, 60, 160, 80), '巡检人：张明', .95)]

        with patch.object(ocr, 'page_blocks', _recognizer(rows)), \
             patch.object(ocr, 'model_manifest', lambda *a, **k: MODEL_MANIFEST):
            result = self.prepare(source, pixel_ocr=True)

        self.assertTrue(result['verified'])
        self.assertEqual(result['ocr_executed'], True)
        self.assertEqual(result['model_calls'], 1)
        bundle = self.bundle(result)
        self.assertEqual(bundle['reading_order_basis'], prepared.OCR_READING_ORDER_BASIS)
        self.assertNotIn('NATIVE_TEXT_ONLY', bundle['warnings'])
        self.assertIn(prepared.OCR_WARNING, bundle['warnings'])
        self.assertEqual([page.get('text_source') for page in bundle['pages']], ['pixel_ocr'])
        self.assertEqual(bundle['pages'][0]['warnings'], list(prepared._warnings(True)))
        self.assertEqual([block['text'] for block in bundle['blocks']],
                         ['门店巡检记录 2025年12月', '巡检人：张明'])
        for block in bundle['blocks']:
            self.assertEqual(block['text_source'], 'pixel_ocr')
            self.assertIn(block['ocr_confidence'], (.97, .95))
            self.assertEqual(block['text_sha256'], hashlib.sha256(block['text'].encode()).hexdigest())
            self.assertEqual(block['bbox'], prepared._rendered_box(block['source_bbox'], bundle['pages'][0]))
        record = bundle['pixel_ocr']
        self.assertEqual(record['route'], 'pixel_ocr')
        self.assertEqual(record['ocr_version'], ocr.OCR_VERSION)
        self.assertEqual(record['dpi'], ocr.OCR_DPI)
        self.assertEqual(record['pages'], [{'page_no': 1, 'route': 'pixel_ocr',
                                            'recognized_lines': 2, 'confidence_min': .95,
                                            'confidence_mean': .96, 'skew_degrees': 0.5}])
        self.assertEqual(record['models'], MODEL_MANIFEST['models'])
        self.assertEqual(prepared.verify_prepared(self.storage, 'job-ocr', 'attempt-1')['verified'], True)

    def test_ocr_text_is_chunked_by_the_same_rule_as_native_text(self):
        source = self.make_pdf('scanned.pdf', text='')
        long_text = '巡检明细' * 400
        with patch.object(ocr, 'page_blocks', _recognizer([((10, 20, 280, 40), long_text, .99)])), \
             patch.object(ocr, 'model_manifest', lambda *a, **k: MODEL_MANIFEST):
            result = self.prepare(source, pixel_ocr=True)

        bundle = self.bundle(result)
        chunk_lengths = [len(chunk['text']) for chunk in bundle['chunks']]
        self.assertEqual(chunk_lengths, [prepared.MAX_CHUNK_CHARS] * (len(long_text) // prepared.MAX_CHUNK_CHARS)
                         + ([len(long_text) % prepared.MAX_CHUNK_CHARS] if len(long_text) % prepared.MAX_CHUNK_CHARS else []))
        self.assertEqual(''.join(chunk['text'] for chunk in bundle['chunks']), long_text)
        self.assertTrue(all(chunk['bbox'] == bundle['blocks'][0]['bbox'] for chunk in bundle['chunks']))

    def test_a_mixed_document_keeps_its_native_pages_native(self):
        source = self.base / 'mixed.pdf'
        with pymupdf.open() as doc:
            doc.new_page(width=300, height=220).insert_text(
                (10, 20), 'Native text page with enough characters to clear the threshold.', fontsize=8)
            doc.new_page(width=300, height=220)
            source.write_bytes(doc.tobytes(garbage=4, deflate=True))

        with patch.object(ocr, 'page_blocks', _recognizer([((10, 20, 200, 40), '扫描页文字', .96)])), \
             patch.object(ocr, 'model_manifest', lambda *a, **k: MODEL_MANIFEST):
            result = self.prepare(source, pixel_ocr=True)

        bundle = self.bundle(result)
        self.assertEqual([page.get('text_source') for page in bundle['pages']], [None, 'pixel_ocr'])
        self.assertIsNone(bundle['blocks'][0].get('text_source'))
        self.assertEqual(bundle['blocks'][1]['text_source'], 'pixel_ocr')
        self.assertEqual(bundle['pages'][0]['warnings'], list(prepared.WARNINGS))
        self.assertEqual(bundle['pages'][1]['warnings'], list(prepared._warnings(True)))
        self.assertEqual(result['model_calls'], 1, 'only the scanned page costs a model call')
        self.assertEqual([item['page_no'] for item in bundle['pixel_ocr']['pages']], [2])

    def test_a_scanned_page_with_no_recognised_text_is_refused(self):
        source = self.make_pdf('blank-scan.pdf', text='')
        with patch.object(ocr, 'page_blocks', _recognizer([])), \
             patch.object(ocr, 'model_manifest', lambda *a, **k: MODEL_MANIFEST):
            self.assert_error('PDF_OCR_EMPTY', self.prepare, source, pixel_ocr=True)

    def test_a_bounded_ocr_failure_keeps_its_own_error_code(self):
        source = self.make_pdf('scanned.pdf', text='')

        def failing(page, page_no):
            raise ocr.OcrWorkerError('OCR_TIMEOUT')

        with patch.object(ocr, 'page_blocks', failing):
            self.assert_error('OCR_TIMEOUT', self.prepare, source, pixel_ocr=True)

    # ── coordinates ─────────────────────────────────────────────────────────────
    def test_the_ocr_box_maps_back_through_every_rotation(self):
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                page = {'rotation_degrees': rotation, 'width_points': 300.0, 'height_points': 220.0}
                rendered = [10.0, 20.0, 110.0, 45.0]
                source_box = prepared._source_box(rendered, page)
                self.assertEqual(prepared._rendered_box(source_box, page), rendered)

    def test_a_rotated_scan_keeps_both_coordinate_spaces_consistent(self):
        source = self.make_pdf('rotated-scan.pdf', text='', rotation=90)
        rows = [((10, 20, 120, 40), '旋转页文字', .94)]

        with patch.object(ocr, 'page_blocks', _recognizer(rows)), \
             patch.object(ocr, 'model_manifest', lambda *a, **k: MODEL_MANIFEST):
            result = self.prepare(source, pixel_ocr=True)

        bundle = self.bundle(result)
        self.assertEqual(bundle['pages'][0]['rotation_degrees'], 90)
        block = bundle['blocks'][0]
        self.assertEqual(block['bbox'], prepared._rendered_box(block['source_bbox'], bundle['pages'][0]))
        self.assertEqual(prepared.verify_prepared(self.storage, 'job-ocr', 'attempt-1')['verified'], True)

    # ── the verifier's own refusals ─────────────────────────────────────────────
    def _prepared_bundle(self):
        source = self.make_pdf('scanned.pdf', text='')
        with patch.object(ocr, 'page_blocks', _recognizer([((10, 20, 200, 40), '扫描页文字', .96)])), \
             patch.object(ocr, 'model_manifest', lambda *a, **k: MODEL_MANIFEST):
            result = self.prepare(source, pixel_ocr=True)
        return result, self.bundle(result), self.manifest(result)

    def test_a_bundle_that_claims_no_ocr_ran_is_refused(self):
        result, bundle, manifest = self._prepared_bundle()
        request = prepared._request(self.request(self.make_pdf('scanned.pdf', text='')))
        tampered = copy.deepcopy(bundle)
        tampered['ocr_executed'] = False
        tampered['model_calls'] = 0
        self.assert_error('PDF_BUNDLE_INVALID', prepared._verify_bundle, tampered, manifest, request)

    def test_an_ocr_page_without_its_marker_is_refused(self):
        _, bundle, manifest = self._prepared_bundle()
        request = prepared._request(self.request(self.make_pdf('scanned.pdf', text='')))
        tampered = copy.deepcopy(bundle)
        del tampered['pages'][0]['text_source']
        self.assert_error('PDF_BUNDLE_INVALID', prepared._verify_bundle, tampered, manifest, request)

    def test_an_ocr_block_without_a_confidence_is_refused(self):
        _, bundle, manifest = self._prepared_bundle()
        request = prepared._request(self.request(self.make_pdf('scanned.pdf', text='')))
        for mutate in (lambda block: block.pop('ocr_confidence'),
                       lambda block: block.update(ocr_confidence=1.5),
                       lambda block: block.update(text_source='native_text')):
            with self.subTest(mutate=mutate):
                tampered = copy.deepcopy(bundle)
                mutate(tampered['blocks'][0])
                self.assert_error('PDF_BUNDLE_INVALID', prepared._verify_bundle, tampered, manifest, request)

    def test_a_missing_or_incomplete_ocr_record_is_refused(self):
        _, bundle, manifest = self._prepared_bundle()
        request = prepared._request(self.request(self.make_pdf('scanned.pdf', text='')))
        mutations = (lambda item: item.pop('pixel_ocr'),
                     lambda item: item['pixel_ocr'].update(models=[]),
                     lambda item: item['pixel_ocr'].update(ocr_version=''),
                     lambda item: item['pixel_ocr']['pages'][0].update(recognized_lines=0),
                     lambda item: item['pixel_ocr']['models'][0].update(sha256='not-a-digest'))
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                tampered = copy.deepcopy(bundle)
                mutate(tampered)
                self.assert_error('PDF_BUNDLE_INVALID', prepared._verify_bundle, tampered, manifest, request)

    def test_a_sealed_ocr_attempt_is_verified_against_its_own_bytes(self):
        result, _, _ = self._prepared_bundle()
        verified = prepared.verify_prepared(self.storage, 'job-ocr', 'attempt-1')

        self.assertEqual(verified['ocr_executed'], True)
        self.assertEqual(verified['model_calls'], 1)
        self.assertEqual(verified['manifest_sha256'], result['manifest_sha256'])
        # A page image that changes under a sealed attempt is still refused.
        page = self.storage / result['bundle_path']
        page = page.parent / 'pages' / 'page-0001.png'
        page.chmod(0o600)
        page.write_bytes(page.read_bytes()[:64])
        self.assert_error('PDF_ARTIFACT_TAMPERED', prepared.verify_prepared, self.storage, 'job-ocr', 'attempt-1')

    # ── the real engine, on the real scanned fixture ─────────────────────────────
    def test_the_real_scanned_fixture_prepares_and_verifies(self):
        if not SAMPLE.is_file():
            self.skipTest('the scanned fixture is not present in this checkout')
        try:
            ocr.engine()
        except Exception as error:  # noqa: BLE001 - the reason is reported, not swallowed
            self.skipTest(f'the local OCR engine is unavailable: {type(error).__name__}')
        source = self.base / 'real-scan.pdf'
        source.write_bytes(SAMPLE.read_bytes())

        result = self.prepare(source, pixel_ocr=True)

        bundle = self.bundle(result)
        self.assertEqual(result['verified'], True)
        self.assertEqual(result['model_calls'], 1)
        self.assertEqual(bundle['pages'][0]['text_source'], 'pixel_ocr')
        self.assertGreater(bundle['pixel_ocr']['pages'][0]['recognized_lines'], 0)
        self.assertEqual(len(bundle['blocks']), len([c for c in bundle['chunks']
                                                    if c['source_block_char_start'] == 0]))
        self.assertEqual(prepared.verify_prepared(self.storage, 'job-ocr', 'attempt-1')['verified'], True)


if __name__ == '__main__':
    unittest.main()
