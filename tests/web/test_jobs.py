"""B7: job runner — claim order, retries, failures, restart, cancel, transcribe resume, pipeline."""

import json
import threading
import time
from pathlib import Path

import pytest

from app import db, jobs, media
from app import translate as tr
from app.config import load_settings

FIXTURE = Path(__file__).parent / "fixtures" / "assemblyai_transcript.json"
T0 = 1_800_000_000.0


class Clock:
    def __init__(self, t: float = T0):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def settings(tmp_path):
    s = load_settings({"DATA_DIR": str(tmp_path / "data")})
    db.init(s.data_dir)
    yield s
    db.close()


def add_project(owner="anna") -> str:
    pid = db.new_id()
    with db.tx() as c:
        c.execute(
            "INSERT INTO projects(id, owner, status, created_at, expires_at)"
            " VALUES (?,?,'queued',?,?)",
            (pid, owner, T0, T0 + 86400),
        )
    db.project_dir(pid).mkdir(parents=True, exist_ok=True)
    return pid


def job(job_id: int) -> dict:
    return dict(db.connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())


def project(pid: str) -> dict:
    return dict(db.connect().execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())


def captions(pid: str) -> dict:
    row = db.connect().execute("SELECT * FROM captions WHERE project_id = ?", (pid,)).fetchone()
    return dict(row) if row else {}


# --------------------------------------------------------------------------- queue mechanics


def test_claim_order_and_lanes(settings):
    pid = add_project()
    clock = Clock()
    seen: list[tuple[str, int]] = []
    handlers = {k: (lambda ctx: seen.append((ctx.kind, ctx.job_id))) for k in jobs.KINDS}
    r = jobs.Runner(settings, handlers=handlers, clock=clock)
    later = jobs.enqueue(pid, "translate", run_after=T0 + 50)
    a = jobs.enqueue(pid, "ingest")
    rend = jobs.enqueue(pid, "render", {"render_id": "x"})
    with db.tx() as c:  # direct INSERT with the uploads API's lane name
        b = c.execute(
            "INSERT INTO jobs(project_id, kind, lane) VALUES (?, 'transcribe', 'cpu')", (pid,)
        ).lastrowid

    assert r.run_until_idle("default") == 2
    assert seen == [("ingest", a), ("transcribe", b)]  # oldest first; render & future skipped
    assert job(rend)["state"] == "queued" and job(later)["state"] == "queued"
    assert r.run_once("render") and seen[-1] == ("render", rend)
    clock.t = T0 + 50
    assert r.run_once("default") and seen[-1] == ("translate", later)
    assert job(a)["state"] == "done" and job(a)["progress"] == 1 and job(a)["attempts"] == 1


def test_retry_schedule_then_fail(settings):
    pid = add_project()
    clock = Clock()

    def flaky(ctx):
        raise jobs.TransientError("Service busy, try later.")

    r = jobs.Runner(settings, handlers={"ingest": flaky}, clock=clock)
    jid = jobs.enqueue(pid, "ingest")
    for attempt, delay in enumerate((10, 60, 300), start=1):
        assert r.run_once()
        j = job(jid)
        assert (j["state"], j["attempts"]) == ("queued", attempt)
        assert j["run_after"] == clock.t + delay
        clock.t += delay - 1
        assert not r.run_once()  # not due yet
        clock.t += 1
    assert r.run_once()
    j = job(jid)
    assert j["state"] == "failed" and j["attempts"] == 4
    assert j["error"] == "Service busy, try later."
    assert project(pid)["status"] == "failed"


