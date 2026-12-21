"""In-process job runner (build step B7): lanes, atomic claim, retries, heartbeat, cancel.

``Runner(settings).start()`` / ``.stop()`` from the FastAPI lifespan. Lanes: ``render`` (kind
'render' or lane 'render') and the default lane (every other job, whatever its ``lane`` value,
e.g. 'cpu' or 'default'), one worker thread each, plus one heartbeat thread. Jobs are rows in
``jobs``: add them with ``enqueue()`` or a plain INSERT (state 'queued').

- Claim: one ``UPDATE ... WHERE state='queued' AND run_after <= now`` (oldest id first).
- Heartbeat every 10 s; it also notices cancellation (row gone or state 'cancelled') and
  per-kind timeouts, and sets the job's cancel event. media.run() subprocesses started by the
  handler are killed when that event is set (``media.cancel_on``).
- Errors: ``TransientError`` (and httpx timeouts/5xx/429, retryable Anthropic and AssemblyAI
  errors) retry at 10 s / 60 s / 5 min; anything else fails with a plain-language message in
  ``jobs.error`` (and ``projects.error`` / ``renders.error``).
- On boot, jobs left 'running' go back to 'queued'.

Handlers are ``fn(ctx: JobContext) -> None`` in ``HANDLERS`` and write their outputs before
returning. ``cancel_project(pid)`` cancels a project's jobs and signals running ones at once.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app import asr, db, fakes, media
from app import translate as tr
from app.captions import EXPORT_DEFAULT, STYLE_DEFAULT
from app.config import Settings

log = logging.getLogger("app.jobs")

KINDS = ("ingest", "transcribe", "translate", "corrections", "render")
DEFAULT_LANE = "default"
RENDER_LANE = "render"
LANES: dict[str, int] = {DEFAULT_LANE: 1, RENDER_LANE: 1}  # lane -> worker threads
RETRY_DELAYS_S = (10.0, 60.0, 300.0)  # one per retry; then the job fails
HEARTBEAT_S = 10.0
POLL_S = 1.0  # idle workers re-check the queue this often (enqueue() also wakes them)
TIMEOUTS_S: dict[str, float] = {
    "ingest": 120.0,
    "transcribe": 600.0,
    "translate": 600.0,
    "corrections": 900.0,
    "render": 600.0,
}

# Files in db.project_dir(pid). The uploads API writes the original as SOURCE_NAME.
SOURCE_NAME = "source"
PROXY_NAME = "proxy.mp4"
POSTER_NAME = "poster.jpg"
AUDIO_NAME = "audio.m4a"
PEAKS_NAME = "peaks.json"

DEFAULT_SPEAKER = {"id": "A", "name": "Speaker 1", "color": "#142D78"}

MSG_GENERIC = "Processing stopped because of an unexpected error. Try again."
MSG_TIMEOUT = "Processing this video took too long. Try again."  # = media.py timeouts
MSG_BUSY = "A service we rely on is busy right now. Try again in a few minutes."
MSG_ASR = "We couldn’t transcribe this video’s audio. Try again."
MSG_ASR_FAILED = (
    "We couldn’t transcribe the speech in this video. Try a clip with clearer spoken audio."
)
MSG_NO_SOURCE = "The uploaded video is missing. Upload it again."
MSG_INTERRUPTED = "Processing was interrupted too many times. Try again."
MSG_CANCELLED = "Cancelled."
TRANSLATE_FAILED = "translate_failed"  # projects.error code: the UI shows "Retry translation"
CORRECTIONS_FAILED = "corrections_failed"
# Final failures worth retrying (busy service, timeouts, retries exhausted, unexpected errors).
# Media validation messages (too long, not a video, ...) and MSG_ASR_FAILED are permanent.
RETRYABLE_ERRORS = frozenset({MSG_GENERIC, MSG_TIMEOUT, MSG_BUSY, MSG_ASR, MSG_INTERRUPTED})
RETRY_STATUS = {"ingest": "queued", "transcribe": "transcribing", "translate": "translating"}


def is_retryable(status: str | None, error: str | None) -> bool:
    """Can POST /api/projects/{id}/retry requeue this project's failed stage?"""
    if error == TRANSLATE_FAILED:
        return True
    return status == "failed" and error in RETRYABLE_ERRORS


