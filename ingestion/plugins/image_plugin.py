"""Built-in parser plugin for standalone images (PNG / JPEG / TIFF / BMP / WebP / GIF).

The declaration names the adapter ``ingestion.image_adapter`` registers and claims the same
capability set, so the plugin inventory and the contract adapter cannot drift apart (the
same discipline the PDF and Office plugins follow). The media types and extensions are
literals here rather than imported constants because this module is imported by
``ingestion.plugins`` at process start, while ``ingestion.image_adapter`` pulls in
``ingestion.ocr`` and through it OpenCV and RapidOCR; ``tests/test_image_adapter.py`` pins
the literals against both ``image_adapter`` and ``ocr.IMAGE_MEDIA_TYPES`` so the duplication
cannot become a disagreement.

Importing this module costs nothing heavy (G7): the adapter, the OCR chain and ``pymupdf``
are imported inside :func:`parse` only.
"""
from __future__ import annotations

from datamind.plugin.manifest import ParserPluginManifest

MANIFEST = ParserPluginManifest(
    'image-native', '1.0.0',
    ('image/png', 'image/jpeg', 'image/tiff', 'image/bmp', 'image/webp', 'image/gif'),
    ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp', '.gif'),
    capabilities=('pixel_ocr', 'tables'),
    loader='ingestion.plugins.image_plugin:parse')


def parse(path, document_id, source_version, options=None):
    """Parse one image and summarise what the OCR coverage was.

    ``options`` is part of the uniform plugin signature. Test callers may pass
    ``ocr_engine``/``table_recognizer`` through it so a deterministic recogniser can be
    injected; the upload path passes the claim, whose other keys the adapter does not
    accept, so nothing is silently swallowed by an option a handler ignored.
    """
    from ingestion import image_adapter

    known = {key: value for key, value in (options or {}).items()
             if key in ('ocr_engine', 'table_recognizer', 'image_id', 'max_blocks')}
    result = image_adapter.parse(path, document_id=document_id,
                                 source_version=source_version, **known)
    manifest = result.payload['manifest']
    return result, {'image_ocr': manifest['ocr']}
