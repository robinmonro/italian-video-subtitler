"""Login, signed session cookies, display names and the CSRF/Origin check.

Sessions are stateless: the cookie ``__Host-sid`` holds
``base64url(json payload) + "." + base64url(HMAC-SHA256(SESSION_SECRET, payload))``
with payload ``{iat, exp, epoch, name?}``. Bumping ``SESSION_EPOCH`` revokes every session.
Display names are a convenience, not access control (docs/WEBSITE_PLAN.md §5).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
import unicodedata
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response

from app.config import Settings

log = logging.getLogger("app.auth")

COOKIE_NAME = "__Host-sid"
SESSION_TTL_S = 30 * 24 * 3600
CLOCK_SKEW_S = 60
NAME_MAX = 30
NAME_PUNCT = frozenset(" .-_'")
SAFE_METHODS = frozenset({"GET", "HEAD"})
MAX_COOKIE_LEN = 4096

_hasher = PasswordHasher()


class ApiError(HTTPException):
    """An error rendered as ``{"error": code}`` (handler installed by ``app.api.install_api``)."""

    def __init__(
        self, status_code: int, error: str, headers: dict[str, str] | None = None
    ):
        super().__init__(status_code=status_code, detail=error, headers=headers)
        self.error = error


async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        {"error": exc.error}, status_code=exc.status_code, headers=exc.headers
    )


@dataclass(frozen=True)
class Session:
    name: str | None = None
    iat: int = 0
    exp: int = 0

    @property
    def owner_key(self) -> str | None:
        """Normalised name used for project ownership ("Robin" == "robin")."""
        return name_key(self.name) if self.name else None


# --- password ---------------------------------------------------------------


def verify_password(settings: Settings, password: str) -> bool:
    """argon2id verify (constant-time compare inside argon2). Unset hash: always False."""
    stored = settings.app_password_hash.strip()
    if not stored:
        log.error(
            "login refused: APP_PASSWORD_HASH is not set (run scripts/hash_password.py)"
        )
        return False
    try:
        return _hasher.verify(stored, password)
    except InvalidHashError:
        log.error("login refused: APP_PASSWORD_HASH is not a valid argon2 hash")
        return False
    except VerificationError:  # includes VerifyMismatchError
        return False


# --- display names ----------------------------------------------------------


def clean_name(raw: object) -> str | None:
    """Trimmed, NFC, single-spaced name, or None if invalid.

    1-30 chars of letters, digits, space and . - _ ' with at least one letter or digit.
    """
    if not isinstance(raw, str):
        return None
    name = " ".join(
        part for part in unicodedata.normalize("NFC", raw).strip().split(" ") if part
    )
    if not 1 <= len(name) <= NAME_MAX:
        return None
    if not all(ch.isalpha() or ch.isdecimal() or ch in NAME_PUNCT for ch in name):
        return None
    if not any(ch.isalpha() or ch.isdecimal() for ch in name):
        return None
    return name


def name_key(name: str) -> str:
    return name.casefold()


# --- cookie signing ---------------------------------------------------------


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(secret: str, body: str) -> str:
    mac = hmac.new(
        secret.encode("utf-8"), b"sid1." + body.encode("ascii"), hashlib.sha256
    )
    return _b64e(mac.digest())


def issue_token(
    settings: Settings, name: str | None = None, now: int | None = None
) -> str:
    if not settings.session_secret:
        raise ApiError(503, "not_configured")
    now = int(time.time()) if now is None else now
    payload: dict[str, object] = {
        "iat": now,
        "exp": now + SESSION_TTL_S,
        "epoch": settings.session_epoch,
    }
    if name:
        payload["name"] = name
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(settings.session_secret, body)}"


def read_token(
    settings: Settings, token: str | None, now: int | None = None
) -> Session | None:
    """Session for a valid token; None if missing, tampered, expired or from an old epoch."""
    if not token or not settings.session_secret or len(token) > MAX_COOKIE_LEN:
        return None
    body, sep, sig = token.partition(".")
    if not sep or not body or not sig:
        return None
    try:
        expected = _sign(settings.session_secret, body)
    except UnicodeEncodeError:
        return None
    if not hmac.compare_digest(
        expected.encode("ascii"), sig.encode("utf-8", "replace")
    ):
        return None
    try:
        payload = json.loads(_b64d(body))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    iat, exp, epoch = payload.get("iat"), payload.get("exp"), payload.get("epoch")
    if not all(type(v) is int for v in (iat, exp, epoch)):
        return None
    now = int(time.time()) if now is None else now
    if epoch != settings.session_epoch or exp <= now or iat > now + CLOCK_SKEW_S:
        return None
    name = payload.get("name")
    name = clean_name(name) if name is not None else None
    return Session(name=name, iat=iat, exp=exp)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_TTL_S,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        COOKIE_NAME, path="/", secure=True, httponly=True, samesite="lax"
    )


# --- dependencies -----------------------------------------------------------


def settings_of(request: Request) -> Settings:
    return request.app.state.settings


def current_session(request: Request) -> Session | None:
    return read_token(settings_of(request), request.cookies.get(COOKIE_NAME))


def require_session(request: Request) -> Session:
    session = current_session(request)
    if session is None:
        raise ApiError(401, "unauthorized")
    return session


def require_name(request: Request) -> Session:
    session = require_session(request)
    if not session.name:
        raise ApiError(409, "name_required")
    return session


def csrf_protect(request: Request) -> None:
    """Non-GET/HEAD requests need ``X-Req: 1`` and, if sent, an exact same-origin Origin.

    ``request.url.scheme`` honours X-Forwarded-Proto via uvicorn ``--proxy-headers``.
    """
    if request.method in SAFE_METHODS:
        return
    if request.headers.get("x-req") != "1":
        raise ApiError(403, "csrf")
    origin = request.headers.get("origin")
    if origin is not None:
        host = request.headers.get("host", "")
        if not host or origin != f"{request.url.scheme}://{host}":
            raise ApiError(403, "csrf")