def retry_project(project_id: str) -> str | None:
    """Requeue the failed ingest/transcribe/translate job (attempts reset, params kept, so a
    transcribe resumes its transcript and is not billed twice), or queue a fresh translate.
    Returns the stage, or None if the project is not retryable."""
    with db.tx() as conn:
        p = conn.execute(
            "SELECT status, error FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        if p is None or not is_retryable(p["status"], p["error"]):
            return None
        job = conn.execute(
            "SELECT id, kind FROM jobs WHERE project_id = ? AND state = 'failed'"
            " AND kind IN ('ingest', 'transcribe', 'translate') ORDER BY id DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        if p["error"] == TRANSLATE_FAILED and (job is None or job["kind"] != "translate"):
            kind = "translate"
            enqueue(project_id, kind)
        elif job is None:
            return None
        else:
            kind = job["kind"]
            conn.execute(
                "UPDATE jobs SET state = 'queued', attempts = 0, run_after = 0, error = NULL,"
                " progress = 0, heartbeat_at = NULL WHERE id = ?",
                (job["id"],),
            )
        conn.execute(
            "UPDATE projects SET status = ?, error = NULL WHERE id = ?",
            (RETRY_STATUS[kind], project_id),
        )
    wake()
    return kind


class TransientError(Exception):
    """Worth retrying (network, timeout, 5xx, 429). The message is shown if retries run out."""


class PermanentError(Exception):
    """Won't succeed on retry. The message is plain language, safe to show to the user."""


class JobCancelled(Exception):
    """Raised inside a handler (ctx.check_cancel / ctx.sleep) once its cancel event is set."""


# --------------------------------------------------------------------------- enqueue / cancel

_wake = threading.Condition()
_live_lock = threading.Lock()
_live: dict[int, JobContext] = {}  # running job id -> context (this process)


def lane_for(kind: str, lane: str | None = None) -> str:
    return RENDER_LANE if kind == "render" else (lane or DEFAULT_LANE)


def enqueue(
    project_id: str,
    kind: str,
    params: dict | None = None,
    lane: str | None = None,
    *,
    run_after: float = 0.0,
) -> int:
    """Queue a job; returns its id. Joins the caller's transaction if one is open."""
    if kind not in KINDS:
        raise ValueError(f"unknown job kind {kind!r}")
    with db.tx() as conn:
        cur = conn.execute(
            "INSERT INTO jobs (project_id, kind, lane, params, state, run_after)"
            " VALUES (?, ?, ?, ?, 'queued', ?)",
            (project_id, kind, lane_for(kind, lane), json.dumps(params or {}), run_after),
        )
        job_id = int(cur.lastrowid)
    wake()
    return job_id


def wake() -> None:
    """Nudge idle workers (after a direct INSERT into jobs)."""
    with _wake:
        _wake.notify_all()


def cancel_project(project_id: str) -> int:
    """Mark the project's queued/running jobs 'cancelled' and signal running ones now
    (their subprocesses are killed). Returns how many rows changed."""
    with db.tx() as conn:
        n = conn.execute(
            "UPDATE jobs SET state = 'cancelled' WHERE project_id = ?"
            " AND state IN ('queued', 'running')",
            (project_id,),
        ).rowcount
    with _live_lock:
        ctxs = [c for c in _live.values() if c.project_id == project_id]
    for ctx in ctxs:
        ctx.request_cancel("cancelled")
    return n


# --------------------------------------------------------------------------- context


@dataclass
class JobContext:
    job_id: int
    project_id: str
    kind: str
    lane: str
    params: dict
    attempt: int  # 1 on the first run
    settings: Settings
    clock: Callable[[], float] = time.time
    timeout_s: float = 600.0
    started: float = 0.0
    cancel: threading.Event = field(default_factory=threading.Event)
    cancel_reason: str | None = None  # 'cancelled' | 'timeout' | 'shutdown'
    _last_progress: float = -1.0

    def request_cancel(self, reason: str) -> None:
        if not self.cancel.is_set():
            self.cancel_reason = reason
            self.cancel.set()

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise JobCancelled(self.cancel_reason or "cancelled")

    def sleep(self, seconds: float) -> None:
        """Interruptible sleep: raises JobCancelled as soon as the job is cancelled."""
        if self.cancel.wait(max(seconds, 0.0)):
            raise JobCancelled(self.cancel_reason or "cancelled")

    def remaining(self) -> float:
        return max(self.timeout_s - (self.clock() - self.started), 0.0)

    def progress(self, fraction: float) -> None:
        """jobs.progress = fraction (0..1); writes only on a change of at least 1 %."""
        f = min(max(float(fraction), 0.0), 1.0)
        if f < 1.0 and abs(f - self._last_progress) < 0.01:
            return
        self._last_progress = f
        with db.tx() as conn:
            conn.execute("UPDATE jobs SET progress = ? WHERE id = ?", (f, self.job_id))

    def save_params(self, **updates: Any) -> None:
        """Merge into jobs.params and commit now (survives a restart)."""
        self.params.update(updates)
        with db.tx() as conn:
            conn.execute(
                "UPDATE jobs SET params = ? WHERE id = ?", (json.dumps(self.params), self.job_id)
            )

    def project(self) -> dict:
        row = db.connect().execute(
            "SELECT * FROM projects WHERE id = ?", (self.project_id,)
        ).fetchone()
        if row is None:
            raise JobCancelled("project deleted")
        return dict(row)

    def dir(self) -> Path:
        return db.project_dir(self.project_id)


# --------------------------------------------------------------------------- errors


def classify(exc: BaseException) -> Exception:
    """Map any exception to TransientError or PermanentError (plain-language message)."""
    if isinstance(exc, (TransientError, PermanentError)):
        return exc
    if isinstance(exc, media.MediaError):
        return PermanentError(exc.user_message)
    if isinstance(exc, asr.TranscriptFailed):
        return PermanentError(MSG_ASR_FAILED)
    if isinstance(exc, asr.TranscriptTimeout):
        return TransientError(MSG_ASR)
    if isinstance(exc, asr.AssemblyAIError):
        text = str(exc)
        if "gave up after" in text or "network error" in text:
            return TransientError(MSG_BUSY)
        return PermanentError(MSG_ASR)
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
        return TransientError(MSG_BUSY)
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429 or code >= 500:
            return TransientError(MSG_BUSY)
        return PermanentError(MSG_GENERIC)
    try:
        import anthropic
    except ImportError:  # pragma: no cover - anthropic is a runtime dependency
        return PermanentError(MSG_GENERIC)
    if isinstance(exc, anthropic.APIError):
        if isinstance(exc, (anthropic.APITimeoutError, anthropic.APIConnectionError)):
            return TransientError(MSG_BUSY)
        code = getattr(exc, "status_code", None)
        if isinstance(code, int) and (code in (408, 409, 429) or code >= 500):
            return TransientError(MSG_BUSY)
    return PermanentError(MSG_GENERIC)


# --------------------------------------------------------------------------- DB helpers


def _set_project(project_id: str, **cols: Any) -> None:
    sets = ", ".join(f"{k} = ?" for k in cols)  # keys are literals from this module
    with db.tx() as conn:
        conn.execute(f"UPDATE projects SET {sets} WHERE id = ?", (*cols.values(), project_id))


def record_cost(
    project_id: str, owner: str, provider: str, units: float, usd: float, ts: float | None = None
) -> None:
    """One cost_events row. units: audio seconds (assemblyai) or total tokens (anthropic)."""
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO cost_events (ts, owner, project_id, provider, units, usd)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (time.time() if ts is None else ts, owner, project_id, provider, units, usd),
        )


def _load_captions(project_id: str) -> tuple[dict, int]:
    row = db.connect().execute(
        "SELECT doc, version FROM captions WHERE project_id = ?", (project_id,)
    ).fetchone()
    if row is None:
        raise PermanentError("The captions for this video are missing.")
    return json.loads(row["doc"]), int(row["version"])


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    os.replace(tmp, path)


def _anthropic_units(usage: Any) -> int:
    return sum(
        int(getattr(usage, n, 0) or 0)
        for n in (
            "input_tokens",
            "output_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
        )
    )


def caption_doc(blocks: list[dict]) -> dict:
    """A new caption document (no ``version``: the captions row owns it)."""
    return {
        "schema": 1,
        "speakers": [dict(DEFAULT_SPEAKER)],
        "detected_speakers": False,
        "blocks": blocks,
        "style": dict(STYLE_DEFAULT),
        "export": dict(EXPORT_DEFAULT),
    }


# --------------------------------------------------------------------------- handlers


def handle_ingest(ctx: JobContext) -> None:
    _set_project(ctx.project_id, status="ingesting", error=None)
    pdir = ctx.dir()
    src = pdir / SOURCE_NAME
    if not src.is_file():
        raise PermanentError(MSG_NO_SOURCE)
    info = media.probe(src)
    media.validate(info, ctx.settings.max_duration_s)
    _set_project(
        ctx.project_id,
        w=info.width,
        h=info.height,
        duration=info.duration,
        fps=info.fps,
        hdr=int(info.hdr),
    )
    ctx.progress(0.05)
    media.make_proxy(src, pdir / PROXY_NAME, pdir / POSTER_NAME, info)
    ctx.progress(0.7)
    audio = pdir / AUDIO_NAME
    if info.has_audio:
        media.extract_audio(src, audio)
        ctx.progress(0.85)
    _write_json(pdir / PEAKS_NAME, media.peaks(audio if info.has_audio else src))
    ctx.progress(1.0)
    ctx.check_cancel()
    enqueue(ctx.project_id, "transcribe")


# Provider factories: the one place FAKE_PROVIDERS swaps in offline fakes (tests patch these).
def make_asr(settings: Settings, sleep: Callable[[float], None]) -> Any:
    """AssemblyAI client for a job."""
    if settings.fake_providers:
        return fakes.FakeAssemblyAI()
    return asr.AssemblyAI(settings.assemblyai_api_key, sleep=sleep)


def make_claude(settings: Settings) -> Any:
    """Anthropic client for app.translate calls; None = translate builds the real SDK one."""
    return fakes.FakeAnthropic() if settings.fake_providers else None


def _store_captions(ctx: JobContext, doc: dict) -> None:
    text = json.dumps(doc, separators=(",", ":"))
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO captions (project_id, version, doc, auto_doc, updated_at)"
            " VALUES (?, 1, ?, ?, ?) ON CONFLICT(project_id) DO NOTHING",
            (ctx.project_id, text, text, time.time()),
        )


