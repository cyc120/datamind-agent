"""FastAPI application bootstrap, auth middleware, core chat/model routes, and domain router mounts.

Domain-specific route groups live in ``datamind/routers/``:
- ``auth_surface``: default-deny authorisation surface, cache policy, and role rules
- ``documents_runs``: ``/v1/sessions/*``, ``/v1/documents/*``, ``/v1/runs/*``
- ``uploads``: ``/v1/files/*``, ``/v1/uploads/*``, ``/v1/parsers``
- ``cad``: ``/v1/drawings/*``, ``/v1/dimensions/*``
- ``governance``: ``/v1/auth/*``, ``/v1/authority/*``
- ``wiki``: ``/v1/wiki/*``
- ``pdf_private``: ``/v1/pdf-snapshots/*``, ``/v1/pdf-knowledge/*``, ``/v1/plans/execute`` (API-only)
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import threading
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import psycopg2
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .agent import DATABASE_SOURCES, DataMindAgent, _read_dsn, _write_dsn
from .catalog import Catalog
from .clarification import clarification_contract_for_answer
from .common.history import normalize_history
from .lineage import LineageError, column_lineage
from .providers import (
    OPENAI,
    PROTOCOLS,
    list_models as provider_list_models,
    test_chat as provider_test_chat,
)
from .routers import cad as cad_router
from .routers import documents_runs as documents_runs_router
from .routers import governance as governance_router
from .routers import impact as impact_router
from .routers import pdf_private as pdf_private_router
from .routers import uploads as uploads_router
from .routers import wiki as wiki_router
from .routers.auth_surface import (
    PUBLIC_PATHS,
    PUBLIC_READ_PREFIXES,
    PUBLIC_WRITE_PATHS,
    SENSITIVE_READ_PREFIXES,
    WIKI_WRITE_PERMISSIONS,
    _NO_STORE_PREFIXES,
    _admin_recheck,
    _is_public_request,
    _is_public_write,
    _no_store_path,
    _public_chat_enabled,
    _required_permission,
    _wiki_write_permission,
)
from .routers.cad import DrawingAssociationReviewRequest, DrawingRegistrationRequest
from .routers.documents_runs import (
    FILE_MEDIA_TYPES,
    FactApprovalRequest,
    FactReviewRequest,
    SessionCreateRequest,
    SessionRenameRequest,
    _contract_visible,
    _contract_window,
    _document_asset,
    _public_document,
    _source_path,
)
from .routers.governance import (
    AuthorityBasis,
    AuthorityEventRequest,
    AuthorityRequest,
    LoginRequest,
)
from .settings_store import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    PROFILE_FIELDS,
    PROFILE_VALUE_FIELDS,
    activate_profile,
    active_profile,
    clear_model_config,
    delete_profile,
    list_profiles,
    load_model_config,
    normalize_base_url,
    public_model_config,
    public_profile,
    public_profiles,
    redact_profile,
    resolve_profile_values,
    save_model_config,
    save_profile,
)
from .sql_canonical import CanonicalizationError, canonicalize_sql, fingerprint
from .sql_guard import PolicyError, guard_sql
from .visibility import public_reviewed_sql


# ---------- core request schemas ----------

class DocumentReference(BaseModel):
    model_config = {'extra': 'forbid', 'strict': True}
    document_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9][A-Za-z0-9_.-]*$')
    document_version: int = Field(ge=1)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    parser_version: str = Field(min_length=1, max_length=64)


class Scope(BaseModel):
    model_config = {'extra': 'forbid'}
    database_sources: list[str] | None = None
    document_collections: list[str] | None = None
    document_refs: list[DocumentReference] | None = Field(default=None, min_length=1, max_length=8)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    scope: Scope | None = None
    mode: Literal['auto', 'sql', 'rag', 'industrial'] = 'auto'
    #: Optional client-supplied multi-turn history validated by ``normalize_history``.
    history: Any = None
    #: Optional session attribution (``sess-`` + 24 hex chars); omitted from kwargs when absent.
    conversation_id: str | None = Field(default=None, max_length=64, pattern=r'^sess-[0-9a-f]{24}$')


def _chat_kwargs(payload: ChatRequest) -> dict:
    """Build ``DataMindAgent.run`` keyword arguments with strict history validation."""
    try:
        history = normalize_history(payload.history)
    except ValueError as exc:
        raise HTTPException(422, detail={'error_code': str(exc)})
    kwargs = {
        'mode': payload.mode,
        'database_sources': payload.scope.database_sources if payload.scope else None,
        'document_collections': payload.scope.document_collections if payload.scope else None,
        'document_refs': (
            [r.model_dump() for r in payload.scope.document_refs]
            if payload.scope and payload.scope.document_refs is not None
            else None
        ),
    }
    if history:
        kwargs['history'] = history
    if payload.conversation_id is not None:
        kwargs['conversation_id'] = payload.conversation_id
    return kwargs


class ProfileRequest(BaseModel):
    """接入配置（provider profile）；protocol 决定走 OpenAI 兼容还是 Anthropic 协议。"""

    id: str | None = Field(default=None, max_length=64)
    profile_id: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    protocol: str | None = Field(default=None, max_length=24)
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=500)
    max_tokens: int | None = Field(default=None, ge=0, le=200000)
    timeout_s: float | None = Field(default=None, ge=0, le=600)
    auth_style: str | None = Field(default=None, max_length=24)
    headers: dict | None = None
    proxy: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=500)
    activate: bool | None = None


class ProfileImportRequest(BaseModel):
    profiles: list[dict]
    activate_first: bool = False


class SqlAnalyzeRequest(BaseModel):
    """只读 SQL 分析的入参。`sql` 上限与 Guard/规范化层一致（20,000 字符）。"""

    sql: str = Field(min_length=1, max_length=20_000)
    source_id: str | None = None


# ---------- application lifecycle & middleware ----------

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Validate plugin config and discover external plugins before serving requests."""
    from ingestion.plugins import ensure_loaded

    ensure_loaded()
    yield


