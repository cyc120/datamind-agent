"""Upload queues (/v1/files/* for CAD/measurement jobs, /v1/uploads/* for universal uploads) and /v1/parsers."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.encoders import jsonable_encoder

from ..common.db import meta_write_dsn as _write_dsn
from ..file_jobs import FileJobRequest

router = APIRouter()


# ---------- CAD / measurement registration jobs (/v1/files/*) ----------

@router.post('/v1/files/uploads')
async def file_upload(
    request: Request,
    filename: str = Query(min_length=1, max_length=200),
    provenance: Literal['synthetic_demo', 'authorized_external'] = Query(),
):
    from ..file_uploads import stage

    return {'source': await stage(request, filename, provenance, _write_dsn(), request.state.identity)}


@router.post('/v1/files/jobs')
def file_job_submit(payload: FileJobRequest, request: Request):
    from ..file_jobs import submit

    return submit(payload.model_dump(), _write_dsn(), request.state.identity)


@router.get('/v1/files/jobs')
def file_job_listing(request: Request):
    from ..file_jobs import listing

    return {'jobs': listing(_write_dsn(), request.state.identity)}


@router.get('/v1/files/jobs/{job_id}')
def file_job_detail(job_id: str, request: Request):
    from ..file_jobs import poll

    return poll(job_id, _write_dsn(), request.state.identity)


@router.post('/v1/files/jobs/{job_id}/cancel')
def file_job_cancel(job_id: str, request: Request):
    from ..file_jobs import cancel

    return cancel(job_id, _write_dsn(), request.state.identity)


@router.post('/v1/files/jobs/{job_id}/retry')
def file_job_retry(job_id: str, request: Request):
    from ..file_jobs import retry

    return retry(job_id, _write_dsn(), request.state.identity)


# ---------- universal upload pipeline (/v1/uploads/*) ----------
# Parsing is driven strictly by the standalone worker (`python -m ingestion.upload_worker`).
# GET endpoints are pure reads and report `worker.alive`/`worker.last_seen_at`.

@router.post('/v1/uploads', status_code=201)
async def upload_create(
    request: Request,
    filename: str = Query(min_length=1, max_length=200),
    provenance: Literal['synthetic_demo', 'authorized_external'] = Query(),
):
    from ingestion import upload_pipeline

    return await upload_pipeline.create(request, filename, provenance, _write_dsn(), request.state.identity)


@router.get('/v1/uploads')
def upload_list(
    status: str | None = Query(default=None, max_length=32),
    media_type: str | None = Query(default=None, max_length=120),
    since: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, ge=1, le=200),
):
    from ingestion import upload_pipeline

    return jsonable_encoder(
        upload_pipeline.listing(_write_dsn(), status=status, media_type=media_type, since=since, limit=limit)
    )


@router.get('/v1/uploads/{upload_id}')
def upload_detail(upload_id: str, request: Request):
    from ingestion import upload_pipeline

    return jsonable_encoder(upload_pipeline.detail(upload_id, _write_dsn(), with_worker=True))


@router.post('/v1/uploads/{upload_id}/approve')
def upload_approve(upload_id: str, request: Request):
    from ingestion import upload_pipeline

    return jsonable_encoder(upload_pipeline.approve(upload_id, _write_dsn(), request.state.identity))


# ---------- parser plugin inventory (/v1/parsers) ----------

@router.get('/v1/parsers')
def parsers_listing():
    """Process-local parser inventory; each process reports its own plugins."""
    from ingestion.plugins import parser_inventory

    return {'process_local': True, 'parsers': parser_inventory()}