def handle_transcribe(ctx: JobContext) -> None:
    project = ctx.project()
    _set_project(ctx.project_id, status="transcribing")
    audio = ctx.dir() / AUDIO_NAME
    if not audio.is_file():  # silent video: nothing to transcribe or translate
        _store_captions(ctx, caption_doc([]))
        _set_project(ctx.project_id, status="ready", error=None)
        return
    client = make_asr(ctx.settings, ctx.sleep)
    try:
        tid = ctx.params.get("transcript_id")
        if not tid:
            url = client.upload(audio)
            ctx.progress(0.2)
            ctx.check_cancel()
            tid = client.create(url)
            ctx.save_params(transcript_id=tid)  # before polling: a restart resumes, not re-pays
        ctx.progress(0.3)
        t = client.wait(tid, timeout=max(ctx.remaining() - 5.0, 30.0))
        ctx.progress(0.8)
        blocks, _speakers = asr.blocks_from_words(asr.words_from_transcript(t))
        _store_captions(ctx, caption_doc(blocks))
        if not ctx.params.get("billed"):
            seconds = float(t.get("audio_duration") or project.get("duration") or 0)
            record_cost(
                ctx.project_id,
                project["owner"],
                "assemblyai",
                seconds,
                asr.transcription_cost_usd(seconds, ctx.settings.assemblyai_usd_per_hour),
            )
            ctx.save_params(billed=True)
        try:
            client.delete(tid)
        except Exception:  # noqa: BLE001 - best effort; AssemblyAI expires it anyway
            log.warning("job %s: could not delete transcript %s", ctx.job_id, tid)
    finally:
        client.close()
    ctx.progress(1.0)
    ctx.check_cancel()
    enqueue(ctx.project_id, "translate")