app = FastAPI(title='DataMind Agent', version='0.39.0', lifespan=_lifespan)


@app.middleware('http')
async def identity_permissions(request: Request, call_next):
    from .auth import current, origin_check

    path = request.url.path
    read_only = request.method in {'GET', 'HEAD', 'OPTIONS'}
    no_store = _no_store_path(path)
    if not _is_public_request(request):
        try:
            if read_only and path.startswith(SENSITIVE_READ_PREFIXES):
                origin_check(request)
            request.state.identity = await run_in_threadpool(
                current,
                request,
                _write_dsn(),
                required=True,
                permission=_required_permission(request),
                mutation=not read_only,
                provision_demo=not read_only,
            )
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={'detail': exc.detail},
                headers={'Cache-Control': 'no-store'} if no_store else None,
            )
    elif not read_only and _is_public_write(path):
        try:
            origin_check(request)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={'detail': exc.detail})
    response = await call_next(request)
    if no_store:
        response.headers['Cache-Control'] = 'no-store'
    return response


# ---------- frontend SPA mount & health ----------

WEB_DIR = Path(__file__).resolve().parents[1] / 'web'
VUE_DIR = WEB_DIR / 'vue'
VUE_DIR.mkdir(parents=True, exist_ok=True)
VUE_INDEX = VUE_DIR / 'index.html'
app.mount('/assets/vue', StaticFiles(directory=VUE_DIR), name='vue')


@app.get('/')
def index():
    if not VUE_INDEX.is_file():
        return JSONResponse(
            {
                'error_code': 'FRONTEND_NOT_BUILT',
                'detail': '前端产物缺失：请在 frontend/ 执行 npm install && npm run deploy',
            },
            status_code=503,
        )
    return FileResponse(VUE_INDEX)


def _vector_store_status() -> str:
    """Probe Qdrant readiness; any failure degrades to 'unavailable', never raises."""
    import urllib.request

    base = (os.environ.get('DATAMIND_QDRANT_URL') or 'http://127.0.0.1:6333').strip().rstrip('/')
    if '://' not in base:
        base = 'http://' + base
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(base + '/readyz', timeout=1.0) as response:
            return 'ready' if 200 <= response.status < 300 else 'unavailable'
    except Exception:
        return 'unavailable'


@app.get('/health')
def health():
    try:
        with psycopg2.connect(_read_dsn()) as conn, conn.cursor() as cur:
            cur.execute('SELECT 1')
            cur.fetchone()
            readiness = public_reviewed_sql('document_assets')
            cur.execute(f'SELECT count(*) FROM document_assets WHERE {readiness.text}', readiness.params)
            document_count = cur.fetchone()[0]
        knowledge = 'ready' if document_count else 'empty'
        vector_store = _vector_store_status()
        if knowledge == 'ready' and vector_store != 'ready':
            knowledge = 'degraded'
        from ingestion import upload_pipeline

        upload_worker = upload_pipeline.worker_heartbeat(_write_dsn())
        return {
            'status': 'ok',
            'database': 'ready',
            'agent': 'sql+rag',
            'capabilities': [
                'sql', 'rag', 'multifile_rag', 'industrial_rules', 'industrial_nl2sql',
                'fact_reviews', 'local_identity', 'fact_approvals', 'source_authority',
                'cad_assets', 'cad_dimensions', 'file_jobs', 'private_pdf_answer', 'upload_worker',
            ],
            'knowledge': knowledge,
            'document_count': document_count,
            'vector_store': vector_store,
            'worker': upload_worker,
        }
    except psycopg2.Error:
        raise HTTPException(503, detail={'error_code': 'DATABASE_UNAVAILABLE'})


