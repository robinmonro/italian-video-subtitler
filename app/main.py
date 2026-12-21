"""App factory: security headers, /healthz, /api 404s and the SPA mount.

Run: uvicorn app.main:create_app --factory
API routers must be included before ``_mount_spa`` (its catch-alls match everything).
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from app import costs, db, janitor, jobs
from app.api import install_api
from app.config import Settings, load_settings

log = logging.getLogger("app")

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)

SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"content-security-policy", CSP.encode()),
    (b"strict-transport-security", b"max-age=63072000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
]
_HEADER_NAMES = {name for name, _ in SECURITY_HEADERS}

# No inline script or style: the CSP would block it.
PLACEHOLDER_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Italian Video Subtitler</title></head>
<body><h1>Italian Video Subtitler</h1>
<p>The web app has not been built yet (web/dist is missing).</p></body></html>
"""


class SecurityHeadersMiddleware:
    """Pure ASGI middleware: adds security headers to every HTTP response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() not in _HEADER_NAMES
                ]
                headers.extend(SECURITY_HEADERS)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def health_checks(settings: Settings) -> dict[str, bool]:
    checks = {"data_writable": False, "disk_free": False, "ffmpeg": ffmpeg_available()}
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=settings.data_dir, prefix=".healthz-"):
            pass
        checks["data_writable"] = True
        free_mb = shutil.disk_usage(settings.data_dir).free // (1024 * 1024)
        checks["disk_free"] = free_mb >= settings.healthz_min_free_mb
    except OSError:
        log.warning("healthz: data dir check failed", exc_info=False)
    return checks


def _mount_spa(app: FastAPI, dist: Path) -> None:
    @app.api_route(
        "/api/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
        include_in_schema=False,
    )
    async def api_not_found(rest: str) -> JSONResponse:
        return JSONResponse({"error": "not_found"}, status_code=404)

    dist_root = dist.resolve()
    index = dist_root / "index.html"

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def spa(path: str) -> Response:
        if not index.is_file():
            return HTMLResponse(PLACEHOLDER_HTML, headers={"cache-control": "no-cache"})
        if path:
            candidate = (dist_root / path).resolve()
            if candidate.is_relative_to(dist_root) and candidate.is_file():
                cache = (
                    "public, max-age=31536000, immutable"
                    if path.startswith("assets/")
                    else "no-cache"
                )
                return FileResponse(candidate, headers={"cache-control": cache})
        return FileResponse(index, headers={"cache-control": "no-cache"})


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    db.init(settings.data_dir)
    app.state.janitor = janitor.Janitor(settings)
    app.state.janitor.start()
    app.state.costs = costs.CostRefresher(settings)
    app.state.costs.start()
    app.state.jobs = jobs.Runner(settings)
    app.state.jobs.start()
    try:
        yield
    finally:
        app.state.jobs.stop()
        app.state.costs.stop()
        app.state.janitor.stop()
        db.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    log.info(
        "starting: data_dir=%s fake_providers=%s secrets=%s",
        settings.data_dir,
        settings.fake_providers,
        settings.secrets_present(),
    )

    app = FastAPI(
        title="Italian Video Subtitler",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(SecurityHeadersMiddleware)

    @app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
    def healthz(request: Request) -> JSONResponse:
        checks = health_checks(request.app.state.settings)
        ok = all(checks.values())
        return JSONResponse(
            {"ok": ok, "checks": checks},
            status_code=200 if ok else 503,
            headers={"cache-control": "no-store"},
        )

    install_api(app)  # /api routers: must come before _mount_spa
    _mount_spa(app, settings.web_dist)
    return app