def _merge_blocks(current: list[dict], machine: list[dict], keys: tuple[str, ...]) -> list[dict]:
    """Fill only empty ``keys`` of the user's blocks from the machine blocks (same id)."""
    by_id = {b.get("id"): b for b in machine}
    out = []
    for b in current:
        m = by_id.get(b.get("id"))
        if m is not None:
            b = dict(b)
            for k in keys:
                if not (b.get(k) or "").strip() and (m.get(k) or "").strip():
                    b[k] = m[k]
        out.append(b)
    return out


def _save_translation(ctx: JobContext, blocks: list[dict]) -> None:
    """Store translated blocks: replace the doc if the user hasn't edited it (version 1),
    else only fill empty en/it lines. auto_doc (the "reset" target) gets the full result."""
    with db.tx() as conn:
        row = conn.execute(
            "SELECT doc, auto_doc, version FROM captions WHERE project_id = ?", (ctx.project_id,)
        ).fetchone()
        if row is None:
            raise JobCancelled("captions deleted")
        doc, auto = json.loads(row["doc"]), json.loads(row["auto_doc"])
        if int(row["version"]) == 1:
            doc["blocks"] = blocks
        else:
            doc["blocks"] = _merge_blocks(doc.get("blocks") or [], blocks, ("en", "it"))
        auto["blocks"] = blocks
        conn.execute(
            "UPDATE captions SET doc = ?, auto_doc = ?, version = version + 1, updated_at = ?"
            " WHERE project_id = ?",
            (json.dumps(doc), json.dumps(auto), time.time(), ctx.project_id),
        )


