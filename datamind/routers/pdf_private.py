"""API-only private PDF pipeline (/v1/pdf-snapshots, /v1/pdf-knowledge) and V-CAR (/v1/plans).

Note: None of these routes are currently consumed by the Vue frontend (Zone B in ARCHITECTURE.md).
"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder

from ..common.db import meta_write_dsn as _write_dsn
from ..pdf_index import PublicationRequest as PdfKnowledgePublicationRequest
from ..pdf_publications import RegistrationRequest as PdfSnapshotRegistrationRequest
from ..pdf_search import SearchRequest as PdfKnowledgeSearchRequest
from .auth_surface import _admin_recheck

router = APIRouter()


@router.post('/v1/pdf-snapshots')
def pdf_snapshot_register(payload: PdfSnapshotRegistrationRequest, request: Request):
    from ..pdf_publications import register

    version = jsonable_encoder(register(payload.model_dump(), _write_dsn(), request.state.identity))
    _admin_recheck(request)
    return {
        'version': version,
        'semantics': 'Registered parsing snapshot; not indexed, knowledge-visible, or source-authority approval',
    }


@router.get('/v1/pdf-snapshots')
def pdf_snapshots(
    request: Request,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
):
    from ..pdf_publications import list_assets

    result = jsonable_encoder(list_assets(_write_dsn(), limit=limit, offset=offset))
    _admin_recheck(request)
    return result


@router.get('/v1/pdf-snapshots/{document_id}/versions')
def pdf_snapshot_versions(
    document_id: str,
    request: Request,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
):
    from ..pdf_publications import history

    result = jsonable_encoder(history(document_id, _write_dsn(), limit=limit, offset=offset))
    _admin_recheck(request)
    return result


@router.get('/v1/pdf-snapshots/{document_id}')
def pdf_snapshot_detail(document_id: str, request: Request, version: int | None = Query(default=None, ge=1)):
    from ..pdf_publications import public_version, read_version

    version_record = jsonable_encoder(public_version(read_version(document_id, _write_dsn(), version)))
    _admin_recheck(request)
    return {'version': version_record}


def _pdf_snapshot_selected(document_id, version, expected_manifest_sha256):
    from ..pdf_publications import read_version

    row = read_version(document_id, _write_dsn(), version)
    if row['manifest_sha256'] != expected_manifest_sha256:
        raise HTTPException(409, detail={'error_code': 'PDF_SNAPSHOT_SELECTION_CHANGED'})
    return row


@router.get('/v1/pdf-snapshots/{document_id}/file')
def pdf_snapshot_file(
    document_id: str,
    request: Request,
    version: int = Query(ge=1),
    expected_manifest_sha256: str = Query(pattern=r'^[a-f0-9]{64}$'),
):
    from ..pdf_publications import read_artifact

    row = _pdf_snapshot_selected(document_id, version, expected_manifest_sha256)
    data = read_artifact(row, 'source')
    _admin_recheck(request)
    return Response(
        data,
        media_type='application/pdf',
        headers={
            'Content-Disposition': f'attachment; filename="document-v{row["document_version"]}.pdf"',
            'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "sandbox; default-src 'none'",
        },
    )


@router.get('/v1/pdf-snapshots/{document_id}/pages/{page_no}')
def pdf_snapshot_page(
    document_id: str,
    page_no: int,
    request: Request,
    version: int = Query(ge=1),
    expected_manifest_sha256: str = Query(pattern=r'^[a-f0-9]{64}$'),
):
    from ..pdf_publications import read_artifact

    row = _pdf_snapshot_selected(document_id, version, expected_manifest_sha256)
    data = read_artifact(row, 'page_image', page_no)
    _admin_recheck(request)
    return Response(data, media_type='image/png', headers={'X-Content-Type-Options': 'nosniff'})


@router.get('/v1/pdf-snapshots/{document_id}/bundle')
def pdf_snapshot_bundle(
    document_id: str,
    request: Request,
    version: int = Query(ge=1),
    expected_manifest_sha256: str = Query(pattern=r'^[a-f0-9]{64}$'),
):
    from ..pdf_publications import public_version, read_artifact

    row = _pdf_snapshot_selected(document_id, version, expected_manifest_sha256)
    result = {
        'version': jsonable_encoder(public_version(row)),
        'bundle': json.loads(read_artifact(row, 'bundle')),
    }
    _admin_recheck(request)
    return result


@router.post('/v1/pdf-knowledge/publications')
def pdf_knowledge_publish(payload: PdfKnowledgePublicationRequest, request: Request):
    from ..pdf_index import submit

    result = jsonable_encoder(submit(payload.model_dump(), _write_dsn(), request.state.identity))
    _admin_recheck(request)
    return {'publication': result}


@router.get('/v1/pdf-knowledge/publications')
def pdf_knowledge_publications(
    request: Request,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
):
    from ..pdf_index import listing

    result = jsonable_encoder(listing(_write_dsn(), limit=limit, offset=offset))
    _admin_recheck(request)
    return result


@router.get('/v1/pdf-knowledge/publications/{publication_id}')
def pdf_knowledge_publication(publication_id: str, request: Request):
    from ..pdf_index import poll

    result = jsonable_encoder(poll(publication_id, _write_dsn()))
    _admin_recheck(request)
    return {'publication': result}


@router.post('/v1/pdf-knowledge/publications/{publication_id}/retry')
def pdf_knowledge_retry(publication_id: str, request: Request):
    from ..pdf_index import retry

    result = jsonable_encoder(retry(publication_id, _write_dsn(), request.state.identity))
    _admin_recheck(request)
    return {'publication': result}


@router.get('/v1/pdf-knowledge/publications/{publication_id}/chunks')
def pdf_knowledge_chunks(
    publication_id: str,
    request: Request,
    expected_plan_sha256: str = Query(pattern=r'^[a-f0-9]{64}$'),
):
    from ..pdf_index import read_chunks

    result = jsonable_encoder(read_chunks(publication_id, _write_dsn()))
    if result['publication']['plan_sha256'] != expected_plan_sha256:
        raise HTTPException(409, detail={'error_code': 'PDF_INDEX_SELECTION_CHANGED'})
    _admin_recheck(request)
    return result


@router.get('/v1/pdf-knowledge/documents/{document_id}')
def pdf_knowledge_current(document_id: str, request: Request):
    from ..pdf_index import current

    result = jsonable_encoder(current(document_id, _write_dsn()))
    _admin_recheck(request)
    return {'publication': result}


@router.post('/v1/pdf-knowledge/search')
def pdf_knowledge_search(payload: PdfKnowledgeSearchRequest, request: Request):
    from ..pdf_search import search

    result = jsonable_encoder(search(payload.model_dump(), _write_dsn()))
    _admin_recheck(request)
    return result


@router.post('/v1/pdf-knowledge/answer')
def pdf_knowledge_answer(payload: PdfKnowledgeSearchRequest, request: Request):
    from ..pdf_answer import answer

    result = jsonable_encoder(answer(payload.model_dump(), _write_dsn()))
    _admin_recheck(request)
    return result


@router.post('/v1/plans/execute')
def vcar_plan_execute(payload: dict, request: Request):
    from ..vcar import run_request

    result = jsonable_encoder(run_request(payload, _write_dsn()))
    _admin_recheck(request)
    return result


@router.post('/v1/pdf-knowledge/publications/{publication_id}/repair')
def pdf_knowledge_repair(publication_id: str, request: Request):
    from ..pdf_maintenance import repair_publication

    result = jsonable_encoder(repair_publication(publication_id, _write_dsn()))
    _admin_recheck(request)
    return result


@router.get('/v1/pdf-knowledge/orphans')
def pdf_knowledge_orphans(request: Request):
    from ..pdf_maintenance import orphan_scan

    result = jsonable_encoder(orphan_scan(_write_dsn()))
    _admin_recheck(request)
    return result


@router.post('/v1/pdf-knowledge/orphans/reclaim')
def pdf_knowledge_reclaim(payload: dict, request: Request):
    from ..pdf_maintenance import reclaim_orphans, reclaim_payload

    body = reclaim_payload(payload)
    result = jsonable_encoder(reclaim_orphans(body['collection'], _write_dsn(), confirm=body['confirm']))
    _admin_recheck(request)
    return result
