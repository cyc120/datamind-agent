"""Standalone-image adapter: PNG / JPEG / TIFF / BMP / WebP / GIF into the parse contract.

Why this exists: an image was the one common upload the registry could not route at all.
`detect_media_type` already answered `image/png` for the bytes, but no plugin claimed the
suffix and no adapter could be dispatched, so a scan that was not wrapped in a PDF was
refused with 415. The pixel-OCR chain that reads scanned PDF pages already existed; this
adapter feeds one image into that same chain instead of writing a second one, and the
chunk/index path then treats the resulting blocks exactly like any other contract block.

Two coordinate facts are stated rather than assumed:

* the locator is `image_region` in **the image's own pixels** (`unit='px'`,
  `coordinate_system='top-left'`), so the rectangle a citation names is the rectangle an
  operator sees in an image viewer — no DPI conversion sits between them;
* the image's size is the size of the **decoded** pixels, not a number read from metadata.
  A source claiming 300 dpi in its header cannot therefore move a bbox.

An image that decodes but yields no text is reported as `failed` with an empty block list
and a `failed_scope` entry, never as a blank "parsed" document. A decode failure, a byte
ceiling or a pixel ceiling is refused with its own stable code, because "these bytes cannot
be read as an image" and "this host will not decode something this large" are facts about
the input and the environment, not a document that parsed to nothing.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from datamind import parse_contract

from . import ocr

ADAPTER = 'image-native'
CONTRACT_PARSER_VERSION = 'image-adapter-v1'
#: The capability set this adapter really provides. `pixel_ocr` is the whole point; `tables`
#: is the same heuristic recovery the scanned-PDF path runs, claimed with the same caveat —
#: a table that is not fully recovered is declared as `TABLE_STRUCTURE_NOT_RECOVERED`
#: instead of being published as a clean read.
CAPABILITIES = ('pixel_ocr', 'tables')
MEDIA_TYPES = tuple(ocr.IMAGE_MEDIA_TYPES)
EXTENSIONS = tuple(extension for group in ocr.IMAGE_MEDIA_TYPES.values() for extension in group)
MAX_BLOCKS = 2000
#: The stable code for a decoded image in which no text passed the confidence floor.
NO_TEXT_CODE = 'IMAGE_NO_TEXT_RECOGNIZED'


def register_adapters():
    """Register the image adapter for every image media type (idempotent)."""
    if ADAPTER in parse_contract.registered_adapters():
        return ADAPTER
    parse_contract.register_adapter(ADAPTER, media_types=list(MEDIA_TYPES),
                                    capabilities=list(CAPABILITIES), handler=parse_image)
    return ADAPTER


def _block_identifier(document_id, index):
    """A stable block id whose only inputs are the document and the block's position."""
    material = f'{document_id}\x1f{index}'.encode('utf-8')
    return 'img-' + hashlib.sha256(material).hexdigest()[:32]


def _content_hash(document_id, source_version, index, text, locator):
    return hashlib.sha256(repr([document_id, source_version, CONTRACT_PARSER_VERSION, index,
                                text or '', locator]).encode('utf-8')).hexdigest()


def _locator(*, document_id, source_version, image_id, width, height, bbox):
    """Build and validate one `image_region` locator in the image's own pixels."""
    return parse_contract.validate_locator({
        'locator_kind': 'image_region', 'document_id': document_id,
        'source_version': source_version, 'image_id': image_id,
        'image_width': width, 'image_height': height, 'bbox': list(bbox),
        'unit': 'px', 'coordinate_system': 'top-left', 'rotation_degrees': 0}).payload


def _native_attributes(detail):
    """The OCR facts a reader block carries on top of its locator."""
    return {'route': detail.get('route'), 'ocr_version': detail.get('ocr_version'),
            'skew_degrees': detail.get('skew_degrees'), 'image_coordinate_space': 'pixel'}


def _block(document_id, source_version, index, source, *, image_id, width, height, detail):
    text = source.get('text') if isinstance(source.get('text'), str) else ''
    locator = _locator(document_id=document_id, source_version=source_version, image_id=image_id,
                       width=width, height=height, bbox=source['bbox'])
    payload = {'block_id': _block_identifier(document_id, index), 'document_id': document_id,
               'source_version': source_version, 'parser_version': CONTRACT_PARSER_VERSION,
               'block_type': source.get('block_type') or 'paragraph', 'text': text,
               'native_attributes': _native_attributes(detail), 'reading_order': index,
               'locator': locator, 'quality': {},
               'content_hash': _content_hash(document_id, source_version, index, text, locator)}
    # Only fields the OCR really produced are carried; a missing heading level stays absent
    # rather than being defaulted. `page_no` is deliberately absent: an image has no page.
    for key in ('ocr_confidence', 'bbox', 'heading_level', 'table_cells'):
        if source.get(key) is not None:
            payload[key] = source[key]
    return payload