def test_transient_mapping():
    import httpx

    req = httpx.Request("GET", "https://x")
    assert isinstance(jobs.classify(httpx.ReadTimeout("t", request=req)), jobs.TransientError)
    err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(503, request=req))
    assert isinstance(jobs.classify(err), jobs.TransientError)
    err = httpx.HTTPStatusError("x", request=req, response=httpx.Response(400, request=req))
    assert isinstance(jobs.classify(err), jobs.PermanentError)
    gave_up = jobs.asr.AssemblyAIError("get: gave up after 5 tries (HTTP 503)")
    assert isinstance(jobs.classify(gave_up), jobs.TransientError)
    assert isinstance(jobs.classify(jobs.asr.TranscriptFailed("x")), jobs.PermanentError)
    assert isinstance(jobs.classify(KeyError("x")), jobs.PermanentError)


def test_permanent_failure_message(settings):
    pid = add_project()

    def bad(ctx):
        raise media.MediaError("This file type isn’t supported. Upload an MP4, MOV, MKV or WebM video.", "detail")

    r = jobs.Runner(settings, handlers={"ingest": bad})
    jid = jobs.enqueue(pid, "ingest")
    assert r.run_once()
    j, p = job(jid), project(pid)
    assert j["state"] == "failed" and j["attempts"] == 1
    assert j["error"] == p["error"] == "This file type isn’t supported. Upload an MP4, MOV, MKV or WebM video."
    assert p["status"] == "failed"

    def boom(ctx):
        raise RuntimeError("secret internals")

    r = jobs.Runner(settings, handlers={"ingest": boom})
    jid = jobs.enqueue(pid, "ingest")
    r.run_once()
    assert job(jid)["error"] == jobs.MSG_GENERIC  # never leaks the exception text


def test_restart_requeues_running(settings):
    pid = add_project()
    jid = jobs.enqueue(pid, "transcribe")
    with db.tx() as c:
        c.execute(
            "UPDATE jobs SET state='running', attempts=1, heartbeat_at=? WHERE id=?", (T0, jid)
        )
        loop = c.execute(
            "INSERT INTO jobs(project_id, kind, state, attempts) VALUES (?,'ingest','running',9)",
            (pid,),
        ).lastrowid
    r = jobs.Runner(settings, handlers={"transcribe": lambda ctx: None})
    assert r.requeue_running() == 1
    assert job(jid)["state"] == "queued" and job(jid)["heartbeat_at"] is None
    assert job(loop)["state"] == "failed"  # crash loop is not retried forever
    assert r.run_once() and job(jid)["state"] == "done"


def test_runner_threads_start_stop(settings):
    pid = add_project()
    done = threading.Event()
    r = jobs.Runner(settings, handlers={"ingest": lambda ctx: done.set()}, poll_s=0.05)
    r.start()
    try:
        jobs.enqueue(pid, "ingest")
        assert done.wait(5)
    finally:
        r.stop()


# --------------------------------------------------------------------------- cancel / timeout


def _run_in_thread(r: jobs.Runner) -> threading.Thread:
    t = threading.Thread(target=lambda: (r.run_once(), db.close()), daemon=True)
    t.start()
    return t


def _wait_running(r: jobs.Runner, jid: int) -> None:
    for _ in range(200):
        if jid in r._running:
            return
        time.sleep(0.02)
    raise AssertionError("job did not start")


@pytest.mark.parametrize("how", ["state", "delete_rows", "cancel_project"])
def test_cancel_kills_subprocess(settings, how):
    pid = add_project()
    started = threading.Event()
    caught: list[BaseException] = []

    def sleepy(ctx):
        started.set()
        try:
            media.run(["sleep", "30"], timeout=60)
        except BaseException as e:
            caught.append(e)
            raise

    r = jobs.Runner(settings, handlers={"ingest": sleepy})
    jid = jobs.enqueue(pid, "ingest")
    t0 = time.monotonic()
    t = _run_in_thread(r)
    assert started.wait(5)
    _wait_running(r, jid)
    if how == "state":
        with db.tx() as c:
            c.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (jid,))
        r.heartbeat_once()
    elif how == "delete_rows":
        with db.tx() as c:
            c.execute("DELETE FROM projects WHERE id=?", (pid,))  # cascades to jobs
        r.heartbeat_once()
    else:
        assert jobs.cancel_project(pid) == 1
    t.join(10)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 10
    assert caught and isinstance(caught[0], media.Cancelled)
    if how != "delete_rows":
        assert job(jid)["state"] == "cancelled"
        assert project(pid)["status"] == "queued"  # not marked failed


