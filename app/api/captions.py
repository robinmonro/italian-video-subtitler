"""Caption document API (build step B10): load/autosave, reset, retranslate, corrections.

GET/PUT /api/projects/{id}/captions, POST .../captions/reset, POST .../retranslate,
POST .../corrections. Optimistic concurrency: GET sends ``ETag: "v{version}"``; PUT needs
``If-Match`` (``7``, ``v7`` or ``"v7"``) and answers 409 with the server copy on mismatch.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app import costs, db, jobs
from app import translate as tr
from app.auth import ApiError, Session, require_name, settings_of
from app.captions import MAX_LINE, DocError, validate_doc

log = logging.getLogger(__name__)

router = APIRouter()

MAX_BODY = 512 * 1024
MAX_RETRANSLATE = 50
NO_STORE = {"cache-control": "no-store"}
_IF_MATCH_RE = re.compile(r'^(?:W/)?"?v?(\d{1,12})"?$')


class RetranslateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    block_ids: list[str] = Field(min_length=1, max_length=MAX_RETRANSLATE)
    # Which line is the source; default: each block's own ``lang``.
    direction: Literal["it_to_en", "en_to_it"] | None = None


class CorrectionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    block_ids: list[str] | None = Field(default=None, max_length=2000)
    full: bool = False


# --------------------------------------------------------------------------- helpers
def _etag(version: int) -> str:
    return f'"v{version}"'


def _with_version(doc_json: str, version: int) -> dict:
    return {**json.loads(doc_json), "version": version}


def _project(project_id: str, session: Session):
    """The caller's project row, else 404 (other owners' projects look absent)."""
    if not db.is_valid_id(project_id):
        raise ApiError(404, "not_found")
    row = (
        db.connect()
        .execute(
            "SELECT id, owner, duration FROM projects WHERE id = ? AND owner = ?",
            (project_id, session.owner_key),
        )
        .fetchone()
    )
    if row is None:
        raise ApiError(404, "not_found")
    return row


def _captions(conn, project_id: str):
    row = conn.execute(
        "SELECT version, doc, auto_doc FROM captions WHERE project_id = ?",
        (project_id,),
    ).fetchone()
    if row is None:
        raise ApiError(409, "not_ready")
    return row


def _doc_response(doc: dict, version: int, status: int = 200) -> JSONResponse:
    return JSONResponse(
        doc, status_code=status, headers={**NO_STORE, "ETag": _etag(version)}
    )


async def _read_body(request: Request) -> bytes:
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > MAX_BODY:
        raise ApiError(413, "too_large")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise ApiError(413, "too_large")
        chunks.append(chunk)
    return b"".join(chunks)


# --------------------------------------------------------------------------- routes
@router.get("/projects/{project_id}/captions")
def get_captions(project_id: str, session: Session = Depends(require_name)):
    _project(project_id, session)
    row = _captions(db.connect(), project_id)
    return _doc_response(_with_version(row["doc"], row["version"]), row["version"])


def _save(project_id: str, session: Session, if_match: str | None, raw: bytes):
    project = _project(project_id, session)
    _captions(db.connect(), project_id)  # 409 not_ready before validating
    if if_match is None:
        raise ApiError(428, "if_match_required")
    try:
        body = json.loads(raw)
    except ValueError:
        return JSONResponse(
            {"error": "invalid_doc", "detail": "body is not JSON"}, status_code=422
        )
    try:
        doc = validate_doc(body, project["duration"])
    except DocError as exc:
        return JSONResponse(exc.payload, status_code=422)
    m = _IF_MATCH_RE.match(if_match.strip())
    wanted = int(m.group(1)) if m else None
    with db.tx() as conn:
        row = _captions(conn, project_id)
        if wanted != row["version"]:
            return JSONResponse(
                {
                    "error": "version_conflict",
                    "doc": _with_version(row["doc"], row["version"]),
                },
                status_code=409,
                headers={**NO_STORE, "ETag": _etag(row["version"])},
            )
        version = row["version"] + 1
        conn.execute(
            "UPDATE captions SET doc = ?, version = ?, updated_at = ? WHERE project_id = ?",
            (json.dumps(doc, ensure_ascii=False), version, time.time(), project_id),
        )
    return JSONResponse(
        {"version": version}, headers={**NO_STORE, "ETag": _etag(version)}
    )


@router.put("/projects/{project_id}/captions")
async def put_captions(
    project_id: str, request: Request, session: Session = Depends(require_name)
):
    raw = await _read_body(request)
    return await run_in_threadpool(
        _save, project_id, session, request.headers.get("if-match"), raw
    )


@router.post("/projects/{project_id}/captions/reset")
def reset_captions(project_id: str, session: Session = Depends(require_name)):
    _project(project_id, session)
    with db.tx() as conn:
        row = _captions(conn, project_id)
        version = row["version"] + 1
        conn.execute(
            "UPDATE captions SET doc = auto_doc, version = ?, updated_at = ? "
            "WHERE project_id = ?",
            (version, time.time(), project_id),
        )
    return _doc_response(_with_version(row["auto_doc"], version), version)


def _source_lang(block: dict, direction: str | None) -> str:
    if direction == "it_to_en":
        return "it"
    if direction == "en_to_it":
        return "en"
    return "en" if block.get("lang") == "en" else "it"


@router.post("/projects/{project_id}/retranslate")
def retranslate(
    project_id: str,
    body: RetranslateIn,
    request: Request,
    session: Session = Depends(require_name),
):
    _project(project_id, session)
    row = _captions(db.connect(), project_id)
    blocks = json.loads(row["doc"]).get("blocks", [])
    wanted = set(body.block_ids)
    # Translate a copy whose ``lang`` says which line is the source for this request.
    src = {b["id"]: _source_lang(b, body.direction) for b in blocks}
    work = [{**b, "lang": src[b["id"]]} for b in blocks]
    settings = settings_of(request)
    # ~4 s of speech per block is a generous estimate for a short retranslation
    costs.ensure_budget(settings, costs.estimate_translation_usd(settings, 4.0 * len(work)))
    try:
        out, usage = tr.retranslate(
            work, body.block_ids, settings.claude_model, client=jobs.make_claude(settings)
        )
    except Exception:
        log.exception("retranslate failed for project %s", project_id)
        raise ApiError(502, "translate_failed") from None
    missing = set(usage.missing)
    fresh = {
        b["id"]: b for b in out if b["id"] in wanted and b["id"] not in missing
    }
    event = usage.cost_event(settings.claude_prices)
    units = usage.input_tokens + usage.output_tokens
    units += usage.cache_creation_input_tokens + usage.cache_read_input_tokens
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO cost_events (ts, owner, project_id, provider, units, usd) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                time.time(),
                session.owner_key,
                project_id,
                event["provider"],
                units,
                event["usd"],
            ),
        )
        # Re-read: an autosave may have landed while Claude was answering.
        row = _captions(conn, project_id)
        doc = json.loads(row["doc"])
        updated = []
        for b in doc.get("blocks", []):
            new = fresh.get(b["id"])
            if new is None:
                continue
            target = "it" if src.get(b["id"]) == "en" else "en"
            b[target] = (new.get(target) or "")[:MAX_LINE]
            updated.append(b)
        version = row["version"]
        if updated:
            version += 1
            conn.execute(
                "UPDATE captions SET doc = ?, version = ?, updated_at = ? "
                "WHERE project_id = ?",
                (json.dumps(doc, ensure_ascii=False), version, time.time(), project_id),
            )
    return JSONResponse(
        {"version": version, "blocks": updated, "missing": sorted(wanted - set(fresh))},
        headers={**NO_STORE, "ETag": _etag(version)},
    )


@router.post("/projects/{project_id}/corrections", status_code=202)
def queue_corrections(
    project_id: str,
    body: CorrectionsIn | None = None,
    session: Session = Depends(require_name),
):
    _project(project_id, session)
    params = (body or CorrectionsIn()).model_dump(exclude_none=True)
    with db.tx() as conn:
        _captions(conn, project_id)
        existing = conn.execute(
            "SELECT id FROM jobs WHERE project_id = ? AND kind = 'corrections' "
            "AND state IN ('queued', 'running') ORDER BY id LIMIT 1",
            (project_id,),
        ).fetchone()
        if existing is not None:
            job_id = existing["id"]
        else:
            job_id = conn.execute(
                "INSERT INTO jobs (project_id, kind, params, state) "
                "VALUES (?, 'corrections', ?, 'queued')",
                (project_id, json.dumps(params)),
            ).lastrowid
    jobs.wake()
    return JSONResponse({"job_id": job_id}, status_code=202, headers=NO_STORE)
