"""Offline evaluation, mechanism ablation, and document-complexity harnesses.

These modules are **not** imported by the production API or workers; they live
here (outside ``datamind/``) so runtime code and offline evaluation harnesses
have an explicit boundary.
"""
from __future__ import annotations
