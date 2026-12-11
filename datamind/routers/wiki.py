"""Wiki knowledge graph routes (docs/WIKI_API.md, 14 routes).

All 14 handlers use the application role DSN (``_write_dsn()``) even for reads because
migration ``021_wiki_knowledge.sql`` revokes ``readonly_user`` from all eight ``wiki_*`` tables.
"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response
from fastapi.encoders import jsonable_encoder

from ..common.db import meta_write_dsn as _write_dsn

router = APIRouter()


@router.get('/v1/wiki/entries')
def wiki_entry_catalogue(
    request: Request,
    q: str | None = Query(default=None),
    type: list[str] | None = Query(default=None),
    status: list[str] | None = Query(default=None),
    category: str | None = Query(default=None),
    updated_since: str | None = Query(default=None),
    space_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    cursor: str | None = Query(default=None),
):
    """#1 授权词条目录与关键词搜索（契约 §5.1）。"""
    from ..wiki_query import entry_catalogue

    return jsonable_encoder(
        entry_catalogue(
            _write_dsn(),
            request.state.identity,
            q=q,
            entry_type=type,
            status=status,
            category=category,
            updated_since=updated_since,
            space_id=space_id,
            limit=limit,
            cursor=cursor,
        )
    )


@router.get('/v1/wiki/spaces/{space_id}/graph')
def wiki_space_graph(
    space_id: str,
    request: Request,
    layer: str | None = Query(default=None),
    q: str | None = Query(default=None),
    type: list[str] | None = Query(default=None),
    status: list[str] | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=50),
    cursor: str | None = Query(default=None),
    restore_pages: int | None = Query(default=None, ge=1),
):
    """#2 当前授权范围图（契约 §5.2）。"""
    from ..wiki_query import space_graph

    return jsonable_encoder(
        space_graph(
            space_id,
            _write_dsn(),
            request.state.identity,
            layer=layer,
            q=q,
            entry_type=type,
            status=status,
            category=category,
            limit=limit,
            cursor=cursor,
            restore_pages=restore_pages,
        )
    )


@router.get('/v1/wiki/entries/{entry_id}')
def wiki_entry_detail(entry_id: str, request: Request, revision_id: str | None = Query(default=None)):
    """#3 当前发布版本 / 指定版本（契约 §5.3）。"""
    from ..wiki import entry_detail

    return jsonable_encoder(
        entry_detail(entry_id, _write_dsn(), request.state.identity, revision_id_value=revision_id)
    )


@router.get('/v1/wiki/entries/{entry_id}/revisions')
def wiki_entry_revisions(
    entry_id: str,
    request: Request,
    limit: int = Query(default=20, ge=1, le=50),
    cursor: str | None = Query(default=None),
):
    """#4 可见版本历史（契约 §5.4）。"""
    from ..wiki import revision_history

    return jsonable_encoder(
        revision_history(entry_id, _write_dsn(), request.state.identity, limit=limit, cursor=cursor)
    )


@router.get('/v1/wiki/entries/{entry_id}/revisions/{revision_id}')
def wiki_revision_detail(
    entry_id: str,
    revision_id: str,
    request: Request,
    expected_body_sha256: str | None = Query(default=None),
    expected_base_revision_id: str | None = Query(default=None),
):
    """#5 固定版本详情（契约 §5.5）。"""
    from ..wiki import revision_detail

    return jsonable_encoder(
        revision_detail(
            entry_id,
            revision_id,
            _write_dsn(),
            request.state.identity,
            expected_body_sha256=expected_body_sha256,
            expected_base_revision_id=expected_base_revision_id,
        )
    )


@router.get('/v1/wiki/entries/{entry_id}/graph')
def wiki_entry_neighborhood(
    entry_id: str,
    request: Request,
    depth: int = Query(default=1, ge=1, le=2),
    limit: int = Query(default=50, ge=1, le=100),
    layer: str | None = Query(default=None),
    direction: str | None = Query(default=None),
):
    """#6 授权关系邻域（契约 §5.6）。"""
    from ..wiki_query import entry_neighborhood

    return jsonable_encoder(
        entry_neighborhood(
            entry_id,
            _write_dsn(),
            request.state.identity,
            depth=depth,
            limit=limit,
            layer=layer,
            direction=direction,
        )
    )


