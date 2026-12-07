"""Pure numeric, citation, and abstention grounding checks for synthesized answers.

Standard library only (no LLM client, database, or FastAPI imports) so grounding
rules can be inspected and unit-tested independently of provider orchestration.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
import unicodedata

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])-?\d+(?:,\d{3})*(?:\.\d+)?%?")
_EMBEDDED_NUMBER_RE = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_CITATION_MARKER_RE = re.compile(r"\[(\d{1,3})\]")

_CHINESE_SMALL_NUMS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}

_ABSTAIN_MARKERS = (
    "没有找到", "未找到", "缺少", "不足", "暂无法", "无法直接", "未包含", "未覆盖", "暂无",
)


def _to_decimal(token: str) -> Decimal | None:
    cleaned = unicodedata.normalize("NFKC", token or "").replace(",", "").rstrip("%").strip()
    if not cleaned:
        return None
    try:
        return Decimal(cleaned).normalize()
    except (InvalidOperation, ValueError):
        return None


def _decimals_in_text(text: str, *, include_embedded: bool = False) -> set[Decimal]:
    normalized = unicodedata.normalize("NFKC", text or "")
    pattern = _EMBEDDED_NUMBER_RE if include_embedded else _NUMBER_RE
    found: set[Decimal] = set()
    for match in pattern.findall(normalized):
        dec = _to_decimal(match)
        if dec is not None:
            found.add(dec)
    return found


def _strip_markdown_list_ordinals(text: str, max_ordinal: int) -> str:
    """Remove leading markdown ordered-list prefixes like ``1. `` / ``2) `` within ``1..max_ordinal``."""
    if max_ordinal <= 0:
        return text
    lines = []
    for line in (text or "").splitlines():
        match = re.match(r"^(\s*)(\d{1,3})([.)、])\s+(.*)$", line)
        if match and 1 <= int(match.group(2)) <= max_ordinal:
            lines.append(match.group(1) + match.group(4))
        else:
            lines.append(line)
    return "\n".join(lines)


def _chinese_question_decimals(question: str) -> set[Decimal]:
    return {Decimal(val).normalize() for ch, val in _CHINESE_SMALL_NUMS.items() if ch in (question or "")}


def verify_sql_synthesis(text: str, question: str, result: dict) -> tuple[bool, str | None]:
    """Verify every numeric value in a synthesized SQL answer is grounded in executed data."""
    body = (text or "").strip()
    if not body:
        return False, "EMPTY_SYNTHESIS"
    rows = result.get("rows") or []
    columns = result.get("columns") or []
    row_count = int(result.get("row_count") or len(rows))
    findings = set(result.get("validator_findings") or [])

    allowed: set[Decimal] = set()
    allowed |= _decimals_in_text(question, include_embedded=True)
    allowed |= _chinese_question_decimals(question)
    allowed.add(Decimal(row_count).normalize())
    if row_count > 1:
        for i in range(1, min(row_count, 25) + 1):
            allowed.add(Decimal(i).normalize())
    if "ROW_LIMIT_REACHED" in findings:
        allowed.add(Decimal(100).normalize())
    if row_count > 25:
        allowed.add(Decimal(25).normalize())
    for col in columns:
        allowed |= _decimals_in_text(str(col), include_embedded=True)
    for param in result.get("bound_params") or []:
        allowed |= _decimals_in_text(str(param), include_embedded=True)
    if result.get("semantic_contract"):
        allowed |= _decimals_in_text(str(result["semantic_contract"]), include_embedded=True)
    for row in rows[:50]:
        for cell in row:
            if cell is None:
                continue
            allowed |= _decimals_in_text(str(cell), include_embedded=True)
            # Also add exact Decimal of numeric cells (handles "-12.50" vs "12.5").
            dec = _to_decimal(str(cell))
            if dec is not None:
                allowed.add(dec)
                allowed.add(abs(dec))
    if "EMPTY_RESULT" in findings:
        allowed.add(Decimal(0).normalize())

    cleaned = _strip_markdown_list_ordinals(body, max(row_count, 10))
    answer_nums = _decimals_in_text(cleaned, include_embedded=False)
    ungrounded = [n for n in answer_nums if n not in allowed]
    if ungrounded:
        return False, f"UNGROUNDED_SQL_NUMBER:{ungrounded[0]}"
    return True, None


def verify_rag_synthesis(text: str, question: str, result: dict) -> tuple[bool, str | None]:
    """Verify synthesized RAG answer keeps valid ``[n]`` markers, grounded numbers & OCR warnings."""
    body = (text or "").strip()
    if not body:
        return False, "EMPTY_SYNTHESIS"
    citations = result.get("citations") or []
    claims = result.get("claims") or []
    expected_numbers = {int(c["number"]) for c in citations if c.get("number") is not None}
    used_numbers = {int(m) for m in _CITATION_MARKER_RE.findall(body)}
    if not used_numbers:
        return False, "MISSING_CITATION_MARKERS"
    if not used_numbers <= expected_numbers:
        return False, "INVENTED_CITATION_MARKER"
    if not expected_numbers <= used_numbers:
        return False, "DROPPED_CITATION_MARKER"

    has_ocr_warning = any(
        (claim.get("verification") or {}).get("ocr_visually_verified") is False
        for claim in claims
    )
    if has_ocr_warning and not any(k in body for k in ("原图", "图片文字识别", "OCR")):
        return False, "DROPPED_OCR_WARNING"

    # Remove valid ``[n]`` markers before checking numeric grounding.
    without_markers = _CITATION_MARKER_RE.sub("", body)
    cleaned = _strip_markdown_list_ordinals(without_markers, max(len(claims), 6))
    allowed: set[Decimal] = set()
    allowed |= _decimals_in_text(question, include_embedded=True)
    allowed |= _chinese_question_decimals(question)
    for claim in claims:
        allowed |= _decimals_in_text(str(claim.get("text") or ""), include_embedded=True)
    for citation in citations:
        allowed |= _decimals_in_text(str(citation.get("quote") or ""), include_embedded=True)
        allowed |= _decimals_in_text(str(citation.get("title") or ""), include_embedded=True)
        if citation.get("document_version") is not None:
            allowed.add(Decimal(int(citation["document_version"])).normalize())
        if citation.get("page_start") is not None:
            allowed.add(Decimal(int(citation["page_start"])).normalize())
        if citation.get("page_end") is not None:
            allowed.add(Decimal(int(citation["page_end"])).normalize())
    answer_nums = _decimals_in_text(cleaned, include_embedded=False)
    ungrounded = [n for n in answer_nums if n not in allowed]
    if ungrounded:
        return False, f"UNGROUNDED_RAG_NUMBER:{ungrounded[0]}"
    return True, None


def verify_abstain_synthesis(text: str, question: str, retrieval: dict) -> tuple[bool, str | None]:
    """Verify an abstention message honestly states missing evidence and invents no numbers."""
    body = (text or "").strip()
    if not body:
        return False, "ABSTAIN_CHECK_FALLBACK"
    if not any(word in body for word in _ABSTAIN_MARKERS):
        return False, "ABSTAIN_CHECK_FALLBACK"
    allowed = _decimals_in_text(question, include_embedded=True) | {
        Decimal(0).normalize(), Decimal(1).normalize(), Decimal(2).normalize(),
    }
    for item in (retrieval.get("selected_documents") or []):
        if isinstance(item, dict):
            allowed |= _decimals_in_text(str(item.get("title") or ""), include_embedded=True)
    nums = _decimals_in_text(_strip_markdown_list_ordinals(body, 5), include_embedded=False)
    if not all(n in allowed for n in nums):
        return False, "ABSTAIN_CHECK_FALLBACK"
    return True, None