def test_timeout_fails_with_message(settings):
    pid = add_project()
    clock = Clock()

    def sleepy(ctx):
        media.run(["sleep", "30"], timeout=60)

    r = jobs.Runner(settings, handlers={"ingest": sleepy}, clock=clock)
    jid = jobs.enqueue(pid, "ingest")
    t = _run_in_thread(r)
    _wait_running(r, jid)
    clock.t += 121
    r.heartbeat_once()
    t.join(10)
    assert job(jid)["state"] == "failed"
    assert job(jid)["error"] == project(pid)["error"] == jobs.MSG_TIMEOUT


# --------------------------------------------------------------------------- real handlers


class FakeASR:
    def __init__(self, transcript: dict):
        self.transcript = transcript
        self.calls: list[str] = []

    def upload(self, path):
        self.calls.append("upload")
        return "https://cdn/upload"

    def create(self, url):
        self.calls.append("create")
        return "tid-123"

    def wait(self, tid, timeout=600.0):
        self.calls.append(f"wait:{tid}")
        return self.transcript

    def delete(self, tid):
        self.calls.append(f"delete:{tid}")

    def close(self):
        pass


def fake_translate(blocks, model, client=None):
    out = [dict(b) for b in blocks]
    for b in out:
        if b["lang"] == "it" and not b.get("en"):
            b["en"] = "EN:" + b["it"]
        elif b["lang"] == "en" and not b.get("it"):
            b["it"] = "IT:" + b["en"]
    usage = tr.Usage(model=model, input_tokens=1000, output_tokens=500, requests=1)
    return out, usage


@pytest.fixture
def transcript():
    return json.loads(FIXTURE.read_text())


def _fake_media(monkeypatch):
    info = media.MediaInfo(
        format_name="mov,mp4,m4a,3gp,3g2,mj2", duration=12.5, has_video=True, width=1080,
        height=1920, rotation=0, fps=30.0, codec="h264", pix_fmt="yuv420p",
        color_transfer="bt709", color_primaries="bt709", hdr=False, has_audio=True,
    )
    monkeypatch.setattr(media, "probe", lambda src: info)
    monkeypatch.setattr(
        media, "make_proxy",
        lambda src, dst, poster, info=None: (Path(dst).write_bytes(b"p"),
                                             Path(poster).write_bytes(b"j")),
    )
    monkeypatch.setattr(media, "extract_audio", lambda src, dst: Path(dst).write_bytes(b"a"))
    monkeypatch.setattr(media, "peaks", lambda src: {"rate": 50, "peaks": [1, 2]})