def _record_anthropic(ctx: JobContext, owner: str, usage: Any) -> None:
    usd = tr.cost_usd(usage, usage.model, ctx.settings.claude_prices)
    record_cost(ctx.project_id, owner, "anthropic", _anthropic_units(usage), usd)


def handle_translate(ctx: JobContext) -> None:
    project = ctx.project()
    _set_project(ctx.project_id, status="translating")
    doc, _version = _load_captions(ctx.project_id)
    ctx.progress(0.1)
    blocks, usage = tr.translate_blocks(
        doc.get("blocks") or [], ctx.settings.claude_model, client=make_claude(ctx.settings)
    )
    _record_anthropic(ctx, project["owner"], usage)
    ctx.progress(0.9)
    ctx.check_cancel()
    _save_translation(ctx, blocks)
    _set_project(ctx.project_id, status="ready", error=None)


def handle_corrections(ctx: JobContext) -> None:
    """params: {"block_ids"?: [...], "full"?: bool}. Only blocks whose ``it`` the user hasn't
    changed while the job ran are updated."""
    project = ctx.project()
    fn = getattr(tr, "corrections", None)
    if fn is None:  # TODO: drop once app.translate.corrections is guaranteed
        raise PermanentError("Corrections are not implemented yet.")
    doc, _version = _load_captions(ctx.project_id)
    blocks = doc.get("blocks") or []
    wanted = ctx.params.get("block_ids")
    if wanted:
        ids = {str(i) for i in wanted}
        blocks = [b for b in blocks if str(b.get("id")) in ids]
    before = {b.get("id"): b.get("it") for b in blocks}
    ctx.progress(0.1)
    fixed, usage = fn(
        blocks,
        ctx.settings.claude_model,
        full=bool(ctx.params.get("full")),
        client=make_claude(ctx.settings),
    )
    _record_anthropic(ctx, project["owner"], usage)
    ctx.progress(0.9)
    ctx.check_cancel()
    by_id = {b.get("id"): b for b in fixed}
    with db.tx() as conn:
        row = conn.execute(
            "SELECT doc FROM captions WHERE project_id = ?", (ctx.project_id,)
        ).fetchone()
        if row is None:
            raise JobCancelled("captions deleted")
        cur = json.loads(row["doc"])
        out = []
        for b in cur.get("blocks") or []:
            bid = b.get("id")
            m = by_id.get(bid)
            if m is not None and bid in before and b.get("it") == before[bid]:
                b = {**b, "it": m.get("it", b.get("it"))}
                if not (b.get("en") or "").strip():
                    b["en"] = m.get("en", "")
            out.append(b)
        cur["blocks"] = out
        conn.execute(
            "UPDATE captions SET doc = ?, version = version + 1, updated_at = ?"
            " WHERE project_id = ?",
            (json.dumps(cur), time.time(), ctx.project_id),
        )


