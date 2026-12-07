"""Shared HTTP error envelopes and canonical SHA-256 digest helpers."""
from __future__ import annotations

import hashlib
import json
from typing import Any, NoReturn


def raise_api_error(
    code: str,
    status: int = 409,
    *,
    details: dict[str, Any] | None = None,
    **extra: Any,
) -> NoReturn:
    """Raise a FastAPI ``HTTPException`` with the repository's stable error envelope.

    Envelope shape: ``{"error_code": code}``, optionally carrying ``"details"``
    (when ``details`` is non-empty) and any non-``None`` keyword fields (such as
    ``message`` or ``hint``).
    """
    from fastapi import HTTPException

    detail: dict[str, Any] = {"error_code": code}
    if details:
        detail["details"] = details
    for key, value in extra.items():
        if value is not None:
            detail[key] = value
    raise HTTPException(status, detail=detail)


def canonical_json(payload: Any, *, allow_nan: bool = False, default=None) -> str:
    """Serialize ``payload`` into deterministic compact JSON (UTF-8, sorted keys)."""
    kwargs: dict[str, Any] = {
        "ensure_ascii": False,
        "sort_keys": True,
        "separators": (",", ":"),
        "allow_nan": allow_nan,
    }
    if default is not None:
        kwargs["default"] = default
    return json.dumps(payload, **kwargs)


def sha256_json(payload: Any, *, allow_nan: bool = False, default=None) -> str:
    """Return the lowercase hex SHA-256 digest of ``canonical_json(payload)``."""
    return hashlib.sha256(
        canonical_json(payload, allow_nan=allow_nan, default=default).encode("utf-8")
    ).hexdigest()


def sha256_text(text: str) -> str:
    """Return the lowercase hex SHA-256 digest of a UTF-8 string."""
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hex SHA-256 digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()
