"""Local pixel-only OCR with reading rows, confidence and inverse page coordinates."""
from functools import lru_cache
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import re
import subprocess
import sys

import cv2
import numpy as np
from fastapi import HTTPException

from datamind import task_budget

OCR_VERSION = "rapidocr-tables-v2"
OCR_DPI = 240
MIN_CONFIDENCE = 0.75
OCR_DEADLINE_SECONDS = 180.0
OCR_SLOTS = 2
OCR_SLOT_NAME = 'ocr-page'
OCR_MARKER = "DATAMIND_OCR_RESULT:"
ROOT = Path(__file__).resolve().parents[1]

#: Standalone-image ceilings. A byte cap alone does not bound a decode: 16 MiB of PNG can
#: legitimately expand past 100 megapixels, so the decoded pixel count is checked as well
#: and both limits fail closed with a stable code instead of an OOM kill.
MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_BYTES = 64 * 1024 * 1024

#: The media types a standalone image can arrive as, and the suffix each one is staged
#: under. The keys are exactly what `datamind.parse_contract.detect_media_type` answers for
#: those bytes, so the plugin declaration, the signature sniff and the adapter cannot drift.
IMAGE_MEDIA_TYPES = {
    'image/png': ('.png',),
    'image/jpeg': ('.jpg', '.jpeg'),
    'image/tiff': ('.tif', '.tiff'),
    'image/bmp': ('.bmp',),
    'image/webp': ('.webp',),
    'image/gif': ('.gif',),
}


