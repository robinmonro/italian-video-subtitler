"""Exports: POST /api/projects/{id}/preview, POST /api/projects/{id}/renders,
GET /api/renders/{rid}, GET /api/renders/{rid}/download.

Projects belong to the session's display name; anything else is a 404 (ids don't leak).
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from app import costs, db, jobs, media, render
from app.auth import ApiError, Session, require_name, settings_of
from app.ratelimit import limiter_for

router = APIRouter()

PREVIEW_RATE, PREVIEW_PER_S = 60, 60
NO_STORE = {"cache-control": "no-store"}
ACTIVE_STATES = ("queued", "rendering", "done")
_VIDEO_EXT = re.compile(r"\.(mp4|mov|m4v|mkv|webm|3gp|avi)$", re.IGNORECASE)


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: float = Field(ge=0, le=36000)
    export: dict[str, Any] | None = None
    style: dict[str, Any] | None = None


class RenderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    export: dict[str, Any] | None = None


def _project(project_id: str, session: Session) -> sqlite3.Row:
    if not db.is_valid_id(project_id):
        raise ApiError(404, "not_found")
    row = (
        db.connect()
        .execute("SELECT id, owner, title FROM projects WHERE id = ?", (project_id,))
        .fetchone()
    )
    if row is None or row["owner"] != session.owner_key:
        raise ApiError(404, "not_found")
    return row


def _render_row(render_id: str, session: Session) -> sqlite3.Row:
    if not db.is_valid_id(render_id):
        raise ApiError(404, "not_found")
    row = (
        db.connect()
        .execute(
            "SELECT r.*, p.owner, p.title FROM renders r JOIN projects p ON p.id = r.project_id"
            " WHERE r.id = ?",
            (render_id,),
        )
        .fetchone()
    )
    if row is None or row["owner"] != session.owner_key:
        raise ApiError(404, "not_found")
    return row


def _progress(row: sqlite3.Row) -> float:
    if row["state"] == "done":
        return 1.0
    job = (
        db.connect()
        .execute(
            "SELECT progress FROM jobs WHERE kind = 'render' AND project_id = ?"
            " AND json_extract(params, '$.render_id') = ? ORDER BY id DESC LIMIT 1",
            (row["project_id"], row["id"]),
        )
        .fetchone()
    )
    return float(job["progress"]) if job else 0.0


def _status(row: sqlite3.Row, **extra: object) -> dict:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "state": row["state"],
        "progress": _progress(row),
        "bytes": row["bytes"],
        "error": row["error"],
        **extra,
    }


def download_name(title: str | None) -> str:
    """Download name: <title or video>_subtitled.mp4, reduced to letters, digits, '-' and '_'."""
    stem = _VIDEO_EXT.sub("", (title or "").strip())
    stem = re.sub(r"[^\w-]+", "_", stem).strip("_")[:80]
    return f"{stem or 'video'}_subtitled.mp4"


@router.post("/projects/{project_id}/preview")
def post_preview(
    project_id: str,
    body: PreviewIn,
    request: Request,
    session: Session = Depends(require_name),
) -> Response:
    _project(project_id, session)
    decision = limiter_for(request.app).check(
        "preview", session.owner_key or "", PREVIEW_RATE, PREVIEW_PER_S
    )
    if not decision.allowed:
        raise ApiError(429, "rate_limited", {"Retry-After": str(decision.retry_after)})
    try:
        jpeg = render.preview(project_id, body.t, body.export, body.style)
    except (TypeError, ValueError):
        raise ApiError(422, "invalid_settings") from None
    except render.RenderError:
        raise ApiError(409, "not_ready") from None
    except media.MediaError:
        raise ApiError(500, "preview_failed") from None
    return Response(jpeg, media_type="image/jpeg", headers=NO_STORE)


@router.post("/projects/{project_id}/renders")
def post_render(
    project_id: str,
    request: Request,
    body: RenderIn | None = None,
    session: Session = Depends(require_name),
) -> dict:
    _project(project_id, session)
    try:
        doc, version = render.current_doc(project_id)
    except render.RenderError:
        raise ApiError(409, "not_ready") from None
    try:
        export = render.normalize_export(
            {**(doc.get("export") or {}), **((body.export if body else None) or {})}
        )
        style = render.normalize_style(doc.get("style"))
    except (TypeError, ValueError):
        raise ApiError(422, "invalid_export") from None
    digest = render.settings_hash(export, style, version)
    pdir = db.project_dir(project_id)
    for row in db.connect().execute(
        "SELECT * FROM renders WHERE project_id = ? AND settings_hash = ? AND doc_version = ?"
        " AND state IN ('queued', 'rendering', 'done') ORDER BY created_at DESC",
        (project_id, digest, version),
    ):
        if row["state"] != "done" or (row["path"] and (pdir / row["path"]).is_file()):
            return _status(row, reused=True)

    settings = settings_of(request)
    costs.ensure_budget(settings, costs.estimate_render_usd(settings))
    render_id = db.new_id()
    render.save_snapshot(project_id, render_id, doc)
    settings_json = json.dumps({"export": export, "style": style}, sort_keys=True)
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO renders (id, project_id, settings_hash, doc_version, settings, state)"
            " VALUES (?, ?, ?, ?, ?, 'queued')",
            (render_id, project_id, digest, version, settings_json),
        )
        jobs.enqueue(project_id, "render", {"render_id": render_id}, jobs.RENDER_LANE)
    row = (
        db.connect()
        .execute("SELECT * FROM renders WHERE id = ?", (render_id,))
        .fetchone()
    )
    return _status(row, reused=False)


@router.get("/renders/{render_id}")
def get_render(
    render_id: str, response: Response, session: Session = Depends(require_name)
) -> dict:
    response.headers.update(NO_STORE)
    return _status(_render_row(render_id, session))


@router.get("/renders/{render_id}/download")
def download_render(
    render_id: str, session: Session = Depends(require_name)
) -> FileResponse:
    row = _render_row(render_id, session)
    if row["state"] != "done" or not row["path"]:
        raise ApiError(409, "not_ready")
    pdir = db.project_dir(row["project_id"])
    path = (pdir / row["path"]).resolve()
    if path.parent != (pdir / render.RENDERS_SUBDIR).resolve() or not path.is_file():
        raise ApiError(404, "not_found")
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=download_name(row["title"]),
        headers={"cache-control": "private, no-store"},
    )