def handle_render(ctx: JobContext) -> None:
    from app.render import run_render  # lazy: written separately, heavier imports

    rid = ctx.params.get("render_id")
    if not rid:
        raise PermanentError(MSG_GENERIC)
    with db.tx() as conn:
        conn.execute("UPDATE renders SET state = 'rendering', error = NULL WHERE id = ?", (rid,))
    run_render(ctx.project_id, str(rid), ctx.cancel, ctx.progress)
    ctx.check_cancel()
    with db.tx() as conn:
        conn.execute(
            "UPDATE renders SET state = 'done' WHERE id = ? AND state = 'rendering'", (rid,)
        )


HANDLERS: dict[str, Callable[[JobContext], None]] = {
    "ingest": handle_ingest,
    "transcribe": handle_transcribe,
    "translate": handle_translate,
    "corrections": handle_corrections,
    "render": handle_render,
}


def _on_failed(kind: str, project_id: str, params: dict, message: str) -> None:
    """Reflect a job's final failure on its project / render."""
    if kind in ("ingest", "transcribe"):
        _set_project(project_id, status="failed", error=message)
    elif kind == "translate":  # captions are usable untranslated: ready + retry banner
        _set_project(project_id, status="ready", error=TRANSLATE_FAILED)
    elif kind == "corrections":
        _set_project(project_id, error=CORRECTIONS_FAILED)
    elif kind == "render" and params.get("render_id"):
        with db.tx() as conn:
            conn.execute(
                "UPDATE renders SET state = 'failed', error = ? WHERE id = ?",
                (message, str(params["render_id"])),
            )


def _params(raw: Any) -> dict:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


# --------------------------------------------------------------------------- runner