class OcrWorkerError(RuntimeError):
    """Stable bounded-OCR failure; the code is recorded as a parse gap."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


@lru_cache(maxsize=1)
def engine():
    from rapidocr import RapidOCR
    return RapidOCR(params={"Global.log_level": "error", "Global.text_score": 0.3,
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1})


def model_manifest(ocr=None):
    ocr = ocr or engine()
    root = Path(ocr.cfg.Global.model_root_dir)
    return {"backend": "RapidOCR", "package_version": version("rapidocr"),
            "model_source": "PaddleOCR (Baidu); ONNX conversion by RapidAI",
            "upstream": "https://github.com/RapidAI/RapidOCR",
            "models": [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                       for p in sorted(root.glob("*.onnx"))]}


def deskew(image):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    lines = cv2.HoughLinesP(cv2.Canny(gray, 50, 150), 1, np.pi / 1800, 100,
                          minLineLength=image.shape[1] * 0.35, maxLineGap=15)
    angles = []
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
            if abs(angle) <= 5:
                angles.append(float(angle))
    angle = float(np.median(angles)) if angles else 0.0
    h, w = image.shape[:2]
    transform = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    processed = cv2.warpAffine(image, transform, (w, h), borderValue=(255, 255, 255))
    return processed, transform, angle


def group_rows(lines):
    """Keep spatially adjacent cells together without inferring missing headers/values."""
    groups = []
    for line in sorted(lines, key=lambda x: (np.mean(np.array(x["box"])[:, 1]), np.min(np.array(x["box"])[:, 0]))):
        box = np.array(line["box"])
        cy = float(box[:, 1].mean())
        height = float(np.ptp(box[:, 1]))
        if groups and abs(cy - groups[-1]["cy"]) <= min(height, groups[-1]["height"]) * 0.55:
            groups[-1]["lines"].append(line)
        else:
            groups.append({"cy": cy, "height": height, "lines": [line]})
    return [sorted(g["lines"], key=lambda x: np.min(np.array(x["box"])[:, 0])) for g in groups]


def region_blocks(page, page_no, bbox, *, ocr=None):
    """OCR a rendered page region, mapping recognised boxes back to page coordinates.

    Region OCR currently accepts unrotated pages only. Existing PDF text extraction uses
    unrotated boxes while the contract's page dimensions use the displayed page rect, so
    pretending these coordinate systems agree on rotated pages would create false locators.
    """
    import pymupdf

    if page.rotation:
        raise OcrWorkerError("OCR_ROTATED_PAGE_UNSUPPORTED")
    clip = pymupdf.Rect(bbox) & page.rect
    if clip.is_empty or clip.is_infinite:
        raise OcrWorkerError("OCR_REGION_INVALID")
    pix = page.get_pixmap(dpi=OCR_DPI, alpha=False, clip=clip)
    image = cv2.imdecode(np.frombuffer(pix.tobytes("png"), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise OcrWorkerError("OCR_REGION_INVALID")
    processed, transform, _ = deskew(image)
    result = (ocr or engine())(processed)
    inverse = cv2.invertAffineTransform(transform)
    lines = []
    for box, text, score in zip(result.boxes if result.boxes is not None else [], result.txts or [], result.scores or []):
        if float(score) < MIN_CONFIDENCE or not str(text).strip():
            continue
        lines.append({"box": np.asarray(box).tolist(), "text": str(text), "confidence": float(score)})
    blocks = []
    for row in group_rows(lines):
        points = np.concatenate([np.asarray(line["box"]) for line in row])
        raw = cv2.transform(points.reshape(1, -1, 2).astype(np.float32), inverse)[0]
        # get_pixmap rounds clip bounds to device pixels; pix.x/y retain this offset.
        raw[:, 0] = (raw[:, 0] + pix.x) * (72 / OCR_DPI)
        raw[:, 1] = (raw[:, 1] + pix.y) * (72 / OCR_DPI)
        box = [max(clip.x0, float(raw[:, 0].min())), max(clip.y0, float(raw[:, 1].min())),
               min(clip.x1, float(raw[:, 0].max())), min(clip.y1, float(raw[:, 1].max()))]
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        blocks.append({"page_no": page_no, "bbox": [round(x, 2) for x in box],
                       "block_type": "paragraph", "heading_level": None, "table_cells": None,
                       "text": " | ".join(line["text"] for line in row),
                       "ocr_confidence": min(line["confidence"] for line in row)})
    return blocks, {"route": "region_ocr", "warnings": ["OCR_CONFIDENCE_UNCALIBRATED"]}


def _region_worker(pdf_path, page_no, bbox):
    import pymupdf
    with pymupdf.open(pdf_path) as document:
        return region_blocks(document[page_no - 1], page_no, bbox)


def region_blocks_bounded(pdf_path, page_no, bbox, *, deadline_s, dsn=None, slots=None):
    """Run one cropped OCR inference in a killable process with a wall-clock limit."""
    def run():
        # Inherit the upload wave's process group: if the wave itself is killed, the
        # OCR child must die with it. A nested task_budget worker creates a new session
        # and can otherwise outlive its killed supervisor.
        program = ("import contextlib,json,sys\n"
                   "from ingestion.ocr import _region_worker\n"
                   "with contextlib.redirect_stdout(sys.stderr):\n"
                   " value=_region_worker(*json.load(sys.stdin))\n"
                   "sys.stdout.write(json.dumps(value,ensure_ascii=False))\n")
        try:
            result = subprocess.run([sys.executable, '-c', program],
                input=json.dumps([str(pdf_path), page_no, list(bbox)]), text=True,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=deadline_s,
                check=False)
        except subprocess.TimeoutExpired:
            raise OcrWorkerError('OCR_TIMEOUT')
        if result.returncode != 0:
            raise OcrWorkerError('OCR_FAILED')
        try:
            return json.loads(result.stdout)
        except (ValueError, TypeError):
            raise OcrWorkerError('OCR_FAILED')
    try:
        if dsn:
            with task_budget.resource_slot(dsn, OCR_SLOT_NAME,
                    slots or task_budget.configured_slots(OCR_SLOTS)):
                value = run()
        else:
            value = run()
    except HTTPException as error:
        code = error.detail.get('error_code') if isinstance(error.detail, dict) else None
        raise OcrWorkerError(code or 'OCR_FAILED')
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise OcrWorkerError('OCR_FAILED')
    return value[0], value[1]


def _blocks_from_image(image, page_size, page_no, *, dpi, ocr=None, table_recognizer=None,
                       render_sha256=None):
    """The shared OCR body: one decoded image in, contract-shaped blocks and detail out.

    `dpi` is the pixel density the image was rasterised at, used to convert render pixels
    into the coordinate space the caller declares: `72 / dpi`. A caller that hands over the
    image's own pixels with `dpi=72` therefore gets bboxes in image pixels with no scaling
    at all, which is what the standalone-image path needs; the PDF path passes the page's
    displayed size and its own render density so nothing about existing locators changes.
    """
    processed, transform, angle = deskew(image)
    result = (ocr or engine())(processed)
    lines, rejected = [], []
    for box, text, score in zip(result.boxes if result.boxes is not None else [], result.txts or [], result.scores or []):
        line = {"box": np.asarray(box).tolist(), "text": text, "confidence": float(score)}
        (lines if score >= MIN_CONFIDENCE else rejected).append(line)
    inverse = cv2.invertAffineTransform(transform)
    width, height = float(page_size[0]), float(page_size[1])
    blocks = []
    for row in group_rows(lines):
        points = np.concatenate([np.array(line["box"]) for line in row])
        raw = cv2.transform(points.reshape(1, -1, 2).astype(np.float32), inverse)[0]
        raw = raw * (72 / dpi)
        bbox = [max(0, float(raw[:, 0].min())), max(0, float(raw[:, 1].min())),
                min(width, float(raw[:, 0].max())), min(height, float(raw[:, 1].max()))]
        text = " | ".join(line["text"] for line in row)
        heading = bool(re.match(r"^[一二三四五六七八九十]+[、．.]", text))
        blocks.append({"page_no": page_no, "bbox": [round(x, 2) for x in bbox],
            "block_type": "title" if heading else "paragraph", "heading_level": 2 if heading else None,
            "text": text, "table_cells": None, "ocr_confidence": min(line["confidence"] for line in row)})
    tables, table_findings = [], []
    if ocr is None or table_recognizer is not None:
        from ingestion.tables import recover
        tables, table_findings = recover(processed, lines, inverse=inverse,
            page_size=[width, height], dpi=dpi, page_no=page_no, group_rows=group_rows,
            recognizer=table_recognizer)
        # Recovered cells replace rows; text outside the table stays in reading order.
        blocks = [b for b in blocks if not any(t["bbox"][0] <= (b["bbox"][0]+b["bbox"][2])/2 <= t["bbox"][2]
            and t["bbox"][1] <= (b["bbox"][1]+b["bbox"][3])/2 <= t["bbox"][3] for t in tables)] + tables
    warnings = ["OCR_CONFIDENCE_UNCALIBRATED"]
    if not tables or any(t["table_cells"]["structure_status"] != "recovered" for t in tables):
        warnings.append("TABLE_STRUCTURE_NOT_RECOVERED")
    detail = {"page_no": page_no, "route": "pixel_ocr", "ocr_version": OCR_VERSION,
              "dpi": dpi, "skew_degrees": round(angle, 4),
              "raw_to_processed_px": transform.tolist(), "processed_to_raw_px": inverse.tolist(),
              "render_sha256": render_sha256,
              "recognized_lines": len(lines), "low_confidence_candidates": rejected,
              "model_confidence_min": min((line["confidence"] for line in lines), default=None),
              "model_confidence_mean": float(np.mean([line["confidence"] for line in lines])) if lines else None,
              "tables": table_findings, "warnings": warnings}
    return blocks, detail


def page_blocks(page, page_no, *, ocr=None, table_recognizer=None):
    pix = page.get_pixmap(dpi=OCR_DPI, alpha=False)
    image = cv2.imdecode(np.frombuffer(pix.tobytes("png"), dtype=np.uint8), cv2.IMREAD_COLOR)
    return _blocks_from_image(image, (page.rect.width, page.rect.height), page_no,
                              dpi=OCR_DPI, ocr=ocr, table_recognizer=table_recognizer,
                              render_sha256=hashlib.sha256(pix.tobytes("png")).hexdigest())


def image_blocks(path, *, ocr=None, table_recognizer=None):
    """OCR one standalone image in **its own pixel space**.

    The image's own pixels are the coordinate space: nothing is upscaled or downscaled, so
    a bbox is the same pixel rectangle an operator sees in an image viewer, and the locator
    built from it declares `unit='px'` rather than a page's points. Two decode facts are
    worth stating instead of hiding: a 16-bit or greyscale source is decoded to 8-bit BGR
    by OpenCV, and only the first frame of a multi-frame GIF/TIFF is read — the frame count
    is reported in the detail so a caller can see that the rest was not read.
    """
    raw = Path(path).read_bytes()
    if len(raw) > MAX_IMAGE_BYTES:
        raise OcrWorkerError("IMAGE_BYTES_EXCEEDED")
    image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise OcrWorkerError("IMAGE_DECODE_FAILED")
    height, width = image.shape[:2]
    if width * height > MAX_IMAGE_PIXELS:
        raise OcrWorkerError("IMAGE_PIXELS_EXCEEDED")
    blocks, detail = _blocks_from_image(image, (width, height), 1, dpi=72, ocr=ocr,
                                       table_recognizer=table_recognizer,
                                       render_sha256=hashlib.sha256(raw).hexdigest())
    detail["image_width"] = width
    detail["image_height"] = height
    detail["image_frames_read"] = 1
    detail["image_coordinate_space"] = "pixel"
    return blocks, detail


def page_blocks_bounded(pdf_path, page_no, *, dsn=None, deadline_s=None, slots=None, grace_s=None):
    """Recognise one page in its own process group under the shared task budget.

    Returns the same `(blocks, detail)` pair as `page_blocks`. Failures raise
    `OcrWorkerError` with a stable code so the caller records a parse gap instead of
    publishing partial pixels as a complete page.
    """
    if not isinstance(page_no, int) or isinstance(page_no, bool) or page_no < 1:
        raise OcrWorkerError("OCR_PAGE_NUMBER_INVALID")
    payload = json.dumps({"pdf_path": str(pdf_path), "page_no": page_no})

    def run():
        return task_budget.run_bounded_command(
            [sys.executable, str(ROOT / "ingestion" / "ocr_worker.py")], payload,
            deadline_s=deadline_s or OCR_DEADLINE_SECONDS, grace_s=grace_s,
            fallback_error_code="OCR_FAILED")

    try:
        if dsn:
            # Bound simultaneous native OCR sessions across processes.
            with task_budget.resource_slot(dsn, OCR_SLOT_NAME,
                                           slots or task_budget.configured_slots(OCR_SLOTS)):
                outcome = run()
        else:
            outcome = run()
    except HTTPException as error:
        code = error.detail.get('error_code') if isinstance(error.detail, dict) else None
        raise OcrWorkerError(code or "OCR_FAILED")
    if outcome['status'] == 'timeout':
        raise OcrWorkerError("OCR_TIMEOUT")
    if outcome['status'] == 'cancelled':
        raise OcrWorkerError("OCR_CANCELLED")
    if outcome['status'] != 'ok':
        raise OcrWorkerError("OCR_FAILED")
    line = next((item for item in reversed(outcome['stdout'].splitlines())
                 if item.startswith(OCR_MARKER)), None)
    if not line:
        raise OcrWorkerError("OCR_FAILED")
    try:
        result = json.loads(line.split(":", 1)[1])
        blocks, detail = result["blocks"], result["detail"]
        if not isinstance(blocks, list) or not isinstance(detail, dict):
            raise ValueError("shape")
        return blocks, detail
    except (ValueError, KeyError, TypeError):
        raise OcrWorkerError("OCR_FAILED")