def test_pipeline_end_to_end(settings, monkeypatch, transcript):
    pid = add_project()
    (db.project_dir(pid) / "source").write_bytes(b"video")
    _fake_media(monkeypatch)
    fake = FakeASR(transcript)
    monkeypatch.setattr(jobs, "make_asr", lambda s, sleep: fake)
    monkeypatch.setattr(tr, "translate_blocks", fake_translate)

    r = jobs.Runner(settings)
    jobs.enqueue(pid, "ingest", lane="cpu")
    assert r.run_until_idle() == 3
    kinds = [
        (x["kind"], x["state"])
        for x in db.connect().execute("SELECT kind, state FROM jobs ORDER BY id")
    ]
    assert kinds == [("ingest", "done"), ("transcribe", "done"), ("translate", "done")]
    p = project(pid)
    assert (p["status"], p["error"]) == ("ready", None)
    assert (p["w"], p["h"], p["duration"], p["fps"], p["hdr"]) == (1080, 1920, 12.5, 30.0, 0)
    pdir = db.project_dir(pid)
    for name in ("proxy.mp4", "poster.jpg", "audio.m4a", "peaks.json"):
        assert (pdir / name).is_file()
    assert fake.calls == ["upload", "create", "wait:tid-123", "delete:tid-123"]

    cap = captions(pid)
    assert cap["version"] == 2
    doc = json.loads(cap["doc"])
    assert doc["speakers"] == [{"id": "A", "name": "Speaker 1", "color": "#142D78"}]
    assert doc["detected_speakers"] is False and "version" not in doc
    assert doc["style"] == {"size": 1.0, "position": "bottom", "y": None}
    assert doc["export"]["captions"] == "both"
    assert doc["blocks"] and all(b["en"] and b["it"] for b in doc["blocks"])
    assert json.loads(cap["auto_doc"])["blocks"] == doc["blocks"]

    costs = {
        row["provider"]: dict(row)
        for row in db.connect().execute("SELECT * FROM cost_events WHERE project_id = ?", (pid,))
    }
    assert set(costs) == {"assemblyai", "anthropic"}
    secs = float(transcript["audio_duration"])
    assert costs["assemblyai"]["units"] == secs
    assert costs["assemblyai"]["usd"] == pytest.approx(secs / 3600 * 0.23, abs=1e-6)
    assert costs["anthropic"]["units"] == 1500
    assert costs["anthropic"]["usd"] == pytest.approx((1000 * 2 + 500 * 10) / 1e6)
    assert costs["anthropic"]["owner"] == "anna"
    ingest = db.connect().execute("SELECT params FROM jobs WHERE kind='transcribe'").fetchone()
    assert json.loads(ingest["params"])["transcript_id"] == "tid-123"


def test_transcribe_resumes_with_stored_id(settings, monkeypatch, transcript):
    pid = add_project()
    (db.project_dir(pid) / "audio.m4a").write_bytes(b"a")
    fake = FakeASR(transcript)
    monkeypatch.setattr(jobs, "make_asr", lambda s, sleep: fake)
    jid = jobs.enqueue(pid, "transcribe", {"transcript_id": "tid-old"})
    with db.tx() as c:  # as if the server died mid-poll
        c.execute("UPDATE jobs SET state='running', attempts=1 WHERE id=?", (jid,))
    r = jobs.Runner(settings)
    r.requeue_running()
    assert r.run_once()
    assert fake.calls == ["wait:tid-old", "delete:tid-old"]  # no upload/create: no double bill
    assert job(jid)["state"] == "done"
    assert captions(pid)["version"] == 1
    assert db.connect().execute("SELECT count(*) FROM jobs WHERE kind='translate'").fetchone()[0]


def test_transcribe_stores_id_before_polling(settings, monkeypatch, transcript):
    pid = add_project()
    (db.project_dir(pid) / "audio.m4a").write_bytes(b"a")
    fake = FakeASR(transcript)
    seen = {}

    def wait(tid, timeout=600.0):
        seen["params"] = json.loads(job(jid)["params"])
        raise jobs.asr.TranscriptTimeout("not done")

    fake.wait = wait
    monkeypatch.setattr(jobs, "make_asr", lambda s, sleep: fake)
    jid = jobs.enqueue(pid, "transcribe")
    r = jobs.Runner(settings)
    assert r.run_once()
    assert seen["params"]["transcript_id"] == "tid-123"
    assert job(jid)["state"] == "queued"  # transient: retried later, id kept
    assert json.loads(job(jid)["params"])["transcript_id"] == "tid-123"


def _seed_captions(pid: str, blocks: list[dict], version: int = 1) -> None:
    doc = json.dumps(jobs.caption_doc(blocks))
    with db.tx() as c:
        c.execute(
            "INSERT INTO captions(project_id, version, doc, auto_doc, updated_at)"
            " VALUES (?,?,?,?,?)",
            (pid, version, doc, doc, T0),
        )