# ---------- model profiles & connectivity probes (/v1/model/*) ----------

def _stored_config() -> dict:
    try:
        return _select_stored_profile()
    except psycopg2.Error:
        raise HTTPException(503, detail={'error_code': 'DATABASE_UNAVAILABLE'})


def _config_source(stored: dict) -> str:
    return resolve_profile_values(stored=stored)['source']


def _profiles_safe() -> dict:
    try:
        data = public_profiles()
    except psycopg2.Error:
        raise HTTPException(503, detail={'error_code': 'DATABASE_UNAVAILABLE'})
    data['protocols'] = [{'id': key, 'label': label} for key, label in PROTOCOLS.items()]
    return jsonable_encoder(data)


def _select_stored_profile(profile_id: str | None = None) -> dict:
    """Select target stored profile by id, falling back to the active profile."""
    if profile_id:
        state = list_profiles()
        found = next((item for item in state['items'] if item.get('id') == profile_id), None)
        if found:
            return dict(found)
    return dict(load_model_config())


def resolve_profile(
    request: ProfileRequest | None = None,
    *,
    stored: dict | None = None,
    inherit_sensitive_headers: bool = True,
) -> dict:
    """api.py 内唯一的 profile 解析入口（探活、模型列表等共用）。"""
    if stored is None:
        try:
            stored = _select_stored_profile(getattr(request, 'profile_id', None))
        except psycopg2.Error:
            stored = {}
    resolved = resolve_profile_values(
        request, stored=stored, inherit_sensitive_headers=inherit_sensitive_headers
    )
    profile = dict(stored or {})
    for field in PROFILE_VALUE_FIELDS:
        profile[field] = resolved[field]
    profile['key_inheritance_blocked'] = bool(resolved.get('key_inheritance_blocked'))
    profile['stored_credentials_restricted'] = bool(resolved.get('stored_credentials_restricted'))
    return profile


def _reject_cross_origin_inheritance(profile: dict) -> dict:
    if profile.get('key_inheritance_blocked'):
        raise HTTPException(400, detail={'error_code': 'MODEL_KEY_NOT_INHERITED'})
    return profile


@app.get('/v1/model/profiles')
def get_profiles():
    return _profiles_safe()


@app.get('/v1/model/profiles/export')
def export_profiles(include_keys: bool = Query(default=False)):
    state = list_profiles()
    items = []
    for item in state['items']:
        payload = {field: item.get(field) for field in PROFILE_FIELDS}
        payload['id'] = item.get('id')
        if not include_keys:
            payload = redact_profile(payload)
        items.append(payload)
    return jsonable_encoder({
        'exported_at': datetime.now(timezone.utc).isoformat(),
        'include_keys': include_keys,
        'active': state.get('active'),
        'profiles': items,
    })


@app.post('/v1/model/profiles/import')
def import_profiles(request: ProfileImportRequest):
    imported = []
    for raw in request.profiles[:50]:
        if not isinstance(raw, dict):
            continue
        payload = {field: raw.get(field) for field in PROFILE_FIELDS if raw.get(field) is not None}
        payload['id'] = ''
        if not payload.get('name'):
            payload['name'] = '导入配置'
        imported.append(public_profile(save_profile(payload)))
    if request.activate_first and imported:
        activate_profile(imported[0]['id'])
    return jsonable_encoder({'imported': len(imported), **_profiles_safe()})


@app.post('/v1/model/profiles')
def create_profile(request: ProfileRequest):
    raw = request.model_dump(exclude_none=True)
    raw.pop('profile_id', None)
    raw['id'] = ''
    if not (raw.get('name') or '').strip():
        raise HTTPException(400, detail={'error_code': 'PROFILE_NAME_REQUIRED'})
    if not (raw.get('api_key') or '').strip():
        raw.pop('api_key', None)
    return jsonable_encoder(public_profile(save_profile(raw)))


