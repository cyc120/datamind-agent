"""Standalone-image parsing: declaration, routing, contract mapping and its boundaries.

The image path reuses the scanned-PDF OCR chain, so these tests pin the parts that are new
and can silently go wrong: the declaration must equal what the adapter and the signature
sniffer say (three places, one truth), a bbox must land in the image's own pixels, an image
with no recognised text must not become a blank "parsed" document, and the decode/pixel
ceilings must fail closed with their own codes.

Every test that registers the adapter unregisters it again: `image/tiff` and `image/png` are
the media types other test modules use as their "unregistered type" examples and register
themselves, and leaking this registration would fail them instead of this file.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException
from PIL import Image

from datamind import file_uploads, parse_contract as contract
from ingestion import image_adapter, ocr, upload_pipeline
from ingestion.plugins import builtin_manifests, default_context, image_plugin

#: What the image path supports, given as (suffix, PIL format, detected media type).
FORMATS = (('.png', 'PNG', 'image/png'), ('.jpg', 'JPEG', 'image/jpeg'),
           ('.jpeg', 'JPEG', 'image/jpeg'), ('.bmp', 'BMP', 'image/bmp'),
           ('.webp', 'WEBP', 'image/webp'), ('.tif', 'TIFF', 'image/tiff'),
           ('.tiff', 'TIFF', 'image/tiff'), ('.gif', 'GIF', 'image/gif'))
WIDTH, HEIGHT = 400, 200


def _identity_deskew(image):
    """A deskew that changes nothing, so a fake box is also the expected final bbox."""
    return image, np.array([[1.0, 0, 0], [0, 1.0, 0]]), 0.0


def _recognizer(*rows):
    """A deterministic recogniser: each row is ``(x0, y0, text, score)``, 60x30 px.

    The injected object must be **callable** and return the box/text/score triple, which is
    the shape ``ingestion.ocr`` drives every engine through.
    """
    boxes = [np.array([[x, y], [x + 60, y], [x + 60, y + 30], [x, y + 30]], dtype=np.float32)
             for x, y, _, _ in rows]
    result = SimpleNamespace(boxes=boxes, txts=[text for _, _, text, _ in rows],
                             scores=[score for _, _, _, score in rows])
    return lambda _: result


@contextmanager
def registered():
    """Register the image adapter for the block, and free its media types afterwards."""
    image_adapter.register_adapters()
    try:
        yield
    finally:
        contract._unregister_adapter(image_adapter.ADAPTER)


class ImageDeclarationTests(unittest.TestCase):
    def test_the_declaration_matches_the_adapter_and_the_signature_table(self):
        self.assertEqual(image_plugin.MANIFEST.name, image_adapter.ADAPTER)
        self.assertEqual(image_plugin.MANIFEST.media_types, image_adapter.MEDIA_TYPES)
        self.assertEqual(image_plugin.MANIFEST.media_types, tuple(ocr.IMAGE_MEDIA_TYPES))
        self.assertEqual(image_plugin.MANIFEST.extensions, image_adapter.EXTENSIONS)
        self.assertEqual(sorted(image_plugin.MANIFEST.extensions),
                         sorted(extension for group in ocr.IMAGE_MEDIA_TYPES.values()
                                for extension in group))
        self.assertEqual(image_plugin.MANIFEST.capabilities, image_adapter.CAPABILITIES)
        self.assertEqual(image_plugin.MANIFEST.loader, 'ingestion.plugins.image_plugin:parse')
        self.assertIs(image_plugin.MANIFEST.resolve(), image_plugin.parse)

    def test_the_manifest_is_one_of_the_builtin_declarations(self):
        self.assertIn(image_plugin.MANIFEST, builtin_manifests())

    def test_every_image_extension_routes_to_the_plugin(self):
        parser = default_context().parser
        for suffix, _, media_type in FORMATS:
            with self.subTest(suffix=suffix):
                self.assertEqual(parser.lookup_by_extension(suffix).name, 'image-native')
                self.assertEqual(parser.lookup_by_extension(suffix.lstrip('.')).name, 'image-native')
                self.assertEqual(parser.lookup(media_type).name, 'image-native')

    def test_registering_the_adapter_makes_every_media_type_dispatchable(self):
        with registered():
            for media_type in image_adapter.MEDIA_TYPES:
                with self.subTest(media_type=media_type):
                    self.assertEqual(contract.adapter_for(media_type)['name'], 'image-native')
                    self.assertEqual(contract.capabilities('image-native'),
                                     image_adapter.CAPABILITIES)
            self.assertTrue(contract.supports_capability('image-native', 'pixel_ocr'))

    def test_registering_twice_is_idempotent(self):
        with registered():
            before = contract.registered_adapters()
            image_adapter.register_adapters()
            self.assertEqual(contract.registered_adapters(), before)

    def test_the_server_limits_and_directories_cover_every_image_suffix(self):
        for suffix, _, _ in FORMATS:
            with self.subTest(suffix=suffix):
                self.assertIn(suffix, file_uploads.UPLOAD_LIMITS)
                self.assertIn(suffix, file_uploads.DIRECTORIES)
                self.assertEqual(file_uploads.DIRECTORIES[suffix][1], 'document')

    def test_the_upload_table_routes_every_image_suffix_to_the_plugin(self):
        for suffix, _, _ in FORMATS:
            with self.subTest(suffix=suffix):
                self.assertTrue(callable(upload_pipeline.PARSERS[suffix]))
                self.assertEqual(upload_pipeline._manifest_for(suffix).name, 'image-native')

    def test_the_upload_entry_delegates_the_whole_claim(self):
        sentinel = ('result', {})
        path, claim = Path('staged.png'), {'document_id': 'doc-1', 'source_sha256': 'a' * 64}

        with mock.patch.object(image_plugin, 'parse', return_value=sentinel) as parse:
            self.assertIs(upload_pipeline.PARSERS['.png'](path, claim), sentinel)

        parse.assert_called_once_with(path, 'doc-1', 'a' * 64, claim)

    def test_the_plugin_only_forwards_options_the_adapter_accepts(self):
        sentinel = mock.Mock(payload={'manifest': {'ocr': {'route': 'pixel_ocr'}}})
        path = Path('staged.png')

        with mock.patch.object(image_adapter, 'parse', return_value=sentinel) as parse:
            result, extra = image_plugin.parse(path, 'doc-1', 'b' * 64,
                                               {'claim_token': 'tok', 'ignored': True})

        self.assertIs(result, sentinel)
        self.assertEqual(extra, {'image_ocr': {'route': 'pixel_ocr'}})
        parse.assert_called_once_with(path, document_id='doc-1', source_version='b' * 64)


class ImageSignatureTests(unittest.TestCase):
    """The declared media types must be the ones the byte sniffer really answers."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def _write(self, suffix, image_format, size=(WIDTH, HEIGHT)):
        path = self.root / f'sample{suffix}'
        Image.new('RGB', size, 'white').save(path, image_format)
        return path

    def test_every_supported_suffix_is_recognised_as_the_declared_media_type(self):
        for suffix, image_format, media_type in FORMATS:
            with self.subTest(suffix=suffix):
                self.assertEqual(contract.detect_media_type(self._write(suffix, image_format)),
                                 media_type)

    def test_the_adapter_decodes_every_declared_format_at_its_own_pixel_size(self):
        for suffix, image_format, _ in FORMATS:
            with self.subTest(suffix=suffix):
                path = self._write(suffix, image_format, size=(320, 90))
                with mock.patch.object(ocr, 'deskew', side_effect=_identity_deskew):
                    blocks, detail = ocr.image_blocks(path, ocr=_recognizer((5, 5, '产品A', .99)))
                self.assertEqual((detail['image_width'], detail['image_height']), (320, 90))
                self.assertEqual(detail['dpi'], 72)
                self.assertEqual(detail['image_coordinate_space'], 'pixel')
                self.assertEqual(len(blocks), 1)
                self.assertEqual(blocks[0]['bbox'], [5.0, 5.0, 65.0, 35.0])


class ImageContractTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.path = self.root / 'scan.png'
        Image.new('RGB', (WIDTH, HEIGHT), 'white').save(self.path, 'PNG')
        self.sha = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.addCleanup(self.directory.cleanup)

    def tearDown(self):
        contract._unregister_adapter(image_adapter.ADAPTER)

    def _parse(self, *rows, **kwargs):
        with mock.patch.object(ocr, 'deskew', side_effect=_identity_deskew):
            return image_adapter.parse(self.path, document_id='doc-img',
                                       ocr_engine=_recognizer(*rows), **kwargs)

    def test_a_recognised_row_becomes_a_pixel_locator_and_a_paragraph(self):
        result = self._parse((10, 20, '产品A', .99))
        payload = result.payload
        block = payload['blocks'][0]

        self.assertEqual(payload['parse_status'], 'parsed')
        self.assertEqual(block['block_type'], 'paragraph')
        self.assertEqual(block['text'], '产品A')
        self.assertEqual(block['ocr_confidence'], .99)
        self.assertEqual(block['reading_order'], 0)
        self.assertEqual(block['parser_version'], image_adapter.CONTRACT_PARSER_VERSION)
        locator = block['locator']
        self.assertEqual(locator['locator_kind'], 'image_region')
        self.assertEqual(locator['bbox'], [10.0, 20.0, 70.0, 50.0])
        self.assertEqual(locator['image_width'], WIDTH)
        self.assertEqual(locator['image_height'], HEIGHT)
        self.assertEqual(locator['unit'], 'px')
        self.assertEqual(locator['coordinate_system'], 'top-left')
        self.assertEqual(locator['image_id'], 'scan.png#1')
        self.assertEqual(contract.validate_locator(locator).payload, locator)

    def test_an_image_block_claims_no_page_number(self):
        block = self._parse((10, 20, '产品A', .99)).payload['blocks'][0]

        self.assertNotIn('page_no', block,
                         'an image has no page; a page number here would be invented')

    def test_the_content_hash_and_block_ids_are_stable_and_unique(self):
        first = self._parse((10, 20, '甲', .99), (10, 60, '乙', .98)).payload
        second = self._parse((10, 20, '甲', .99), (10, 60, '乙', .98)).payload

        self.assertEqual([b['block_id'] for b in first['blocks']],
                         [b['block_id'] for b in second['blocks']])
        self.assertEqual(len({b['block_id'] for b in first['blocks']}), 2)
        self.assertEqual([b['content_hash'] for b in first['blocks']],
                         [b['content_hash'] for b in second['blocks']])

    def test_the_source_version_defaults_to_the_content_hash_of_the_bytes(self):
        payload = self._parse((10, 20, '产品A', .99)).payload

        self.assertEqual(payload['manifest']['source_sha256'], self.sha)
        self.assertEqual(payload['blocks'][0]['source_version'], self.sha)

    def test_an_explicit_source_version_is_kept(self):
        payload = self._parse((10, 20, '产品A', .99), source_version='v9').payload

        self.assertEqual(payload['blocks'][0]['source_version'], 'v9')
        locator = payload['blocks'][0]['locator']
        self.assertEqual(locator['source_version'], 'v9')

    def test_the_ocr_heading_heuristic_carries_a_heading_level_into_the_block(self):
        payload = self._parse((10, 20, '一、总则', .99)).payload

        self.assertEqual(payload['blocks'][0]['block_type'], 'title')
        self.assertEqual(payload['blocks'][0]['heading_level'], 2)

    def test_low_confidence_rows_are_dropped_rather_than_published(self):
        result = self._parse((10, 20, '产品A', .99), (10, 60, '猜测', .4))
        payload = result.payload

        self.assertEqual([b['text'] for b in payload['blocks']], ['产品A'])
        # `recognized_lines` counts what passed the floor; the rejected candidate is kept as
        # a candidate, never as a block.
        self.assertEqual(payload['manifest']['ocr']['recognized_lines'], 1)

    def test_an_image_with_no_recognised_text_is_failed_not_blank_parsed(self):
        result = self._parse()
        payload = result.payload

        self.assertEqual(payload['parse_status'], 'failed')
        self.assertEqual(payload['blocks'], [])
        self.assertEqual(payload['unsupported_features'], [image_adapter.NO_TEXT_CODE])
        self.assertEqual(payload['failed_scope'],
                         [{'kind': 'object', 'ref': 'scan.png#1', 'status': 'failed',
                           'detail': image_adapter.NO_TEXT_CODE}])

    def test_the_block_cap_is_declared_as_partial_with_its_cause(self):
        payload = self._parse((10, 20, '甲', .99), (10, 60, '乙', .99),
                              max_blocks=1).payload

        self.assertEqual(payload['parse_status'], 'partial')
        self.assertIn('block_limit_reached', payload['unsupported_features'])
        self.assertEqual(payload['manifest']['limits']['max_blocks'], 1)
        self.assertEqual(len(payload['blocks']), 1)

    def test_the_quality_findings_report_the_ocr_coverage(self):
        payload = self._parse((10, 20, '甲', .99), (10, 60, '乙', .4)).payload

        coverage = [item for item in payload['quality_findings']
                    if item['code'] == 'ocr_coverage'][0]
        self.assertEqual(coverage['detail']['recognized_lines'], 1)
        self.assertEqual(coverage['detail']['low_confidence_candidates'], 1)

    def test_the_result_is_validated_by_the_same_seam_every_format_uses(self):
        with registered():
            result = self._parse((10, 20, '产品A', .99))
        payload = result.payload

        self.assertEqual(payload['classification']['detected_media_type'], 'image/png')
        self.assertEqual(payload['adapter_capabilities'], list(image_adapter.CAPABILITIES))
        self.assertEqual(payload['manifest']['adapter'], image_adapter.ADAPTER)
        self.assertEqual(payload['contract_version'], contract.CONTRACT_VERSION)
        self.assertEqual(contract.validate_parse_result(payload).payload, payload)

    def test_the_payload_survives_a_json_round_trip(self):
        payload = self._parse((10, 20, '产品A', .99)).payload

        self.assertEqual(json.loads(json.dumps(payload, ensure_ascii=False)), payload)


class ImageRefusalTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.addCleanup(self.directory.cleanup)

    def tearDown(self):
        contract._unregister_adapter(image_adapter.ADAPTER)

    def _error(self, callable_):
        with self.assertRaises(HTTPException) as caught:
            callable_()
        return caught.exception.detail

    def test_bytes_that_only_claim_to_be_an_image_are_refused(self):
        broken = self.root / 'broken.png'
        broken.write_bytes(b'\x89PNG\r\n\x1a\n' + b'not really a png')
        self.assertEqual(contract.detect_media_type(broken), 'image/png')

        detail = self._error(lambda: image_adapter.parse_image(broken, document_id='doc-1'))

        self.assertEqual(detail['error_code'], 'IMAGE_DECODE_FAILED')

    def test_the_pixel_ceiling_is_checked_before_any_ocr_runs(self):
        path = self.root / 'big.png'
        Image.new('RGB', (WIDTH, HEIGHT), 'white').save(path, 'PNG')
        engine = mock.Mock()

        with mock.patch.object(ocr, 'MAX_IMAGE_PIXELS', 1000):
            detail = self._error(lambda: image_adapter.parse_image(
                path, document_id='doc-1', ocr_engine=engine))

        self.assertEqual(detail['error_code'], 'IMAGE_PIXELS_EXCEEDED')
        engine.assert_not_called()

    def test_an_image_dispatched_as_something_else_is_refused_by_its_real_type(self):
        path = self.root / 'doc.pdf'
        path.write_bytes(b'%PDF-1.7\n' + bytes(64))

        detail = self._error(lambda: image_adapter.parse_image(path, document_id='doc-1'))

        self.assertEqual(detail['error_code'], 'PARSE_ADAPTER_UNSUPPORTED')
        self.assertEqual(detail['details']['reason'], 'media_type_not_an_image')
        self.assertEqual(detail['details']['detected'], 'application/pdf')

    def test_an_over_long_document_id_is_refused_before_reading_the_image(self):
        path = self.root / 'scan.png'
        Image.new('RGB', (WIDTH, HEIGHT), 'white').save(path, 'PNG')

        detail = self._error(lambda: image_adapter.parse_image(path, document_id='d' * 65))

        self.assertEqual(detail['error_code'], 'PARSE_RESULT_INVALID')
        self.assertEqual(detail['details']['reason'], 'document_id_too_long')

    def test_a_missing_file_is_not_reported_as_an_unreadable_image(self):
        with self.assertRaises(FileNotFoundError):
            image_adapter.parse_image(self.root / 'absent.png', document_id='doc-1')


if __name__ == '__main__':
    unittest.main()