class Runner:
    """Worker threads (one per lane slot) plus a heartbeat thread."""

    def __init__(
        self,
        settings: Settings,
        *,
        handlers: dict[str, Callable[[JobContext], None]] | None = None,
        clock: Callable[[], float] = time.time,
        lanes: dict[str, int] | None = None,
        heartbeat_s: float = HEARTBEAT_S,
        poll_s: float = POLL_S,
        timeouts: dict[str, float] | None = None,
        retry_delays: tuple[float, ...] = RETRY_DELAYS_S,
    ):
        self.settings = settings
        self.handlers = handlers if handlers is not None else HANDLERS
        self.clock = clock
        self.lanes = dict(lanes or LANES)
        self.heartbeat_s = heartbeat_s
        self.poll_s = poll_s
        self.timeouts = {**TIMEOUTS_S, **(timeouts or {})}
        self.retry_delays = tuple(retry_delays)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._running: dict[int, JobContext] = {}

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._threads:
            return
        self.requeue_running()
        self._stop.clear()
        for lane, n in self.lanes.items():
            for i in range(n):
                t = threading.Thread(
                    target=self._worker, args=(lane,), name=f"jobs-{lane}-{i}", daemon=True
                )
                t.start()
                self._threads.append(t)
        hb = threading.Thread(target=self._heartbeat_loop, name="jobs-heartbeat", daemon=True)
        hb.start()
        self._threads.append(hb)

    def stop(self, timeout: float = 10.0) -> None:
        """Stop the threads; interrupted jobs go back to 'queued'."""
        self._stop.set()
        with self._lock:
            ctxs = list(self._running.values())
        for ctx in ctxs:
            ctx.request_cancel("shutdown")
        wake()
        deadline = time.monotonic() + timeout
        for t in self._threads:
            t.join(max(deadline - time.monotonic(), 0.0))
        self._threads = []

    def requeue_running(self) -> int:
        """Boot recovery: rows left 'running' by a restart go back to 'queued'. A job already
        claimed more often than the retry budget allows fails instead (crash loop)."""
        limit = len(self.retry_delays) + 1
        with db.tx() as conn:
            stuck = conn.execute(
                "SELECT id, project_id, kind, params FROM jobs"
                " WHERE state = 'running' AND attempts > ?",
                (limit,),
            ).fetchall()
            conn.execute(
                "UPDATE jobs SET state = 'failed', error = ?"
                " WHERE state = 'running' AND attempts > ?",
                (MSG_INTERRUPTED, limit),
            )
            n = conn.execute(
                "UPDATE jobs SET state = 'queued', run_after = 0, heartbeat_at = NULL"
                " WHERE state = 'running'"
            ).rowcount
        for r in stuck:
            self._safe_on_failed(r["kind"], r["project_id"], _params(r["params"]), MSG_INTERRUPTED)
        if n:
            log.info("requeued %d interrupted job(s)", n)
        return n

    # ---------------------------------------------------------------- claim + run
    def claim(self, lane: str = DEFAULT_LANE) -> dict | None:
        """Atomically take the oldest due queued job of ``lane`` (state -> running)."""
        now = self.clock()
        is_render = "(kind = 'render' OR lane = 'render')"
        lane_sql = is_render if lane == RENDER_LANE else f"NOT {is_render}"
        with db.tx() as conn:
            row = conn.execute(
                "UPDATE jobs SET state = 'running', attempts = attempts + 1,"
                " heartbeat_at = ?, progress = 0"
                " WHERE id = (SELECT id FROM jobs WHERE state = 'queued' AND run_after <= ?"
                f" AND {lane_sql} ORDER BY id LIMIT 1) AND state = 'queued'"
                " RETURNING *",
                (now, now),
            ).fetchone()
        return dict(row) if row else None

    def run_once(self, lane: str = DEFAULT_LANE) -> bool:
        """Claim and run one job on this thread; False if none was due."""
        job = self.claim(lane)
        if job is None:
            return False
        self._execute(job)
        return True

    def run_until_idle(self, lane: str = DEFAULT_LANE, limit: int = 100) -> int:
        """Run due jobs until none is left (tests, scripts). Returns how many ran."""
        n = 0
        while n < limit and self.run_once(lane):
            n += 1
        return n

    def _execute(self, job: dict) -> None:
        ctx = JobContext(
            job_id=int(job["id"]),
            project_id=job["project_id"],
            kind=job["kind"],
            lane=job["lane"],
            params=_params(job["params"]),
            attempt=int(job["attempts"]),
            settings=self.settings,
            clock=self.clock,
            timeout_s=self.timeouts.get(job["kind"], 600.0),
            started=self.clock(),
        )
        with self._lock:
            self._running[ctx.job_id] = ctx
        with _live_lock:
            _live[ctx.job_id] = ctx
        error: BaseException | None = None
        try:
            handler = self.handlers.get(ctx.kind)
            if handler is None:
                raise PermanentError(MSG_GENERIC)
            log.info("job %s %s: start (attempt %d)", ctx.job_id, ctx.kind, ctx.attempt)
            with media.cancel_on(ctx.cancel):
                handler(ctx)
        except Exception as exc:  # noqa: BLE001 - every failure is classified in _finish
            error = exc
        finally:
            with self._lock:
                self._running.pop(ctx.job_id, None)
            with _live_lock:
                _live.pop(ctx.job_id, None)
        try:
            self._finish(ctx, error)
        except Exception:
            log.exception("job %s: could not record its outcome", ctx.job_id)

    def _row_gone_or_cancelled(self, job_id: int) -> bool:
        row = db.connect().execute("SELECT state FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return row is None or row["state"] == "cancelled"

    def _finish(self, ctx: JobContext, error: BaseException | None) -> None:
        now = self.clock()
        reason = ctx.cancel_reason if ctx.cancel.is_set() else None
        if reason is None and error is not None and self._row_gone_or_cancelled(ctx.job_id):
            reason = "cancelled"  # deleted while running, before a heartbeat noticed
        if reason == "shutdown" and error is not None:
            with db.tx() as conn:
                conn.execute(
                    "UPDATE jobs SET state = 'queued', run_after = ?"
                    " WHERE id = ? AND state = 'running'",
                    (now, ctx.job_id),
                )
            return
        if reason == "cancelled" or (isinstance(error, JobCancelled) and reason != "timeout"):
            log.info("job %s %s: cancelled", ctx.job_id, ctx.kind)
            with db.tx() as conn:
                conn.execute(
                    "UPDATE jobs SET state = 'cancelled' WHERE id = ? AND state = 'running'",
                    (ctx.job_id,),
                )
            if ctx.kind == "render":
                self._safe_on_failed("render", ctx.project_id, ctx.params, MSG_CANCELLED)
            return
        if error is None:
            with db.tx() as conn:
                conn.execute(
                    "UPDATE jobs SET state = 'done', progress = 1, error = NULL"
                    " WHERE id = ? AND state = 'running'",
                    (ctx.job_id,),
                )
            log.info("job %s %s: done", ctx.job_id, ctx.kind)
            return
        cls = classify(error)
        if reason == "timeout" and not isinstance(cls, TransientError):
            cls = PermanentError(MSG_TIMEOUT)
        message = str(cls) or MSG_GENERIC
        if isinstance(cls, TransientError) and ctx.attempt <= len(self.retry_delays):
            delay = self.retry_delays[ctx.attempt - 1]
            log.warning(
                "job %s %s: transient error (%s), retry in %.0fs",
                ctx.job_id, ctx.kind, type(error).__name__, delay,
            )
            with db.tx() as conn:
                conn.execute(
                    "UPDATE jobs SET state = 'queued', run_after = ?, error = ?"
                    " WHERE id = ? AND state = 'running'",
                    (now + delay, message, ctx.job_id),
                )
            return
        if isinstance(error, (TransientError, PermanentError, media.MediaError)):
            log.warning(
                "job %s %s: failed (%s) %s",
                ctx.job_id, ctx.kind, type(error).__name__, getattr(error, "detail", ""),
            )
        else:
            log.error("job %s %s: failed", ctx.job_id, ctx.kind, exc_info=error)
        with db.tx() as conn:
            n = conn.execute(
                "UPDATE jobs SET state = 'failed', error = ? WHERE id = ? AND state = 'running'",
                (message, ctx.job_id),
            ).rowcount
        if n:
            self._safe_on_failed(ctx.kind, ctx.project_id, ctx.params, message)

    @staticmethod
    def _safe_on_failed(kind: str, project_id: str, params: dict, message: str) -> None:
        try:
            _on_failed(kind, project_id, params, message)
        except Exception:
            log.exception("could not record %s failure", kind)

    # ---------------------------------------------------------------- heartbeat
    def heartbeat_once(self) -> None:
        """Touch heartbeat_at; cancel jobs whose row is gone / 'cancelled' or that timed out."""
        with self._lock:
            ctxs = list(self._running.values())
        now = self.clock()
        for ctx in ctxs:
            if self._row_gone_or_cancelled(ctx.job_id):
                ctx.request_cancel("cancelled")
                continue
            if now - ctx.started > ctx.timeout_s:
                log.warning("job %s %s: timed out", ctx.job_id, ctx.kind)
                ctx.request_cancel("timeout")
            with db.tx() as conn:
                conn.execute(
                    "UPDATE jobs SET heartbeat_at = ? WHERE id = ? AND state = 'running'",
                    (now, ctx.job_id),
                )

    def _heartbeat_loop(self) -> None:
        try:
            while not self._stop.wait(self.heartbeat_s):
                try:
                    self.heartbeat_once()
                except Exception:
                    log.exception("jobs heartbeat failed")
        finally:
            db.close()

    def _worker(self, lane: str) -> None:
        try:
            while not self._stop.is_set():
                try:
                    ran = self.run_once(lane)
                except Exception:
                    log.exception("jobs worker (%s) failed", lane)
                    ran = False
                if not ran:
                    with _wake:
                        _wake.wait(self.poll_s)
        finally:
            db.close()