def _quality_findings(detail, recognized_lines):
    findings = [{'code': warning, 'detail': 'pixel OCR warning'}
                for warning in (detail.get('warnings') or [])]
    findings.append({'code': 'ocr_coverage',
                     'detail': {'recognized_lines': recognized_lines,
                                'low_confidence_candidates': len(
                                    detail.get('low_confidence_candidates') or []),
                                'model_confidence_mean': detail.get('model_confidence_mean')}})
    return findings


def _result(*, media_type, source_name, source_sha256, image_id, width, height, blocks,
            parse_status, unsupported=(), failed_scope=(), detail, max_blocks):
    return {'classification': {'detected_media_type': media_type, 'source_name': source_name},
            'adapter_capabilities': list(CAPABILITIES),
            'blocks': blocks, 'relations': [],
            'parsed_scope': [{'kind': 'object', 'ref': block['block_id'], 'status': 'parsed'}
                             for block in blocks],
            'failed_scope': list(failed_scope),
            'quality_findings': _quality_findings(detail, len(blocks)),
            'unsupported_features': list(unsupported),
            'artifact_refs': [],
            'manifest': {'parser_version': CONTRACT_PARSER_VERSION, 'adapter': ADAPTER,
                         'source_name': source_name, 'source_sha256': source_sha256,
                         'image_id': image_id, 'image_width': width, 'image_height': height,
                         'ocr': {'backend': 'RapidOCR', 'ocr_version': ocr.OCR_VERSION,
                                 'route': detail.get('route'), 'dpi': detail.get('dpi'),
                                 'skew_degrees': detail.get('skew_degrees'),
                                 'recognized_lines': detail.get('recognized_lines'),
                                 'warnings': list(detail.get('warnings') or [])},
                         'limits': {'max_blocks': max_blocks,
                                    'max_image_pixels': ocr.MAX_IMAGE_PIXELS,
                                    'max_image_bytes': ocr.MAX_IMAGE_BYTES}},
            'parse_status': parse_status}


def parse_image(path, *, document_id, source_version=None, ocr_engine=None,
                table_recognizer=None, image_id=None, max_blocks=MAX_BLOCKS):
    """Map one standalone image into a contract payload (validated by `dispatch`).

    `source_version` defaults to the staged bytes' own SHA-256, exactly as the DXF reader
    does: the version identity of an upload is its content, and inventing anything else
    would make two different images share a version.
    """
    parse_contract.require_document_id(document_id, code='PARSE_RESULT_INVALID', subject='image')
    source_name = Path(path).name
    source_sha256 = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    version = source_version or source_sha256
    if not isinstance(version, str) or not version:
        parse_contract.fail('PARSE_BLOCK_INVALID', subject='image', reason='source_version')
    identity = image_id if isinstance(image_id, str) and image_id else f'{source_name}#1'
    media_type = parse_contract.detect_media_type(path)
    if media_type not in MEDIA_TYPES:
        # Reached when a caller dispatches image bytes under the wrong media type; the file
        # is refused with the type it really carries instead of being parsed as something else.
        parse_contract.fail('PARSE_ADAPTER_UNSUPPORTED', subject='image',
                            reason='media_type_not_an_image', detected=media_type)
    try:
        blocks, detail = ocr.image_blocks(path, ocr=ocr_engine, table_recognizer=table_recognizer)
    except ocr.OcrWorkerError as error:
        parse_contract.fail(error.code, subject='image', source_name=source_name)
    width, height = detail['image_width'], detail['image_height']
    kept = list(blocks[:max_blocks])
    mapped = [_block(document_id, version, index, source, image_id=identity, width=width,
                     height=height, detail=detail) for index, source in enumerate(kept)]
    unsupported = []
    if len(blocks) > len(kept):
        unsupported.append('block_limit_reached')
    if not mapped:
        unsupported.append(NO_TEXT_CODE)
        return _result(media_type=media_type, source_name=source_name,
                       source_sha256=source_sha256, image_id=identity, width=width,
                       height=height, blocks=[], parse_status='failed',
                       unsupported=unsupported,
                       failed_scope=[{'kind': 'object', 'ref': identity, 'status': 'failed',
                                      'detail': NO_TEXT_CODE}],
                       detail=detail, max_blocks=max_blocks)
    return _result(media_type=media_type, source_name=source_name,
                   source_sha256=source_sha256, image_id=identity, width=width, height=height,
                   blocks=mapped, parse_status='partial' if unsupported else 'parsed',
                   unsupported=unsupported, detail=detail, max_blocks=max_blocks)


def parse(path, *, document_id, source_version=None, **options):
    """Detect the image type and dispatch through the registered image adapter.

    Routing through `dispatch` (rather than calling :func:`parse_image` directly) is what
    keeps the result validated by the contract before any caller can store it, and it means
    an image never bypasses the same seam every other format goes through.
    """
    register_adapters()
    detected = parse_contract.detect_media_type(path)
    return parse_contract.dispatch(detected, path=path, document_id=document_id,
                                   source_version=source_version, **options)
