"""CAD drawings (/v1/drawings/*) and dimension verification (/v1/dimensions/*) routes."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from ..cad_dimensions import (
    ApprovalRequest,
    BindingRegistration,
    ComparisonRequest,
    MeasurementRegistration,
)
from ..common.db import meta_read_dsn as _read_dsn, meta_write_dsn as _write_dsn

router = APIRouter()


class DrawingRegistrationRequest(BaseModel):
    model_config = {'extra': 'forbid', 'strict': True}
    request_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    document_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
    title: str = Field(min_length=1, max_length=200)
    source_path: str = Field(min_length=1, max_length=500)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    provenance: Literal['synthetic_demo', 'authorized_external']
    previous_version: int = Field(ge=0)
    previous_source_sha256: str | None = Field(pattern=r'^[a-f0-9]{64}$')


class DrawingAssociationReviewRequest(BaseModel):
    model_config = {'extra': 'forbid', 'strict': True}
    request_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    document_version: int = Field(ge=1)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    parser_version: str = Field(min_length=1, max_length=64)
    bundle_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    feature_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    previous_review_id: str | None = Field(default=None, max_length=64)
    decision: Literal['confirmed', 'rejected', 'needs_review']
    selected_target: str | None = Field(default=None, pattern=r'^[1-9A-F][0-9A-F]*$', max_length=32)
    reason: str = Field(min_length=1, max_length=1000)


# ---------- drawings (/v1/drawings/*) ----------

@router.get('/v1/drawings/sources')
def drawing_sources():
    from ..cad_store import sources

    return {'sources': sources()}


@router.post('/v1/drawings')
def register_drawing(payload: DrawingRegistrationRequest, request: Request):
    from ..cad_store import register

    return {
        'version': jsonable_encoder(register(payload.model_dump(), _write_dsn(), request.state.identity)),
        'semantics': 'Versioned CAD inspection registration; not formal approval or production binding',
    }


@router.get('/v1/drawings')
def drawings():
    from ..cad_store import list_assets

    return {'drawings': jsonable_encoder(list_assets(_read_dsn()))}


@router.get('/v1/drawings/{document_id}/versions')
def drawing_versions(document_id: str):
    from ..cad_store import history

    return jsonable_encoder(history(document_id, _read_dsn()))


@router.get('/v1/drawings/{document_id}')
def drawing_detail(document_id: str, version: int | None = Query(default=None, ge=1)):
    from ..cad_store import public_version, read_version

    row = read_version(document_id, _read_dsn(), version)
    return {
        'version': jsonable_encoder(public_version(row)),
        'source': row['bundle']['snapshot']['source'],
        'identity': row['bundle']['snapshot']['identity'],
        'metadata': {k: v for k, v in row['bundle']['metadata'].items() if k != 'render_entities'},
    }


@router.get('/v1/drawings/{document_id}/entities')
def drawing_entities(document_id: str, version: int | None = Query(default=None, ge=1)):
    from ..cad_store import public_version, read_version

    row = read_version(document_id, _read_dsn(), version)
    snapshot = row['bundle']['snapshot']
    return {
        'version': jsonable_encoder(public_version(row)),
        'entities': snapshot['entities'],
        'views': snapshot['views'],
    }


@router.get('/v1/drawings/{document_id}/features')
def drawing_features(document_id: str, version: int | None = Query(default=None, ge=1)):
    from ingestion.cad_contract import eligible_features

    from ..cad_reviews import inspect
    from ..cad_store import public_version, read_version

    row = read_version(document_id, _read_dsn(), version)
    snapshot = row['bundle']['snapshot']
    context = {k: f['value'] for k, f in snapshot['identity'].items()}
    context['source_sha256'] = row['source_sha256']
    return {
        'version': jsonable_encoder(public_version(row)),
        'features': snapshot['features'],
        'inspection_gate': eligible_features(snapshot, context),
        **jsonable_encoder(inspect(row, _read_dsn())),
        'semantics': 'Original extraction/object consistency; association reviews are separate, without formal approval or production binding',
    }


@router.get('/v1/drawings/{document_id}/features/{feature_id}/reviews')
def drawing_review_history(document_id: str, feature_id: str, version: int | None = Query(default=None, ge=1)):
    from ..cad_reviews import history
    from ..cad_store import read_version

    return jsonable_encoder(history(read_version(document_id, _read_dsn(), version), feature_id, _read_dsn()))


@router.post('/v1/drawings/{document_id}/features/{feature_id}/reviews')
def drawing_review_record(
    document_id: str,
    feature_id: str,
    payload: DrawingAssociationReviewRequest,
    request: Request,
):
    from ..cad_reviews import record

    return {
        'review': jsonable_encoder(
            record(document_id, feature_id, payload.model_dump(), _write_dsn(), request.state.identity)
        )
    }


@router.get('/v1/drawings/{document_id}/file')
def drawing_file(document_id: str, version: int | None = Query(default=None, ge=1)):
    from ..cad_store import read_version

    row = read_version(document_id, _read_dsn(), version)
    return Response(
        row['_source_bytes'],
        media_type='application/dxf',
        headers={
            'Content-Disposition': f'attachment; filename="drawing-v{row["document_version"]}.dxf"',
            'X-Content-Type-Options': 'nosniff',
        },
    )


@router.get('/v1/drawings/{document_id}/preview')
def drawing_preview(document_id: str, version: int | None = Query(default=None, ge=1)):
    from ingestion.cad_render import render_svg

    from ..cad_store import read_version

    row = read_version(document_id, _read_dsn(), version)
    return Response(
        render_svg(row['bundle']),
        media_type='image/svg+xml',
        headers={
            'Content-Security-Policy': "sandbox; default-src 'none'; style-src 'unsafe-inline'",
            'X-Content-Type-Options': 'nosniff',
        },
    )


@router.get('/v1/drawings/{document_id}/viewer')
def drawing_viewer(document_id: str, version: int | None = Query(default=None, ge=1)):
    from ingestion.cad_render import render_html

    from ..cad_store import read_version

    row = read_version(document_id, _read_dsn(), version)
    return Response(
        render_html(row['bundle']),
        media_type='text/html',
        headers={
            'Content-Security-Policy': "sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'",
            'X-Content-Type-Options': 'nosniff',
        },
    )


# ---------- dimensions (/v1/dimensions/*) ----------

@router.get('/v1/dimensions/sources')
def dimension_sources():
    from ..cad_dimensions import sources

    return {'sources': sources()}


@router.get('/v1/dimensions/measurements')
def dimension_measurements():
    from ..cad_dimensions import listing

    return listing('measurements', _read_dsn())


@router.post('/v1/dimensions/measurements')
def dimension_measurement_register(payload: MeasurementRegistration, request: Request):
    from ..cad_dimensions import register_measurement

    return {'measurement': register_measurement(payload.model_dump(), _write_dsn(), request.state.identity)}


@router.get('/v1/dimensions/measurements/{measurement_id}')
def dimension_measurement_detail(measurement_id: str, version: int | None = Query(default=None, ge=1)):
    from ..cad_dimensions import read_measurement

    return {'measurement': read_measurement(measurement_id, _read_dsn(), version)}


@router.get('/v1/dimensions/bindings')
def dimension_bindings():
    from ..cad_dimensions import listing

    return listing('bindings', _read_dsn())


@router.post('/v1/dimensions/bindings')
def dimension_binding_register(payload: BindingRegistration, request: Request):
    from ..cad_dimensions import register_binding

    return {'binding': register_binding(payload.model_dump(), _write_dsn(), request.state.identity)}


@router.get('/v1/dimensions/bindings/{binding_id}')
def dimension_binding_detail(binding_id: str, version: int | None = Query(default=None, ge=1)):
    from ..cad_dimensions import read_binding

    return read_binding(binding_id, _read_dsn(), version)


@router.post('/v1/dimensions/bindings/{binding_id}/approvals')
def dimension_approval_register(binding_id: str, payload: ApprovalRequest, request: Request):
    from ..cad_dimensions import record_approval

    return {'approval': record_approval(binding_id, payload.model_dump(), _write_dsn(), request.state.identity)}


@router.post('/v1/dimensions/bindings/{binding_id}/comparisons')
def dimension_comparison_register(binding_id: str, payload: ComparisonRequest, request: Request):
    from ..cad_dimensions import comparison

    return comparison(binding_id, payload.model_dump(), _write_dsn(), request.state.identity)


@router.get('/v1/dimensions/bindings/{binding_id}/comparisons')
def dimension_comparison_history(
    binding_id: str,
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=20, ge=1, le=50),
):
    from ..cad_dimensions import comparison_history

    return comparison_history(binding_id, _read_dsn(), offset, limit)


@router.get('/v1/dimensions/comparisons/{comparison_id}')
def dimension_comparison_replay(comparison_id: str):
    from ..cad_dimensions import replay

    return replay(comparison_id, _read_dsn())
