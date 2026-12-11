"""Change-aware Blast-Radius Radar & Counterfactual Replay routes (/v1/impact/*).

All routes in this router are strictly read-only (zero writes to business,
authority, or Wiki tables) and require an authenticated identity. Wiki impact
projections are scoped strictly to the caller's authorized space via
``datamind.wiki_query.authorized_scope``.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from ..common.db import meta_read_dsn as _read_dsn, meta_write_dsn as _write_dsn

router = APIRouter()


class SpecRevisionImpactRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['spec_revision']
    revision_id: str = Field(min_length=1, max_length=64)
    lower: str | float | int | None = None
    upper: str | float | int | None = None
    unit: Literal['degC', 'K'] | None = None
    valid_from: str | None = Field(default=None, max_length=64)
    valid_to: str | None = Field(default=None, max_length=64)
    approval_status: Literal['approved', 'unapproved'] | None = None
    revision_label: str | None = Field(default=None, max_length=64)
    authority_overrides: dict[str, Literal['production', 'report']] | None = None
    summarize_with_llm: bool = False


class DocumentVersionImpactRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['document_version']
    document_id: str = Field(min_length=1, max_length=64)
    target_version: int | None = Field(default=None, ge=2, le=10000)
    scan_current_drift: bool = False
    summarize_with_llm: bool = False


class SchemaColumnImpactRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['schema_column']
    source_id: str = Field(min_length=1, max_length=64)
    table_name: str = Field(min_length=1, max_length=128)
    column_name: str = Field(min_length=1, max_length=128)
    change_kind: Literal['definition_change', 'type_change', 'unit_change', 'rename_or_drop'] = (
        'definition_change'
    )
    summarize_with_llm: bool = False


ImpactAnalyzeRequest = Annotated[
    Union[SpecRevisionImpactRequest, DocumentVersionImpactRequest, SchemaColumnImpactRequest],
    Field(discriminator='kind'),
]


@router.get('/v1/impact/targets')
def impact_targets(request: Request):
    """Return real selectable specs, documents, schema columns, and demo presets."""
    from ..impact import list_targets

    return jsonable_encoder(
        list_targets(
            read_dsn=_read_dsn(),
            write_dsn=_write_dsn(),
            identity=request.state.identity,
        )
    )


@router.post('/v1/impact/analyze')
def impact_analyze(payload: ImpactAnalyzeRequest, request: Request):
    """Run read-only blast-radius propagation & counterfactual replay."""
    from ..impact import analyze

    return jsonable_encoder(
        analyze(
            payload.model_dump(exclude_unset=True),
            identity=request.state.identity,
            read_dsn=_read_dsn(),
            write_dsn=_write_dsn(),
        )
    )
