"""Shared cross-cutting runtime primitives for DataMind.

This package holds low-level helpers shared across domains (database DSNs,
stable HTTP error envelopes, canonical JSON digests, multi-turn history
validation, and active model configuration resolution) so domain modules do
not depend on ``datamind.sql_engine`` or duplicate boilerplate.

Dependency discipline:
- ``db`` and ``history`` use the Python standard library only (no ``psycopg2``
  or ``fastapi`` at import time), so pure-logic modules and tests remain
  importable in minimal environments.
- ``errors`` imports ``fastapi.HTTPException`` lazily on raise.
"""
from __future__ import annotations