@router.get('/v1/wiki/entries/{entry_id}/provenance')
def wiki_entry_provenance(
    entry_id: str,
    request: Request,
    revision_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    layer: str | None = Query(default=None),
):
    """#7 固定版本的证据与执行事件摘要（契约 §5.7）。"""
    from ..wiki_query import entry_provenance

    return jsonable_encoder(
        entry_provenance(
            entry_id,
            _write_dsn(),
            request.state.identity,
            revision_id=revision_id,
            limit=limit,
            cursor=cursor,
            layer=layer,
        )
    )


@router.get('/v1/wiki/entries/{entry_id}/export')
def wiki_entry_export(
    entry_id: str,
    request: Request,
    revision_id: str | None = Query(default=None),
    expected_body_sha256: str | None = Query(default=None),
):
    """#8 带状态与引用的 Markdown（契约 §5.8）。"""
    from ..wiki_query import entry_export

    export = entry_export(
        entry_id,
        _write_dsn(),
        request.state.identity,
        revision_id=revision_id,
        expected_body_sha256=expected_body_sha256,
    )
    return Response(export['markdown'], media_type=export['media_type'], headers=export['headers'])


@router.post('/v1/wiki/builds', status_code=202)
def wiki_build_submit(payload: dict, request: Request):
    """#9 从指定运行创建候选草稿（契约 §5.9；权限 `reviewer`）。"""
    from ..wiki_jobs import submit_build

    return jsonable_encoder(submit_build(payload, _write_dsn(), request.state.identity))


@router.get('/v1/wiki/builds/{build_id}')
def wiki_build_read(build_id: str, request: Request):
    """#10 查看自己的整理任务（契约 §5.10）。"""
    from ..wiki_jobs import read_build

    return jsonable_encoder(read_build(build_id, _write_dsn(), request.state.identity))


@router.post('/v1/wiki/builds/{build_id}/retry')
def wiki_build_retry(build_id: str, request: Request, payload: dict | None = None):
    """#11 原请求失败重试（契约 §5.11；权限 `reviewer`）。"""
    from ..wiki_jobs import retry_build

    return jsonable_encoder(retry_build(build_id, payload, _write_dsn(), request.state.identity))


@router.post('/v1/wiki/entries/{entry_id}/revisions', status_code=201)
def wiki_revision_create(entry_id: str, payload: dict, request: Request):
    """#12 以基线创建新版本（契约 §5.12；权限 `reviewer`）。"""
    from ..wiki import create_revision

    return jsonable_encoder(create_revision(entry_id, payload, _write_dsn(), request.state.identity))


@router.post('/v1/wiki/entries/{entry_id}/reviews', status_code=201)
def wiki_review_submit(entry_id: str, payload: dict, request: Request):
    """#13 对指定版本追加复核结果（契约 §5.13；权限 `reviewer`）。"""
    from ..wiki import submit_review

    return jsonable_encoder(submit_review(entry_id, payload, _write_dsn(), request.state.identity))


@router.post('/v1/wiki/entries/{entry_id}/publications', status_code=201)
def wiki_publication_create(entry_id: str, payload: dict, request: Request):
    """#14 发布指定版本并检查旧发布头（契约 §5.14；权限 `approver`）。"""
    from ..wiki import publish

    return jsonable_encoder(publish(entry_id, payload, _write_dsn(), request.state.identity))


@router.post('/v1/wiki/entries/{entry_id}/identity/confirm', status_code=200)
def wiki_entry_identity_confirm(entry_id: str, payload: dict, request: Request):
    """#15 人工确认或通过已批准别名升级 `pending` 词条业务键（契约 §5.15；权限 `reviewer`）。"""
    from ..wiki import promote_entity_identity

    return jsonable_encoder(
        promote_entity_identity(entry_id, payload, _write_dsn(), request.state.identity)
    )