@app.put('/v1/model/profiles/{profile_id}')
def update_profile(profile_id: str, request: ProfileRequest):
    state = list_profiles()
    if not any(item.get('id') == profile_id for item in state['items']):
        raise HTTPException(404, detail={'error_code': 'PROFILE_NOT_FOUND'})
    raw = request.model_dump(exclude_none=True)
    raw.pop('profile_id', None)
    raw['id'] = profile_id
    if not (raw.get('api_key') or '').strip():
        raw.pop('api_key', None)
    return jsonable_encoder(public_profile(save_profile(raw)))


@app.delete('/v1/model/profiles/{profile_id}')
def remove_profile(profile_id: str):
    if not delete_profile(profile_id):
        raise HTTPException(404, detail={'error_code': 'PROFILE_NOT_FOUND'})
    return _profiles_safe()


@app.post('/v1/model/profiles/{profile_id}/activate')
def activate(profile_id: str):
    try:
        activate_profile(profile_id)
    except KeyError:
        raise HTTPException(404, detail={'error_code': 'PROFILE_NOT_FOUND'})
    return _profiles_safe()


@app.get('/v1/model/config')
def get_model_config():
    stored = _stored_config()
    view = public_model_config(stored, source=_config_source(stored))
    view['environment_fallback'] = bool(os.environ.get('NEW_API_KEY'))
    return jsonable_encoder(view)


@app.put('/v1/model/config')
def put_model_config(request: ProfileRequest):
    stored = _stored_config()
    if request.api_key is None or not request.api_key.strip():
        api_key = stored.get('api_key', '')
    elif request.api_key.strip().lower() in {'clear', 'none', '-'}:
        api_key = ''
    else:
        api_key = request.api_key.strip()
    base_url = normalize_base_url(request.base_url) or stored.get('base_url') or DEFAULT_BASE_URL
    model = (request.model or stored.get('model') or DEFAULT_MODEL).strip()
    save_model_config(base_url, model, api_key, protocol=request.protocol or stored.get('protocol') or OPENAI)
    return jsonable_encoder(
        public_model_config(active_profile(), source='app_settings' if api_key else 'unset')
    )


@app.delete('/v1/model/config')
def delete_model_config():
    clear_model_config()
    return {'has_key': False, 'key_masked': '', 'source': 'unset'}


@app.post('/v1/model/config/models')
def probe_models(request: ProfileRequest):
    profile = _reject_cross_origin_inheritance(resolve_profile(request))
    result = provider_list_models(profile)
    result['base_url'] = profile.get('base_url')
    result['protocol'] = profile.get('protocol') or OPENAI
    return jsonable_encoder(result)


@app.post('/v1/model/config/test')
def probe_chat(request: ProfileRequest):
    profile = _reject_cross_origin_inheritance(resolve_profile(request))
    result = provider_test_chat(profile)
    result['base_url'] = profile.get('base_url')
    result['configured_model'] = profile.get('model')
    return jsonable_encoder(result)


# ---------- core Q&A, streaming & SQL static analysis ----------

def _with_clarification_contract(payload: dict, question: str) -> dict:
    """Attach structured clarification fields when not already populated by ``DataMindAgent._finish``."""
    if not isinstance(payload, dict) or payload.get('status') != 'NEEDS_CLARIFICATION':
        return payload
    if 'clarification_contract_version' in payload:
        return payload
    try:
        fields = clarification_contract_for_answer(question or '', payload.get('answer') or '')
    except Exception:
        return payload
    return {**payload, **fields}


@app.post('/v1/chat')
def chat(request: ChatRequest):
    kwargs = _chat_kwargs(request)
    agent = DataMindAgent()
    try:
        result = agent.run(request.question, **kwargs)
        return jsonable_encoder(_with_clarification_contract(result, request.question))
    finally:
        agent.close()


@app.post('/v1/diagnostics/sql')
def diagnostic_sql():
    """Fixed query proving browser -> Agent -> Guard -> readonly DB without a model call."""
    question = '2024年一共有多少笔订单？'
    sql = "SELECT count(*) FROM orders WHERE created_at >= '2024-01-01' AND created_at < '2025-01-01'"
    agent = DataMindAgent()
    try:
        return jsonable_encoder(
            agent.run(
                question,
                database_sources=['demo_retail'],
                generator=lambda *_: {'sql': sql, 'interpretation': '固定链路自检'},
            )
        )
    finally:
        agent.close()


