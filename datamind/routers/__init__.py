"""Domain-partitioned FastAPI routers for DataMind Agent.

Routers are grouped by product zone (see ``ARCHITECTURE.md``):
- ``auth_surface``: default-deny authentication, cache-control, and role-permission rules
- ``documents_runs``: public documents/facts/reviews/approvals, runs/traces, and chat sessions
- ``uploads``: universal upload pipeline (``/v1/uploads``), CAD/measurement jobs (``/v1/files``), and parser inventory
- ``cad``: versioned CAD drawings (``/v1/drawings``) and dimensions (``/v1/dimensions``)
- ``governance``: local auth (``/v1/auth``) and source authority rules (``/v1/authority``)
- ``impact``: change-aware blast-radius radar and counterfactual replay (``/v1/impact``)
- ``wiki``: Wiki knowledge graph (``/v1/wiki``)
- ``pdf_private``: API-only private PDF pipeline (``/v1/pdf-snapshots``, ``/v1/pdf-knowledge``) and V-CAR (``/v1/plans``)
"""
from __future__ import annotations
