"""Coordinate helpers for PDF content rendered as page images.

PyMuPDF's ``Page.get_text`` emits points in the unrotated crop-box coordinate
system, while ``Page.get_pixmap`` and ``Page.rect`` use the displayed rotation.
Convert native text / image boxes into the latter before storing page locators.
Table detection and whole-page OCR use rendered coordinates already and must
not pass through this conversion a second time.
"""
from __future__ import annotations

import math

import pymupdf


def displayed_native_bbox(page, bbox):
    """Map a native text/image bbox to visible page points, clipping at the crop box.

    Returns None for invalid or fully invisible boxes. It never guesses coordinates
    for missing or degenerate geometry. Coordinates and page images then share the
    same origin, rotation and crop even for non-square pages.
    """
    try:
        if len(bbox) != 4 or any(not math.isfinite(float(x)) for x in bbox):
            return None
        rect = pymupdf.Rect(bbox)
        if rect.is_empty or rect.is_infinite:
            return None
        displayed = (rect * page.rotation_matrix) & page.rect
    except (TypeError, ValueError, OverflowError):
        return None
    if displayed.is_empty or displayed.is_infinite:
        return None
    # Keep full precision. Rounding a clipped edge can otherwise put it beyond a
    # fractional page width or height and cause the locator contract to reject it.
    return [float(value) for value in displayed]