@app.post('/v1/sql/analyze')
def sql_analyze(payload: SqlAnalyzeRequest):
    """只读 SQL 分析：Guard -> 规范化 -> 列级血缘，不执行任何查询、不返回任何数据行。"""
    source = payload.source_id or 'demo_retail'
    if source not in DATABASE_SOURCES:
        raise HTTPException(400, detail={'error_code': 'UNKNOWN_SOURCE'})
    catalog = Catalog(_read_dsn(), source)
    analysis = {
        'source_id': source,
        'catalog_version': catalog.version,
        'executed': False,
        'guard': {'allowed': False, 'reason': None},
        'canonical': None,
        'lineage': None,
        'notes': ['本接口只做静态分析：不执行查询、不返回数据行、不写任何表。'],
    }
    try:
        checked = guard_sql(payload.sql, catalog)
    except PolicyError as exc:
        analysis['guard'] = {'allowed': False, 'reason': exc.reason}
        return jsonable_encoder(analysis)
    analysis['guard'] = {
        'allowed': True,
        'reason': None,
        'guarded_sql': checked.sql,
        'tables': list(checked.tables),
        'param_count': len(checked.params),
    }
    try:
        canonical = canonicalize_sql(payload.sql, catalog)
    except CanonicalizationError as exc:
        analysis['canonical'] = {'error_code': exc.reason}
    else:
        analysis['canonical'] = {
            'sql': canonical.sql,
            'digest': canonical.digest,
            'fingerprint': fingerprint(canonical, str(catalog.version)),
            'warnings': list(canonical.warnings),
            'tables': list(canonical.tables),
        }
    try:
        lineage = column_lineage(payload.sql, catalog)
    except LineageError as exc:
        analysis['lineage'] = {'error_code': exc.reason}
    else:
        analysis['lineage'] = {
            'columns': {
                output: [{'kind': source_.kind, 'table': source_.table, 'column': source_.column}
                         for source_ in sources]
                for output, sources in lineage.columns.items()
            },
            'contradictions': list(lineage.contradictions),
            'unknowns': list(lineage.unknowns),
            'statement_unresolved': lineage.statement_unresolved,
            'engine': lineage.engine,
            'limitation': '静态推导，不等于运行时数据流；unknown 是如实未知，不是近似结果。',
        }
    return jsonable_encoder(analysis)


@app.post('/v1/chat/stream')
def chat_stream(request: ChatRequest):
    kwargs = _chat_kwargs(request)
    updates: queue.Queue = queue.Queue()

    def sink(event: dict):
        # DataMindAgent._finish() attaches clarification contract fields before persistence.
        # Keep a non-mutating fallback only for synthetic stubbed events missing the contract.
        if (
            isinstance(event, dict)
            and event.get('event_type') == 'answer.clarification'
            and 'clarification_contract_version' not in (event.get('output_summary') or {})
        ):
            event = {
                **event,
                'output_summary': _with_clarification_contract(
                    event.get('output_summary') or {}, request.question
                ),
            }
        updates.put(event)

    agent = DataMindAgent(sink=sink)

    def worker():
        try:
            agent.run(request.question, **kwargs)
        finally:
            agent.close()
            updates.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def events():
        while True:
            try:
                event = updates.get(timeout=15)
            except queue.Empty:
                yield ': heartbeat\n\n'
                continue
            if event is None:
                break
            yield 'event: trace\ndata: ' + json.dumps(event, ensure_ascii=False, default=str) + '\n\n'

    return StreamingResponse(
        events(),
        media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )


# ---------- mount domain routers ----------

def _mount_router(target_app: FastAPI, sub_router) -> None:
    """Attach domain router ``APIRoute``s directly onto ``target_app.router.routes``.

    FastAPI >= 0.135 wraps ``include_router`` in ``_IncludedRouter`` nodes; flattening the
    already-built ``APIRoute`` entries keeps direct ``app.routes`` introspection (used by
    default-deny security coverage tests) 100% intact across modular router files.
    """
    target_app.router.routes.extend(sub_router.routes)
    if hasattr(target_app.router, '_bump_routes_version'):
        target_app.router._bump_routes_version()


def _experimental_api_enabled() -> bool:
    """Whether API-only experimental routes (private PDF pipeline + V-CAR) are mounted.

    Defaults to enabled (``1``) for full API & test compatibility; set
    ``DATAMIND_ENABLE_EXPERIMENTAL_API=0`` in lean deployments to unmount the 19
    frontend-unused routes in ``datamind/routers/pdf_private.py``.
    """
    raw = (os.environ.get('DATAMIND_ENABLE_EXPERIMENTAL_API') or '1').strip().lower()
    return raw not in {'0', 'false', 'no', 'off'}


for _domain_router in (
    *((pdf_private_router.router,) if _experimental_api_enabled() else ()),
    cad_router.router,
    uploads_router.router,
    governance_router.router,
    impact_router.router,
    documents_runs_router.router,
    wiki_router.router,
):
    _mount_router(app, _domain_router)
