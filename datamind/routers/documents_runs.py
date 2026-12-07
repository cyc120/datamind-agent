"""Chat sessions (/v1/sessions/*), public documents & facts (/v1/documents/*), and runs (/v1/runs/*)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..common.db import db_cursor, meta_read_dsn as _read_dsn, meta_write_dsn as _write_dsn
from ..knowledge import COLLECTIONS, ROOT
from ..page_images import page_image_root
from ..visibility import collection_is_publishable, has_public_acl, is_published, published_document_sql

router = APIRouter()

FILE_MEDIA_TYPES = {
    'pdf': 'application/pdf',
    'json': 'application/json',
    'dxf': 'application/dxf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
}


class FactReviewRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    request_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    document_version: int = Field(ge=1)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    parser_version: str = Field(min_length=1, max_length=64)
    payload_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    previous_review_id: str | None = Field(default=None, max_length=64)
    decision: Literal['confirmed', 'rejected', 'needs_review']
    reviewer_label: str | None = Field(default=None, min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=1000)


class FactApprovalRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    request_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    document_version: int = Field(ge=1)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    parser_version: str = Field(min_length=1, max_length=64)
    payload_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    review_id: str = Field(min_length=1, max_length=64)
    previous_approval_id: str | None = Field(default=None, max_length=64)
    decision: Literal['approved', 'rejected', 'revoked']
    reason: str = Field(min_length=1, max_length=1000)


class SessionCreateRequest(BaseModel):
    """新建会话：标题可省略，省略即用服务端默认标题（首轮提问会自动命名）。"""

    model_config = {'extra': 'forbid'}
    title: str | None = Field(default=None, max_length=200)


class SessionRenameRequest(BaseModel):
    """重命名会话：标题必填；全空白由 sessions.py 归一化后按 SESSION_TITLE_REQUIRED 拒绝。"""

    model_config = {'extra': 'forbid'}
    title: str = Field(min_length=1, max_length=200)


# ---------- chat sessions (/v1/sessions/*) ----------

@router.post('/v1/sessions')
def session_create(payload: SessionCreateRequest, request: Request):
    from ..sessions import create

    return jsonable_encoder({'session': create(payload.model_dump(), _write_dsn(), request.state.identity)})


@router.get('/v1/sessions')
def session_list(
    request: Request,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
    q: str | None = Query(default=None),
):
    from ..sessions import listing

    return jsonable_encoder(listing(_write_dsn(), request.state.identity, q=q, limit=limit, offset=offset))


@router.get('/v1/sessions/{session_id}')
def session_detail(session_id: str, request: Request):
    from ..sessions import detail

    return jsonable_encoder(detail(session_id, _write_dsn(), request.state.identity))


@router.get('/v1/sessions/{session_id}/results')
def session_results(
    session_id: str,
    request: Request,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
):
    from ..sessions import results

    return jsonable_encoder(results(session_id, _write_dsn(), request.state.identity, limit=limit, offset=offset))


@router.patch('/v1/sessions/{session_id}')
def session_rename(session_id: str, payload: SessionRenameRequest, request: Request):
    from ..sessions import rename

    return jsonable_encoder(rename(session_id, payload.model_dump(), _write_dsn(), request.state.identity))


@router.delete('/v1/sessions/{session_id}')
def session_remove(session_id: str, request: Request):
    from ..sessions import remove

    return jsonable_encoder(remove(session_id, _write_dsn(), request.state.identity))


# ---------- documents, contracts, facts, reviews & approvals (/v1/documents/*) ----------

def _document_asset(document_id: str) -> dict | None:
    with db_cursor(_read_dsn()) as cur:
        cur.execute('SELECT * FROM document_assets WHERE document_id=%s', (document_id,))
        row = cur.fetchone()
    return dict(row) if row else None


def _public_document(document_id: str) -> dict:
    document = _document_asset(document_id)
    if not is_published(document):
        raise HTTPException(404, detail={'error_code': 'DOCUMENT_NOT_FOUND'})
    return document


@router.get('/v1/documents')
def list_documents(collection: str | None = None):
    if collection and collection not in COLLECTIONS:
        raise HTTPException(400, detail={'error_code': 'COLLECTION_NOT_ALLOWED'})
    from ingestion import upload_pipeline

    with db_cursor(_read_dsn()) as cur:
        published = published_document_sql(
            'document_assets', [collection] if collection else sorted(COLLECTIONS)
        )
        cur.execute(
            f"""SELECT document_id,title,collection,file_type,origin,page_count,doc_version,sha256,
                      quality_score,quality_detail,parser_version,status,needs_review,
                      (SELECT count(*) FROM chunks c
                       WHERE c.document_id=document_assets.document_id) AS chunk_count,
                      (SELECT count(*) FROM document_contract_blocks b
                       WHERE b.document_id=document_assets.document_id) AS block_count
               FROM document_assets
               WHERE {published.text}
               ORDER BY title LIMIT 200""",
            published.params,
        )
        documents = []
        for row in cur.fetchall():
            item = dict(row)
            searchable, index_state, index_note = upload_pipeline.searchability(
                item.pop('status'),
                item.pop('needs_review'),
                item.pop('chunk_count'),
                block_count=item.pop('block_count'),
            )
            item.update(searchable=searchable, index_state=index_state, index_note=index_note)
            documents.append(item)
    return {'documents': jsonable_encoder(documents)}


@router.get('/v1/documents/{document_id}')
def get_document(document_id: str):
    document = _public_document(document_id)
    document.pop('object_uri', None)
    return jsonable_encoder(document)


def _source_path(document: dict) -> Path:
    path = Path(document.get('object_uri') or '').resolve()
    allowed_roots = (
        'data/knowledge_base',
        'data/ohr_bench_samples',
        'data/industrial_demo',
        'data/uploads',
        'data/cad_demo',
        'data/dimension_demo',
    )
    if not any(path.is_relative_to(ROOT / name) for name in allowed_roots) or not path.is_file():
        raise HTTPException(404, detail={'error_code': 'SOURCE_FILE_UNAVAILABLE'})
    if hashlib.sha256(path.read_bytes()).hexdigest() != document['sha256']:
        raise HTTPException(409, detail={'error_code': 'SOURCE_VERSION_MISMATCH'})
    return path


def _expected_document(document, version, sha):
    if version is not None or sha is not None:
        if version is None or sha is None:
            raise HTTPException(422, detail={'error_code': 'DOCUMENT_SELECTION_INVALID'})
        if document['doc_version'] != version or document['sha256'] != sha:
            raise HTTPException(409, detail={'error_code': 'DOCUMENT_SELECTION_CHANGED'})


@router.get('/v1/documents/{document_id}/file')
def document_file(
    document_id: str,
    expected_version: int | None = Query(default=None, ge=1),
    expected_sha256: str | None = Query(default=None, pattern=r'^[a-f0-9]{64}$'),
):
    document = _public_document(document_id)
    _expected_document(document, expected_version, expected_sha256)
    path = _source_path(document)
    return FileResponse(
        path,
        media_type=FILE_MEDIA_TYPES.get(document['file_type'], 'application/octet-stream'),
        filename=path.name,
        content_disposition_type='inline',
    )


def _pending_upload_evidence(document: dict | None) -> bool:
    return (
        bool(document)
        and document.get('origin') == 'upload'
        and has_public_acl(document)
        and collection_is_publishable(document.get('collection'))
        and not is_published(document)
    )


def _identity_is_admin(identity) -> bool:
    return bool(identity) and 'admin' in (identity.get('roles') or [])


def _contract_visible(document: dict | None, identity) -> bool:
    if is_published(document):
        return True
    return _pending_upload_evidence(document) and _identity_is_admin(identity)


def _contract_window(limit, offset):
    from ingestion.contract_store import DEFAULT_PAGE_LIMIT, page_window

    def number(raw, default, code):
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return default
        try:
            return int(str(raw).strip())
        except (TypeError, ValueError):
            raise HTTPException(400, detail={'error_code': code})

    parsed = (
        number(limit, DEFAULT_PAGE_LIMIT, 'CONTRACT_PAGE_LIMIT_INVALID'),
        number(offset, 0, 'CONTRACT_PAGE_OFFSET_INVALID'),
    )
    try:
        return page_window(*parsed)
    except ValueError as error:
        raise HTTPException(400, detail={'error_code': str(error)})


@router.get('/v1/documents/{document_id}/contract')
def document_contract(
    document_id: str,
    request: Request,
    response: Response,
    limit: str | None = Query(default=None),
    offset: str | None = Query(default=None),
):
    from ingestion.contract_store import read_result

    from ..auth import current

    limit, offset = _contract_window(limit, offset)
    identity = current(request, _write_dsn(), required=False, provision_demo=False)
    document = _document_asset(document_id)
    if not _contract_visible(document, identity):
        raise HTTPException(404, detail={'error_code': 'DOCUMENT_NOT_FOUND'})
    stored = read_result(document_id, _read_dsn(), limit=limit, offset=offset)
    summary = (document.get('quality_detail') or {}).get('parse_contract') or {}
    if not is_published(document):
        response.headers['Cache-Control'] = 'no-store'
    return {
        'document_id': document_id,
        'document_version': document['doc_version'],
        'source_sha256': document['sha256'],
        'parser_version': document['parser_version'],
        'contract_version': document.get('contract_version'),
        'block_count': stored['block_count'],
        'locator_count': stored['locator_count'],
        'block_locator_count': stored.get('block_locator_count'),
        'locator_total': stored.get('locator_total'),
        'relation_count': stored['relation_count'],
        'page': stored['page'],
        'store_pages': stored['store_pages'],
        'totals': stored['totals'],
        'counts': stored['counts'],
        'parse_contract': jsonable_encoder(summary),
        'unsupported_features': list(summary.get('unsupported_features') or []),
        'blocks': jsonable_encoder(stored['blocks']),
        'locators': jsonable_encoder(stored['locators']),
        'relations': jsonable_encoder(stored['relations']),
    }


@router.get('/v1/documents/{document_id}/facts')
def document_facts(document_id: str):
    from ..field_store import read_verified_facts

    document = _public_document(document_id)
    source = _source_path(document)
    facts = read_verified_facts(document, source, _read_dsn())
    return {
        'document_id': document_id,
        'document_version': document['doc_version'],
        'source_sha256': document['sha256'],
        'parser_version': document['parser_version'],
        'facts': jsonable_encoder(facts),
        'fact_count': len(facts),
        'quality': (document.get('quality_detail') or {}).get('fact_extraction'),
    }


@router.get('/v1/documents/{document_id}/facts/{fact_id}/reviews')
def get_fact_reviews(document_id: str, fact_id: str):
    document = _public_document(document_id)
    _source_path(document)
    from ..fact_reviews import history

    return {
        'reviews': jsonable_encoder(history(document_id, fact_id, _read_dsn())),
        'semantics': 'Authenticated local extraction review; legacy rows have no authenticated identity; separate from approval/authority',
    }


@router.post('/v1/documents/{document_id}/facts/{fact_id}/reviews')
def review_document_fact(document_id: str, fact_id: str, request: FactReviewRequest, http_request: Request):
    from ..fact_reviews import record
    from ..field_store import read_verified_facts

    document = _public_document(document_id)
    source = _source_path(document)
    facts = read_verified_facts(document, source, _read_dsn())
    fact = next((f for f in facts if f['fact_id'] == fact_id), None)
    if not fact:
        raise HTTPException(409, detail={'error_code': 'FACT_UNAVAILABLE_OR_STALE'})
    identity = http_request.state.identity
    if request.reviewer_label is not None and request.reviewer_label != identity['display_name']:
        raise HTTPException(422, detail={'error_code': 'REVIEWER_IDENTITY_SERVER_OWNED'})
    payload = request.model_dump()
    payload['reviewer_label'] = identity['display_name']
    payload['reason'] = payload['reason'].strip()
    if not payload['reason']:
        raise HTTPException(422, detail={'error_code': 'REVIEW_REASON_REQUIRED'})
    payload.update(reviewer_user_id=identity['user_id'], reviewer_roles=identity['roles'])
    result = record(document, fact, source, payload, _write_dsn(), identity=identity)
    current_fact = next((f for f in read_verified_facts(document, source, _read_dsn()) if f['fact_id'] == fact_id), None)
    return {
        'review': jsonable_encoder({k: v for k, v in result.items() if k not in ('fact_snapshot', 'request_payload')}),
        'field_state': jsonable_encoder(
            {k: current_fact[k] for k in ('latest_review', 'latest_approval', 'formal_approval_status')}
        ) if current_fact else None,
        'semantics': 'Only extraction fidelity is reviewed; source approval and unresolved conflicts remain unchanged',
    }


@router.get('/v1/documents/{document_id}/facts/{fact_id}/approvals')
def get_fact_approvals(document_id: str, fact_id: str):
    document = _public_document(document_id)
    _source_path(document)
    from ..approvals import history

    return {
        'approvals': jsonable_encoder(history(document_id, fact_id, _read_dsn())),
        'semantics': 'Separate version-bound local approval; does not overwrite source declarations or resolve conflicts',
    }


@router.post('/v1/documents/{document_id}/facts/{fact_id}/approvals')
def approve_document_fact(document_id: str, fact_id: str, request: FactApprovalRequest, http_request: Request):
    from ..approvals import record
    from ..field_store import read_verified_facts

    document = _public_document(document_id)
    source = _source_path(document)
    fact = next((f for f in read_verified_facts(document, source, _read_dsn()) if f['fact_id'] == fact_id), None)
    if not fact:
        raise HTTPException(409, detail={'error_code': 'FACT_UNAVAILABLE_OR_STALE'})
    payload = request.model_dump()
    payload['reason'] = payload['reason'].strip()
    if not payload['reason']:
        raise HTTPException(422, detail={'error_code': 'APPROVAL_REASON_REQUIRED'})
    identity = http_request.state.identity
    payload.update(
        approver_user_id=identity['user_id'],
        approver_label=identity['display_name'],
        approver_roles=identity['roles'],
    )
    result = record(document, fact, source, payload, _write_dsn(), identity=identity)
    current_fact = next((f for f in read_verified_facts(document, source, _read_dsn()) if f['fact_id'] == fact_id), None)
    return {
        'approval': jsonable_encoder({k: v for k, v in result.items() if k not in {'fact_snapshot', 'request_payload'}}),
        'field_state': jsonable_encoder(
            {k: current_fact[k] for k in ('latest_review', 'latest_approval', 'formal_approval_status')}
        ) if current_fact else None,
        'semantics': 'A separate local approval; original approval declaration and conflicting source values are preserved',
    }


@router.get('/v1/documents/{document_id}/pages/{page_no}')
def document_page(
    document_id: str,
    page_no: int,
    expected_version: int | None = Query(default=None, ge=1),
    expected_sha256: str | None = Query(default=None, pattern=r'^[a-f0-9]{64}$'),
):
    document = _public_document(document_id)
    _expected_document(document, expected_version, expected_sha256)
    if document['file_type'] != 'pdf' or not 1 <= page_no <= (document['page_count'] or 0):
        raise HTTPException(404, detail={'error_code': 'SOURCE_PAGE_UNAVAILABLE'})
    _source_path(document)
    image_root = page_image_root()
    path = (image_root / document_id / f'page_{page_no:03d}.png').resolve()
    if not path.is_relative_to(image_root) or not path.is_file():
        raise HTTPException(404, detail={'error_code': 'SOURCE_PAGE_UNAVAILABLE'})
    return FileResponse(path, media_type='image/png')


# ---------- runs, trace events, evidence & conflicts (/v1/runs/*) ----------

def _run_exists(cur, run_id: str):
    cur.execute('SELECT run_id FROM runs WHERE run_id=%s', (run_id,))
    if not cur.fetchone():
        raise HTTPException(404, detail={'error_code': 'RUN_NOT_FOUND'})


@router.get('/v1/runs')
def list_runs(limit: int = Query(default=20, ge=1, le=200), offset: int = Query(default=0, ge=0, le=100000)):
    with db_cursor(_read_dsn()) as cur:
        cur.execute(
            """SELECT run_id, conversation_id, question, status, confidence_level,
                      started_at, ended_at
               FROM runs ORDER BY started_at DESC, run_id DESC LIMIT %s OFFSET %s""",
            (limit + 1, offset),
        )
        rows = [dict(r) for r in cur.fetchall()]
    has_more = len(rows) > limit
    return {'runs': jsonable_encoder(rows[:limit]), 'limit': limit, 'offset': offset, 'has_more': has_more}


@router.get('/v1/runs/{run_id}')
def get_run(run_id: str):
    with db_cursor(_read_dsn()) as cur:
        cur.execute('SELECT * FROM runs WHERE run_id=%s', (run_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(404, detail={'error_code': 'RUN_NOT_FOUND'})
    return jsonable_encoder(dict(row))


@router.get('/v1/runs/{run_id}/events')
def get_events(run_id: str, after: str | None = Query(default=None)):
    if after and not after.startswith('evt-' + run_id[4:] + '-'):
        raise HTTPException(400, detail={'error_code': 'INVALID_CURSOR'})
    with db_cursor(_read_dsn()) as cur:
        _run_exists(cur, run_id)
        cur.execute(
            """SELECT * FROM trace_events WHERE run_id=%s AND event_id > %s
               ORDER BY event_id LIMIT 200""",
            (run_id, after or ''),
        )
        rows = [dict(r) for r in cur.fetchall()]
    return {'events': jsonable_encoder(rows), 'next_cursor': rows[-1]['event_id'] if rows else after}


@router.get('/v1/runs/{run_id}/evidence')
def get_evidence(run_id: str):
    with db_cursor(_read_dsn()) as cur:
        _run_exists(cur, run_id)
        cur.execute('SELECT * FROM evidence_nodes WHERE run_id=%s ORDER BY created_at, evidence_id', (run_id,))
        nodes = [dict(r) for r in cur.fetchall()]
        cur.execute('SELECT * FROM evidence_edges WHERE run_id=%s ORDER BY edge_id', (run_id,))
        edges = [dict(r) for r in cur.fetchall()]
        cur.execute('SELECT * FROM claims WHERE run_id=%s ORDER BY created_at', (run_id,))
        claims = [dict(r) for r in cur.fetchall()]
    return jsonable_encoder({'nodes': nodes, 'edges': edges, 'claims': claims})


@router.get('/v1/runs/{run_id}/conflicts')
def get_conflicts(run_id: str):
    with db_cursor(_read_dsn()) as cur:
        _run_exists(cur, run_id)
        cur.execute('SELECT payload FROM conflict_records WHERE run_id=%s ORDER BY conflict_id', (run_id,))
        return {'conflicts': [r['payload'] for r in cur.fetchall()]}
