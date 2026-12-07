"""Local authentication (/v1/auth/*) and source-authority governance (/v1/authority/*) routes."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from ..common.db import meta_read_dsn as _read_dsn, meta_write_dsn as _write_dsn

router = APIRouter()


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class AuthorityBasis(BaseModel):
    model_config = {'extra': 'forbid'}
    document_id: str = Field(min_length=1, max_length=64)
    document_version: int = Field(ge=1)
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    page_no: int = Field(ge=1)


class AuthorityRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    request_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    question: str = Field(min_length=1, max_length=2000)
    measurement_id: str = Field(min_length=1, max_length=64)
    candidate_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    selected_source: Literal['production', 'report']
    valid_from: str = Field(min_length=1, max_length=50)
    valid_to: str = Field(min_length=1, max_length=50)
    basis: AuthorityBasis
    rationale: str = Field(min_length=10, max_length=1000)


class AuthorityEventRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    request_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    previous_event_id: str | None = Field(default=None, max_length=64)
    decision: Literal['approved', 'rejected', 'revoked']
    reason: str = Field(min_length=1, max_length=1000)


# ---------- auth (/v1/auth/*) ----------

@router.get('/v1/auth/me')
def auth_me(request: Request, response: Response):
    from ..auth import current

    identity = current(request, _write_dsn(), required=False, provision_demo=False)
    response.headers['Cache-Control'] = 'no-store'
    return {
        'user': {k: v for k, v in identity.items() if k not in {'csrf_token', '_session_hash', '_demo'}}
        if identity else None,
        'csrf_token': identity['csrf_token'] if identity else None,
    }


@router.post('/v1/auth/login')
def auth_login(payload: LoginRequest, request: Request, response: Response):
    from ..auth import COOKIE, SESSION_SECONDS, login

    token, user, csrf = login(request, payload.username, payload.password, _write_dsn())
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite='strict',
        secure=request.url.scheme == 'https',
        path='/',
    )
    response.headers['Cache-Control'] = 'no-store'
    return {'user': user, 'csrf_token': csrf}


@router.post('/v1/auth/logout')
def auth_logout(request: Request, response: Response):
    from ..auth import COOKIE, logout

    logout(request, _write_dsn())
    response.delete_cookie(COOKIE, path='/')
    return {'status': 'signed_out'}


# ---------- source authority (/v1/authority/*) ----------

@router.get('/v1/authority/candidates')
def authority_candidates(question: str = Query(min_length=1, max_length=2000)):
    from ..authority import candidates

    try:
        return jsonable_encoder({'candidates': candidates(question, _read_dsn())})
    except ValueError as exc:
        raise HTTPException(422, detail={'error_code': str(exc)})


@router.get('/v1/authority/rules')
def authority_rules():
    from ..authority import list_rules

    return jsonable_encoder({'rules': list_rules(_read_dsn())})


@router.post('/v1/authority/rules')
def authority_register(payload: AuthorityRequest, request: Request):
    from ..authority import register

    try:
        rule = register(payload.model_dump(), request.state.identity, _write_dsn())
    except ValueError as exc:
        raise HTTPException(422, detail={'error_code': str(exc)})
    return jsonable_encoder({'rule': rule})


@router.get('/v1/authority/rules/{rule_id}/events')
def authority_history(rule_id: str):
    from ..authority import history

    return jsonable_encoder({'events': history(rule_id, _read_dsn())})


@router.post('/v1/authority/rules/{rule_id}/events')
def authority_activate(rule_id: str, payload: AuthorityEventRequest, request: Request):
    from ..authority import activation

    return jsonable_encoder({'event': activation(rule_id, payload.model_dump(), request.state.identity, _write_dsn())})
