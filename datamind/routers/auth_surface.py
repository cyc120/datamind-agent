"""Default-deny request authorisation surface, cache policy, and role rules.

Only routes explicitly listed in ``PUBLIC_PATHS``, ``PUBLIC_READ_PREFIXES`` (read-only),
or opt-in ``PUBLIC_WRITE_PATHS`` are reachable anonymously; every other route requires an
identity, and every mutation additionally requires CSRF + same-origin validation.
"""
from __future__ import annotations

import os

from ..common.db import meta_write_dsn

PUBLIC_PATHS = frozenset({'/', '/health', '/v1/auth/login', '/v1/auth/me'})
#: Public reads: document/run viewers stay usable without a session (ACL-filtered); static assets.
PUBLIC_READ_PREFIXES = ('/v1/documents', '/v1/runs', '/assets/')
#: Reads exposing credentials or connection targets: carry the same origin check as mutations.
SENSITIVE_READ_PREFIXES = ('/v1/model/profiles', '/v1/model/config')
#: Anonymous writes, opt-in via DATAMIND_PUBLIC_CHAT=1, for sharing a read-only demo.
PUBLIC_WRITE_PATHS = frozenset({'/v1/chat', '/v1/chat/stream'})

_NO_STORE_PREFIXES = (
    '/v1/pdf-snapshots',
    '/v1/pdf-knowledge',
    '/v1/drawings',
    '/v1/dimensions',
    '/v1/files',
    '/v1/uploads',
    '/v1/plans',
    '/v1/model/profiles',
    '/v1/model/config',
    '/v1/parsers',
    '/v1/sessions',
    '/v1/wiki',
    '/v1/impact',
    '/',
)

#: Explicit role requirements for the five ``/v1/wiki/*`` write routes (docs/WIKI_API.md §3.1).
#: Each pattern is matched segment-by-segment (``'*'`` matches one non-empty path segment).
#: Any unlisted ``POST /v1/wiki/*`` falls back to ``'admin'`` (default-strict).
WIKI_WRITE_PERMISSIONS = (
    (('v1', 'wiki', 'builds'), 'reviewer'),                       # #9  POST /v1/wiki/builds
    (('v1', 'wiki', 'builds', '*', 'retry'), 'reviewer'),         # #11 POST /v1/wiki/builds/{id}/retry
    (('v1', 'wiki', 'entries', '*', 'revisions'), 'reviewer'),    # #12 POST /v1/wiki/entries/{id}/revisions
    (('v1', 'wiki', 'entries', '*', 'reviews'), 'reviewer'),      # #13 POST /v1/wiki/entries/{id}/reviews
    (('v1', 'wiki', 'entries', '*', 'publications'), 'approver'),  # #14 POST /v1/wiki/entries/{id}/publications
    (('v1', 'wiki', 'entries', '*', 'identity', 'confirm'), 'reviewer'),  # #15 POST /v1/wiki/entries/{id}/identity/confirm
)

#: Prefixes restricted exclusively to ``admin`` for both reads and writes.
_ADMIN_ONLY_PREFIXES = (
    '/v1/plans',
    '/v1/files',
    '/v1/uploads',
    '/v1/pdf-snapshots',
    '/v1/pdf-knowledge',
    '/v1/parsers',
    '/v1/model',
)


def _matches_prefix(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + '/')


def _public_chat_enabled() -> bool:
    value = (os.environ.get('DATAMIND_PUBLIC_CHAT') or '').strip().lower()
    return value not in {'', '0', 'false', 'no', 'off'}


def _is_public_write(path: str) -> bool:
    return _public_chat_enabled() and path in PUBLIC_WRITE_PATHS


def _is_public_request(request) -> bool:
    path = request.url.path
    if path in PUBLIC_PATHS:
        return True
    if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
        return _is_public_write(path)
    return path.startswith(PUBLIC_READ_PREFIXES)


def _no_store_path(path: str) -> bool:
    return any(_matches_prefix(path, prefix) for prefix in _NO_STORE_PREFIXES)


def _wiki_write_permission(path: str) -> str | None:
    """Return the declared role for a ``POST /v1/wiki/*`` route, or ``None`` if unlisted."""
    segments = path.strip('/').split('/')
    for route_segments, permission in WIKI_WRITE_PERMISSIONS:
        if len(segments) == len(route_segments) and all(
            actual and (expected == '*' or expected == actual)
            for expected, actual in zip(route_segments, segments)
        ):
            return permission
    return None


def _required_permission(request) -> str | None:
    """Return the required role for ``request``, or ``None`` for any authenticated user.

    Evaluated in explicit, ordered domain sections so unlisted write paths fail closed
    rather than accidentally inheriting a looser fallback rule.
    """
    path = request.url.path
    method = request.method
    is_post = method == 'POST'

    # 1. Wiki: reads allow any authenticated user; writes use the explicit table (default admin).
    if _matches_prefix(path, '/v1/wiki'):
        if not is_post:
            return None
        return _wiki_write_permission(path) or 'admin'

    # 2. Admin-only operational / private / model surfaces.
    if any(_matches_prefix(path, prefix) for prefix in _ADMIN_ONLY_PREFIXES):
        return 'admin'

    # 3. Dimensions: approvals need approver; other POSTs and /sources need admin.
    if path.startswith('/v1/dimensions/'):
        if is_post and path.endswith('/approvals'):
            return 'approver'
        if is_post or path.endswith('/sources'):
            return 'admin'
        return None

    # 4. CAD drawings: association reviews need reviewer; /sources and other POSTs need admin.
    if _matches_prefix(path, '/v1/drawings'):
        if is_post and path.endswith('/reviews'):
            return 'reviewer'
        if path == '/v1/drawings/sources' or is_post:
            return 'admin'
        return None

    # 5. Source authority: candidates and rule creation need admin; activation events need approver.
    if path.startswith('/v1/authority/'):
        if path == '/v1/authority/candidates' or (is_post and path.endswith('/rules')):
            return 'admin'
        if is_post and path.endswith('/events'):
            return 'approver'
        return None

    # 6. Generic review/approval suffixes (e.g. /v1/documents/{id}/facts/{fact_id}/reviews|approvals).
    if is_post and path.endswith('/reviews'):
        return 'reviewer'
    if is_post and path.endswith('/approvals'):
        return 'approver'
    return None


def _admin_recheck(request) -> None:
    """Re-verify admin identity after long-running or file-verification work."""
    from ..auth import current

    current(request, meta_write_dsn(), required=True, permission='admin', provision_demo=False)