BLOCKS = [
    {"id": "b1", "start": 0.0, "end": 1.0, "speaker": "A", "lang": "it", "it": "ciao", "en": ""},
    {"id": "b2", "start": 1.0, "end": 2.0, "speaker": "A", "lang": "en", "it": "", "en": "hi"},
]


def test_translation_failure_marks_ready(settings, monkeypatch):
    pid = add_project()
    _seed_captions(pid, BLOCKS)

    def broken(blocks, model, client=None):
        raise ValueError("bad reply")

    monkeypatch.setattr(tr, "translate_blocks", broken)
    jid = jobs.enqueue(pid, "translate")
    assert jobs.Runner(settings).run_once()
    p = project(pid)
    assert (p["status"], p["error"]) == ("ready", "translate_failed")
    assert job(jid)["state"] == "failed"
    assert captions(pid)["version"] == 1


def test_translate_after_user_edit_merges_empty_fields(settings, monkeypatch):
    pid = add_project()
    edited = [dict(BLOCKS[0], it="ciao a tutti"), dict(BLOCKS[1], it="salve (mine)")]
    _seed_captions(pid, edited, version=3)
    monkeypatch.setattr(tr, "translate_blocks", fake_translate)
    jobs.enqueue(pid, "translate")
    assert jobs.Runner(settings).run_once()
    cap = captions(pid)
    assert cap["version"] == 4
    blocks = {b["id"]: b for b in json.loads(cap["doc"])["blocks"]}
    assert blocks["b1"]["en"] == "EN:ciao a tutti"
    assert blocks["b2"]["it"] == "salve (mine)"  # user's line kept
    assert project(pid)["status"] == "ready"


def test_corrections_updates_selected_blocks(settings, monkeypatch):
    pid = add_project()
    _seed_captions(pid, [dict(BLOCKS[0], en="hello"), dict(BLOCKS[1])], version=2)
    got = {}

    def fake_corr(blocks, model, full=False, client=None):
        got["ids"], got["full"] = [b["id"] for b in blocks], full
        out = [dict(b, it="{+C}iao") for b in blocks]
        return out, tr.Usage(model=model, input_tokens=10, output_tokens=5)

    monkeypatch.setattr(tr, "corrections", fake_corr)
    jobs.enqueue(pid, "corrections", {"block_ids": ["b1"], "full": True})
    assert jobs.Runner(settings).run_once()
    assert got == {"ids": ["b1"], "full": True}
    cap = captions(pid)
    blocks = {b["id"]: b for b in json.loads(cap["doc"])["blocks"]}
    assert blocks["b1"]["it"] == "{+C}iao" and blocks["b2"]["it"] == ""
    assert cap["version"] == 3


def test_render_sets_states(settings, monkeypatch):
    import sys
    import types

    pid = add_project()
    with db.tx() as c:
        c.execute(
            "INSERT INTO renders(id, project_id, settings_hash, doc_version) VALUES ('r1',?,'h',1)",
            (pid,),
        )
    seen = {}

    def run_render(project_id, render_id, cancel, progress):
        seen["state"] = db.connect().execute(
            "SELECT state FROM renders WHERE id='r1'"
        ).fetchone()[0]
        progress(0.5)
        raise media.MediaError("Rendering failed.", "x")

    monkeypatch.setitem(sys.modules, "app.render", types.SimpleNamespace(run_render=run_render))
    jid = jobs.enqueue(pid, "render", {"render_id": "r1"})
    assert job(jid)["lane"] == "render"
    assert jobs.Runner(settings).run_once("render")
    assert seen["state"] == "rendering"
    row = db.connect().execute("SELECT state, error FROM renders WHERE id='r1'").fetchone()
    assert tuple(row) == ("failed", "Rendering failed.")
    assert project(pid)["status"] == "queued"  # a failed render doesn't fail the project
