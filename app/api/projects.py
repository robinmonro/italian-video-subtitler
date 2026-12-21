"""Chunked uploads and projects: /api/uploads*, /api/projects* (B5).

Upload flow: ``POST /api/uploads`` creates the project (status ``uploading``) and a sparse
``{project_dir}/source.part`` of the declared size. Chunks are raw bodies written at
``n * chunk_size``; ``received`` is a little-endian bitset (bit ``n`` = byte ``n // 8``,
mask ``1 << (n % 8)``). ``complete`` renames the file to ``source`` (no extension: the
client's name and type are never trusted), sets the project ``queued`` and inserts an
``ingest`` job for the job runner.

Other owners' projects are 404, never 403. Ids are checked with ``db.is_valid_id``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app import costs, db, jobs
from app.auth import ApiError, Session, require_name, settings_of

router = APIRouter()

MB = 1024 * 1024
MIN_FREE_BYTES = 1024 * MB  # free disk must be >= this + 3 x upload size (else 507)
ALLOWED_TYPES = frozenset(
    {
        "video/mp4",
        "video/quicktime",
        "video/webm",
        "video/x-matroska",
        "video/3gpp",
    }
)
PART_NAME = "source.part"
SOURCE_NAME = "source"
MEDIA_FILES = {
    "proxy.mp4": "video/mp4",
    "poster.jpg": "image/jpeg",
    "peaks.json": "application/json",
}
NO_STORE = {"cache-control": "no-store"}


class UploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    size: int = Field(ge=1)
    type: str = Field(max_length=100)
    name: str | None = Field(default=None, max_length=1024)  # original file name -> title


TITLE_MAX = 80
_TITLE_BAD = re.compile(r"[\x00-\x1f\x7f-\x9f/\\]+")


def clean_title(name: str | None) -> str:
    """File name -> project title: no extension, control characters or path separators;
    whitespace collapsed; at most TITLE_MAX characters."""
    text = " ".join(_TITLE_BAD.sub(" ", name or "").split())
    stem, dot, ext = text.rpartition(".")
    if dot and stem.strip() and 0 < len(ext) <= 5 and ext.isalnum():
        text = stem.strip()
    return text[:TITLE_MAX].strip()


# --- helpers ----------------------------------------------------------------


def _owner(session: Session) -> str:
    owner = session.owner_key
    if not owner:  # require_name guarantees a name; belt and braces
        raise ApiError(409, "name_required")
    return owner


def _disk_free(path: Path) -> int:
    return shutil.disk_usage(path).free


def _bit_set(bits: bytes, n: int) -> bool:
    return n // 8 < len(bits) and bool(bits[n // 8] & (1 << (n % 8)))


def _received(bits: bytes, n_chunks: int) -> list[int]:
    return [n for n in range(n_chunks) if _bit_set(bits, n)]


def _get_project(project_id: str, session: Session):
    if not db.is_valid_id(project_id):
        raise ApiError(404, "not_found")
    row = (
        db.connect()
        .execute(
            "SELECT * FROM projects WHERE id = ? AND owner = ?",
            (project_id, _owner(session)),
        )
        .fetchone()
    )
    if row is None:
        raise ApiError(404, "not_found")
    return row


def _get_upload(upload_id: str, session: Session):
    if not db.is_valid_id(upload_id):
        raise ApiError(404, "not_found")
    row = (
        db.connect()
        .execute(
            "SELECT u.* FROM uploads u JOIN projects p ON p.id = u.project_id "
            "WHERE u.id = ? AND p.owner = ?",
            (upload_id, _owner(session)),
        )
        .fetchone()
    )
    if row is None:
        raise ApiError(404, "not_found")
    return row


def _expected_len(upload, n: int) -> int:
    if n == upload["n_chunks"] - 1:
        return upload["size"] - n * upload["chunk_size"]
    return upload["chunk_size"]


def _write_chunk(upload, n: int, data: bytes) -> None:
    """Write at the chunk's offset, then set its bit (idempotent)."""
    part = db.project_dir(upload["project_id"]) / PART_NAME
    try:
        with open(part, "r+b") as f:
            f.seek(n * upload["chunk_size"])
            f.write(data)
    except FileNotFoundError:
        raise ApiError(409, "upload_closed") from None
    with db.tx() as conn:
        row = conn.execute(
            "SELECT received FROM uploads WHERE id = ?", (upload["id"],)
        ).fetchone()
        if row is None:
            raise ApiError(409, "upload_closed")
        bits = bytearray(row["received"])
        need = (upload["n_chunks"] + 7) // 8
        if len(bits) < need:
            bits.extend(b"\0" * (need - len(bits)))
        bits[n // 8] |= 1 << (n % 8)
        conn.execute(
            "UPDATE uploads SET received = ? WHERE id = ?", (bytes(bits), upload["id"])
        )


def _project_json(row) -> dict:
    conn = db.connect()
    pid = row["id"]
    job = conn.execute(
        "SELECT kind, state, progress, error FROM jobs WHERE project_id = ? "
        "ORDER BY id DESC LIMIT 1",
        (pid,),
    ).fetchone()
    upload = conn.execute(
        "SELECT id, n_chunks, chunk_size, size FROM uploads WHERE project_id = ?", (pid,)
    ).fetchone()
    renders = conn.execute(
        "SELECT id, state, doc_version, settings_hash, bytes, error, created_at "
        "FROM renders WHERE project_id = ? ORDER BY created_at DESC",
        (pid,),
    ).fetchall()
    return {
        "id": pid,
        "title": row["title"],
        "status": row["status"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "w": row["w"],
        "h": row["h"],
        "duration": row["duration"],
        "fps": row["fps"],
        "hdr": bool(row["hdr"]),
        "error": row["error"],
        "retryable": jobs.is_retryable(row["status"], row["error"]),
        "job": dict(job) if job else None,
        "upload": (
            {
                "upload_id": upload["id"],
                "n_chunks": upload["n_chunks"],
                "chunk_size": upload["chunk_size"],
                "size": upload["size"],
            }
            if upload
            else None
        ),
        "renders": [dict(r) for r in renders],
    }


# --- uploads ----------------------------------------------------------------


@router.post("/uploads", status_code=201)
def create_upload(
    body: UploadIn, request: Request, session: Session = Depends(require_name)
) -> JSONResponse:
    settings = settings_of(request)
    owner = _owner(session)
    if body.size > settings.max_upload_mb * MB:
        raise ApiError(413, "too_large")
    if body.type not in ALLOWED_TYPES:
        raise ApiError(415, "unsupported_type")
    if _disk_free(db.data_dir()) < MIN_FREE_BYTES + 3 * body.size:
        raise ApiError(507, "disk_full")
    costs.ensure_budget(settings, costs.estimate_upload_usd(settings, size_bytes=body.size))

    chunk_size = settings.upload_chunk_bytes
    n_chunks = (body.size + chunk_size - 1) // chunk_size
    project_id, upload_id = db.new_id(), db.new_id()
    pdir = db.project_dir(project_id)
    pdir.mkdir()
    with open(pdir / PART_NAME, "wb") as f:
        f.truncate(body.size)  # sparse preallocation
    now = time.time()
    try:
        with db.tx() as conn:
            conn.execute(
                "INSERT INTO projects (id, owner, title, status, created_at, expires_at) "
                "VALUES (?, ?, ?, 'uploading', ?, ?)",
                (
                    project_id,
                    owner,
                    clean_title(body.name),
                    now,
                    now + settings.retention_hours * 3600,
                ),
            )
            conn.execute(
                "INSERT INTO uploads (id, project_id, size, chunk_size, n_chunks, "
                "received, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    upload_id,
                    project_id,
                    body.size,
                    chunk_size,
                    n_chunks,
                    bytes((n_chunks + 7) // 8),
                    now,
                ),
            )
    except BaseException:
        shutil.rmtree(pdir, ignore_errors=True)
        raise
    return JSONResponse(
        {"upload_id": upload_id, "project_id": project_id, "chunk_size": chunk_size},
        status_code=201,
        headers=NO_STORE,
    )


@router.put("/uploads/{upload_id}/chunks/{n}", status_code=204)
async def put_chunk(
    upload_id: str, n: int, request: Request, session: Session = Depends(require_name)
) -> Response:
    upload = await run_in_threadpool(_get_upload, upload_id, session)
    if not 0 <= n < upload["n_chunks"]:
        raise ApiError(400, "bad_chunk_index")
    limit = upload["chunk_size"]
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise ApiError(413, "chunk_too_large")
    buf = bytearray()
    async for piece in request.stream():
        buf += piece
        if len(buf) > limit:
            raise ApiError(413, "chunk_too_large")
    if len(buf) != _expected_len(upload, n):
        raise ApiError(400, "bad_chunk_size")
    await run_in_threadpool(_write_chunk, upload, n, bytes(buf))
    return Response(status_code=204)


@router.get("/uploads/{upload_id}")
def get_upload(upload_id: str, session: Session = Depends(require_name)) -> JSONResponse:
    upload = _get_upload(upload_id, session)
    return JSONResponse(
        {
            "upload_id": upload["id"],
            "project_id": upload["project_id"],
            "size": upload["size"],
            "chunk_size": upload["chunk_size"],
            "n_chunks": upload["n_chunks"],
            "received": _received(upload["received"], upload["n_chunks"]),
        },
        headers=NO_STORE,
    )


@router.post("/uploads/{upload_id}/complete")
def complete_upload(
    upload_id: str, session: Session = Depends(require_name)
) -> JSONResponse:
    upload = _get_upload(upload_id, session)
    project_id = upload["project_id"]
    pdir = db.project_dir(project_id)
    with db.tx() as conn:
        row = conn.execute(
            "SELECT received, n_chunks FROM uploads WHERE id = ?", (upload_id,)
        ).fetchone()
        if row is None:
            raise ApiError(404, "not_found")
        have = set(_received(row["received"], row["n_chunks"]))
        if len(have) != row["n_chunks"]:
            return JSONResponse(
                {
                    "error": "missing_chunks",
                    "missing": [i for i in range(row["n_chunks"]) if i not in have],
                },
                status_code=409,
            )
        part = pdir / PART_NAME
        if part.stat().st_size != upload["size"]:
            raise ApiError(409, "size_mismatch")
        with open(part, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(part, pdir / SOURCE_NAME)
        conn.execute(
            "UPDATE projects SET status = 'queued' WHERE id = ?", (project_id,)
        )
        conn.execute(
            "INSERT INTO jobs (project_id, kind, lane, state) "
            "VALUES (?, 'ingest', 'cpu', 'queued')",
            (project_id,),
        )
        conn.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
    jobs.wake()
    return JSONResponse(
        {"project_id": project_id, "status": "queued"}, headers=NO_STORE
    )


# --- projects ---------------------------------------------------------------


@router.get("/projects")
def list_projects(session: Session = Depends(require_name)) -> JSONResponse:
    rows = (
        db.connect()
        .execute(
            "SELECT id, title, status, error, created_at, expires_at, duration FROM projects "
            "WHERE owner = ? ORDER BY created_at DESC, rowid DESC",
            (_owner(session),),
        )
        .fetchall()
    )
    out = []
    for r in rows:
        has_poster = (db.project_dir(r["id"]) / "poster.jpg").is_file()
        out.append(
            {
                **dict(r),
                "retryable": jobs.is_retryable(r["status"], r["error"]),
                "thumbnail": f"/api/projects/{r['id']}/poster.jpg" if has_poster else None,
            }
        )
    return JSONResponse({"projects": out}, headers=NO_STORE)


@router.get("/projects/{project_id}")
def get_project(
    project_id: str, request: Request, session: Session = Depends(require_name)
) -> Response:
    body = _project_json(_get_project(project_id, session))
    payload = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    etag = '"' + hashlib.sha256(payload).hexdigest()[:32] + '"'
    headers = {"etag": etag, "cache-control": "private, no-cache"}
    inm = request.headers.get("if-none-match", "")
    if etag in {t.strip().removeprefix("W/") for t in inm.split(",")}:
        return Response(status_code=304, headers=headers)
    return Response(payload, media_type="application/json", headers=headers)


@router.post("/projects/{project_id}/retry", status_code=202)
def retry_project(
    project_id: str, request: Request, session: Session = Depends(require_name)
) -> JSONResponse:
    row = _get_project(project_id, session)
    if not jobs.is_retryable(row["status"], row["error"]):
        raise ApiError(409, "not_retryable")
    settings = settings_of(request)
    duration = row["duration"]
    if row["error"] == jobs.TRANSLATE_FAILED:
        est = costs.estimate_translation_usd(settings, duration or settings.max_duration_s)
        costs.ensure_budget(settings, est)
    elif duration is not None:  # failed at transcribe (an ingest failure has no duration)
        costs.ensure_budget(settings, costs.estimate_upload_usd(settings, duration))
    stage = jobs.retry_project(project_id)
    if stage is None:
        raise ApiError(409, "not_retryable")
    return JSONResponse(
        {"project_id": project_id, "stage": stage}, status_code=202, headers=NO_STORE
    )


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, session: Session = Depends(require_name)) -> Response:
    _get_project(project_id, session)
    jobs.cancel_project(project_id)  # marks rows cancelled and kills running subprocesses
    with db.tx() as conn:
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    shutil.rmtree(db.project_dir(project_id), ignore_errors=True)
    return Response(status_code=204)


def _media(project_id: str, session: Session, name: str) -> FileResponse:
    _get_project(project_id, session)
    path = db.project_dir(project_id) / name
    if not path.is_file():
        raise ApiError(404, "not_found")
    return FileResponse(
        path,
        media_type=MEDIA_FILES[name],
        headers={"cache-control": "private, no-cache"},
    )


@router.get("/projects/{project_id}/proxy.mp4")
def get_proxy(project_id: str, session: Session = Depends(require_name)) -> FileResponse:
    return _media(project_id, session, "proxy.mp4")


@router.get("/projects/{project_id}/poster.jpg")
def get_poster(project_id: str, session: Session = Depends(require_name)) -> FileResponse:
    return _media(project_id, session, "poster.jpg")


@router.get("/projects/{project_id}/peaks.json")
def get_peaks(project_id: str, session: Session = Depends(require_name)) -> FileResponse:
    return _media(project_id, session, "peaks.json")
