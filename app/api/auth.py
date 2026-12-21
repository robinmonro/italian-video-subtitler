"""POST /api/login, POST /api/logout, GET/PUT /api/me."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.auth import (
    ApiError,
    Session,
    clean_name,
    clear_session_cookie,
    current_session,
    issue_token,
    require_session,
    set_session_cookie,
    settings_of,
    verify_password,
)
from app.ratelimit import client_ip, limiter_for

router = APIRouter()

LOGIN_RATE = 5
LOGIN_PER_S = 60
NO_STORE = {"cache-control": "no-store"}


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(max_length=1024)


class NameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=200)


def _me(session: Session | None) -> dict:
    return {
        "authenticated": session is not None,
        "name": session.name if session else None,
    }


# Sync handlers: argon2 verify is CPU-bound, so FastAPI runs these in its threadpool.
@router.post("/login", status_code=204)
def login(body: LoginIn, request: Request) -> Response:
    decision = limiter_for(request.app).check(
        "login", client_ip(request), LOGIN_RATE, LOGIN_PER_S
    )
    if not decision.allowed:
        raise ApiError(429, "rate_limited", {"Retry-After": str(decision.retry_after)})
    settings = settings_of(request)
    if not settings.session_secret:
        raise ApiError(503, "not_configured")
    if not verify_password(settings, body.password):
        raise ApiError(401, "wrong_password")
    previous = current_session(request)  # keep the display name across re-logins
    response = Response(status_code=204, headers=NO_STORE)
    set_session_cookie(
        response, issue_token(settings, previous.name if previous else None)
    )
    return response


@router.post("/logout", status_code=204)
def logout() -> Response:
    response = Response(status_code=204, headers=NO_STORE)
    clear_session_cookie(response)
    return response


@router.get("/me")
def get_me(request: Request, response: Response) -> dict:
    response.headers.update(NO_STORE)
    return _me(current_session(request))


@router.put("/me")
def put_me(
    body: NameIn,
    request: Request,
    response: Response,
    session: Session = Depends(require_session),
) -> dict:
    name = clean_name(body.name)
    if name is None:
        raise ApiError(422, "invalid_name")
    set_session_cookie(response, issue_token(settings_of(request), name))
    response.headers.update(NO_STORE)
    return _me(Session(name=name))
