"""All /api routers. Every route here gets the CSRF check (non-GET/HEAD needs X-Req + Origin).

``install_api(app)`` must run before ``_mount_spa`` in app/main.py. Add new routers to
``api_router`` below so they inherit the CSRF dependency.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI

from app.api import auth
from app.api import captions
from app.api import costs
from app.api import projects
from app.api import renders
from app.auth import ApiError, api_error_handler, csrf_protect

api_router = APIRouter(prefix="/api", dependencies=[Depends(csrf_protect)])
api_router.include_router(auth.router)
api_router.include_router(captions.router)
api_router.include_router(costs.router)
api_router.include_router(projects.router)
api_router.include_router(renders.router)


def install_api(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)
    app.include_router(api_router)
