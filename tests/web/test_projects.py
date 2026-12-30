"""B5: chunked uploads, project listing/status, media files, delete."""

import contextlib
import dataclasses
import json

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app import db, jobs
from app.api import projects
from app.config import load_settings
from app.main import create_app

PASSWORD = "correct horse"
HASH = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(PASSWORD)
XREQ = {"X-Req": "1"}
CHUNK = 16


def make_app(tmp_path, chunk=CHUNK, **env_extra):
    env = {
        "DATA_DIR": str(tmp_path / "data"),
        "WEB_DIST": str(tmp_path / "nodist"),
        "APP_PASSWORD_HASH": HASH,
        "SESSION_SECRET": "s" * 48,
    }
    env.update(env_extra)
    settings = dataclasses.replace(load_settings(env), upload_chunk_bytes=chunk)
    return create_app(settings)


@contextlib.contextmanager
def signed_in(app, name="Robin"):
    with TestClient(app, base_url="https://testserver") as c:
        c.app.state.jobs.stop()  # API tests check queued rows; the runner is tested elsewhere
        r = c.post("/api/login", json={"password": PASSWORD}, headers=XREQ)
        assert r.status_code == 204
        assert c.put("/api/me", json={"name": name}, headers=XREQ).status_code == 200
        yield c


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    with signed_in(app) as c:
        yield c


def start(client, size, type_="video/mp4"):
    r = client.post("/api/uploads", json={"size": size, "type": type_}, headers=XREQ)
    assert r.status_code == 201, r.text
    return r.json()


def put(client, uid, n, data):
    return client.put(f"/api/uploads/{uid}/chunks/{n}", content=data, headers=XREQ)


def complete(client, uid):
    return client.post(f"/api/uploads/{uid}/complete", headers=XREQ)


def chunks_of(data):
    return [data[i : i + CHUNK] for i in range(0, len(data), CHUNK)]


DATA = bytes(range(256))[:50]  # 4 chunks: 16, 16, 16, 2


def upload_all(client, data=DATA):
    up = start(client, len(data))
    for n, c in enumerate(chunks_of(data)):
        assert put(client, up["upload_id"], n, c).status_code == 204
    assert complete(client, up["upload_id"]).status_code == 200
    return up


def test_create_upload_shape_and_rows(client):
    up = start(client, len(DATA))
    assert up["chunk_size"] == CHUNK
    assert db.is_valid_id(up["upload_id"]) and db.is_valid_id(up["project_id"])
    proj = db.connect().execute(
        "SELECT * FROM projects WHERE id = ?", (up["project_id"],)
    ).fetchone()
    assert proj["status"] == "uploading" and proj["owner"] == "robin"
    assert 168 * 3600 - 5 < proj["expires_at"] - proj["created_at"] <= 168 * 3600
    part = db.project_dir(up["project_id"]) / "source.part"
    assert part.stat().st_size == len(DATA)
    st = client.get(f"/api/uploads/{up['upload_id']}").json()
    assert st["n_chunks"] == 4 and st["received"] == []


def test_create_upload_rejects(tmp_path, client, monkeypatch):
    r = client.post("/api/uploads", json={"size": 10, "type": "text/html"}, headers=XREQ)
    assert r.status_code == 415
    r = client.post(
        "/api/uploads", json={"size": 501 * 1024 * 1024, "type": "video/mp4"}, headers=XREQ
    )
    assert r.status_code == 413
    r = client.post("/api/uploads", json={"size": 0, "type": "video/mp4"}, headers=XREQ)
    assert r.status_code == 422
    monkeypatch.setattr(projects, "_disk_free", lambda path: 100)
    r = client.post("/api/uploads", json={"size": 10, "type": "video/mp4"}, headers=XREQ)
    assert r.status_code == 507
    assert db.connect().execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0


def test_requires_name_and_csrf(app):
    c = TestClient(app, base_url="https://testserver")
    with c:
        r = c.post("/api/uploads", json={"size": 10, "type": "video/mp4"}, headers=XREQ)
        assert r.status_code == 401
    with signed_in(app) as c2:
        r = c2.post("/api/uploads", json={"size": 10, "type": "video/mp4"})
        assert r.status_code == 403


def test_out_of_order_and_duplicate_chunks(client):
    up = start(client, len(DATA))
    uid = up["upload_id"]
    parts = chunks_of(DATA)
    for n in (3, 1, 1, 0, 3):
        assert put(client, uid, n, parts[n]).status_code == 204
    # resume listing
    st = client.get(f"/api/uploads/{uid}").json()
    assert st["received"] == [0, 1, 3]
    assert put(client, uid, 2, parts[2]).status_code == 204
    r = complete(client, uid)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    src = db.project_dir(up["project_id"]) / "source"
    assert src.read_bytes() == DATA
    assert not (db.project_dir(up["project_id"]) / "source.part").exists()


def test_oversize_chunk_413(client):
    up = start(client, len(DATA))
    r = put(client, up["upload_id"], 0, b"x" * (CHUNK + 1))
    assert r.status_code == 413
    assert r.json() == {"error": "chunk_too_large"}

    def gen():  # no Content-Length: counted while streaming
        yield b"x" * CHUNK
        yield b"x"

    r = client.put(f"/api/uploads/{up['upload_id']}/chunks/0", content=gen(), headers=XREQ)
    assert r.status_code == 413
    assert client.get(f"/api/uploads/{up['upload_id']}").json()["received"] == []


def test_wrong_chunk_sizes(client):
    up = start(client, len(DATA))
    uid = up["upload_id"]
    assert put(client, uid, 3, b"abc").status_code == 400  # last must be exactly 2 bytes
    assert put(client, uid, 3, b"a").status_code == 400
    assert put(client, uid, 0, b"short").status_code == 400  # non-last must be full
    assert put(client, uid, 4, b"ab").status_code == 400  # index out of range
    assert put(client, uid, 3, b"ab").status_code == 204
    assert client.get(f"/api/uploads/{uid}").json()["received"] == [3]


def test_complete_missing_chunk_409(client):
    up = start(client, len(DATA))
    parts = chunks_of(DATA)
    for n in (0, 1, 3):
        put(client, up["upload_id"], n, parts[n])
    r = complete(client, up["upload_id"])
    assert r.status_code == 409
    assert r.json() == {"error": "missing_chunks", "missing": [2]}
    proj = client.get(f"/api/projects/{up['project_id']}").json()
    assert proj["status"] == "uploading"
    assert proj["upload"]["upload_id"] == up["upload_id"]


def test_complete_queues_ingest_job(client):
    up = upload_all(client)
    conn = db.connect()
    jobs = conn.execute(
        "SELECT kind, state FROM jobs WHERE project_id = ?", (up["project_id"],)
    ).fetchall()
    assert [tuple(j) for j in jobs] == [("ingest", "queued")]
    assert conn.execute("SELECT COUNT(*) FROM uploads").fetchone()[0] == 0
    assert client.get(f"/api/uploads/{up['upload_id']}").status_code == 404
    assert complete(client, up["upload_id"]).status_code == 404
    proj = client.get(f"/api/projects/{up['project_id']}").json()
    assert proj["status"] == "queued"
    assert proj["job"]["kind"] == "ingest" and proj["job"]["state"] == "queued"
    assert proj["renders"] == [] and proj["upload"] is None


def test_list_projects_newest_first(client):
    a = upload_all(client)
    b = start(client, 5)
    (db.project_dir(a["project_id"]) / "poster.jpg").write_bytes(b"\xff\xd8jpg")
    items = client.get("/api/projects").json()["projects"]
    assert [p["id"] for p in items] == [b["project_id"], a["project_id"]]
    assert items[1]["thumbnail"] == f"/api/projects/{a['project_id']}/poster.jpg"
    assert items[0]["thumbnail"] is None
    assert set(items[0]) == {
        "id", "title", "status", "error", "retryable", "created_at", "expires_at",
        "duration", "thumbnail",
    }


def test_ownership_404(app, client):
    up = start(client, len(DATA))
    pid, uid = up["project_id"], up["upload_id"]
    (db.project_dir(pid) / "poster.jpg").write_bytes(b"jpg")
    with signed_in(app, "Mallory") as other:
        assert other.get("/api/projects").json()["projects"] == []
        assert other.get(f"/api/projects/{pid}").status_code == 404
        assert other.get(f"/api/projects/{pid}/poster.jpg").status_code == 404
        assert other.delete(f"/api/projects/{pid}", headers=XREQ).status_code == 404
        assert other.get(f"/api/uploads/{uid}").status_code == 404
        assert put(other, uid, 0, DATA[:CHUNK]).status_code == 404
        assert complete(other, uid).status_code == 404
    # same name, different case = same owner
    with signed_in(app, "ROBIN") as same:
        assert same.get(f"/api/projects/{pid}").status_code == 200
    assert client.get("/api/projects/not-a-valid-id").status_code == 404
    assert client.get("/api/projects/" + "A" * 22).status_code == 404


def test_media_range_206(client):
    up = start(client, 5)
    pdir = db.project_dir(up["project_id"])
    pid = up["project_id"]
    assert client.get(f"/api/projects/{pid}/proxy.mp4").status_code == 404
    body = bytes(range(200))
    (pdir / "proxy.mp4").write_bytes(body)
    (pdir / "peaks.json").write_text('{"peaks":[]}')
    r = client.get(f"/api/projects/{pid}/proxy.mp4", headers={"Range": "bytes=10-19"})
    assert r.status_code == 206
    assert r.content == body[10:20]
    assert r.headers["content-range"] == "bytes 10-19/200"
    assert r.headers["content-type"] == "video/mp4"
    full = client.get(f"/api/projects/{pid}/proxy.mp4")
    assert full.status_code == 200 and full.content == body
    assert full.headers["accept-ranges"] == "bytes"
    peaks = client.get(f"/api/projects/{pid}/peaks.json")
    assert peaks.json() == {"peaks": []}
    assert peaks.headers["content-type"].startswith("application/json")


def test_project_etag_304(client):
    up = start(client, len(DATA))
    pid = up["project_id"]
    r = client.get(f"/api/projects/{pid}")
    etag = r.headers["etag"]
    r2 = client.get(f"/api/projects/{pid}", headers={"If-None-Match": etag})
    assert r2.status_code == 304 and r2.content == b""
    for n, c in enumerate(chunks_of(DATA)):
        put(client, up["upload_id"], n, c)
    complete(client, up["upload_id"])
    r3 = client.get(f"/api/projects/{pid}", headers={"If-None-Match": etag})
    assert r3.status_code == 200 and r3.headers["etag"] != etag


def test_delete_removes_rows_and_dir(client):
    up = upload_all(client)
    pid = up["project_id"]
    pdir = db.project_dir(pid)
    assert pdir.is_dir()
    assert client.delete(f"/api/projects/{pid}", headers=XREQ).status_code == 204
    assert not pdir.exists()
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert client.get(f"/api/projects/{pid}").status_code == 404
    assert client.delete(f"/api/projects/{pid}", headers=XREQ).status_code == 404


def test_upload_refused_at_budget_cap(client, monkeypatch):
    from app import costs

    monkeypatch.setattr(costs, "hosting_usd", lambda settings, now=None: 10_000.0)
    r = client.post("/api/uploads", json={"size": 100, "type": "video/mp4"}, headers=XREQ)
    assert r.status_code == 402
    assert r.json() == {"error": "budget_reached"}
    assert db.connect().execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0


# --- title + retry ----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("Holiday in Rome.MOV", "Holiday in Rome"),
        ("../../etc/pass\x00wd.mp4", ".. .. etc pass wd"),
        ("a\tb\nc.tar.gz", "a b c.tar"),
        ("no extension", "no extension"),
        (".hidden", ".hidden"),
        ("x" * 200 + ".mp4", "x" * 80),
        (None, ""),
    ],
)
def test_upload_name_becomes_title(client, name, title):
    assert projects.clean_title(name) == title
    body = {"size": 10, "type": "video/mp4", **({"name": name} if name is not None else {})}
    r = client.post("/api/uploads", json=body, headers=XREQ)
    assert r.status_code == 201
    pid = r.json()["project_id"]
    assert client.get(f"/api/projects/{pid}").json()["title"] == title
    listed = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    assert listed[pid]["title"] == title


def _failed(client, kind, error, status="failed", params=None, duration=10.0):
    pid = upload_all(client)["project_id"]
    with db.tx() as conn:
        conn.execute("DELETE FROM jobs WHERE project_id = ?", (pid,))
        conn.execute(
            "INSERT INTO jobs (project_id, kind, lane, params, state, attempts, error)"
            " VALUES (?, ?, 'default', ?, 'failed', 4, ?)",
            (pid, kind, json.dumps(params or {}), error),
        )
        conn.execute(
            "UPDATE projects SET status = ?, error = ?, duration = ? WHERE id = ?",
            (status, error, duration, pid),
        )
    return pid


def _retryable(client, pid):
    one = client.get(f"/api/projects/{pid}").json()["retryable"]
    listed = {p["id"]: p for p in client.get("/api/projects").json()["projects"]}
    assert listed[pid]["retryable"] is one
    return one


def test_retry_transient_transcribe(client):
    pid = _failed(client, "transcribe", jobs.MSG_BUSY, params={"transcript_id": "t1"})
    assert _retryable(client, pid) is True
    assert client.post(f"/api/projects/{pid}/retry").status_code == 403  # CSRF header
    r = client.post(f"/api/projects/{pid}/retry", headers=XREQ)
    assert r.status_code == 202 and r.json()["stage"] == "transcribe"
    p = client.get(f"/api/projects/{pid}").json()
    assert (p["status"], p["error"], p["retryable"]) == ("transcribing", None, False)
    job = db.connect().execute("SELECT * FROM jobs WHERE project_id = ?", (pid,)).fetchall()
    assert len(job) == 1
    assert (job[0]["state"], job[0]["attempts"], job[0]["error"]) == ("queued", 0, None)
    assert json.loads(job[0]["params"]) == {"transcript_id": "t1"}  # resumes, not re-paid
    assert client.post(f"/api/projects/{pid}/retry", headers=XREQ).status_code == 409


def test_retry_ingest_after_interruption(client):
    pid = _failed(client, "ingest", jobs.MSG_INTERRUPTED, duration=None)
    r = client.post(f"/api/projects/{pid}/retry", headers=XREQ)
    assert r.status_code == 202 and r.json()["stage"] == "ingest"
    assert client.get(f"/api/projects/{pid}").json()["status"] == "queued"


def test_retry_translate_failed(client):
    pid = _failed(client, "transcribe", jobs.MSG_BUSY)  # an older, superseded failure
    with db.tx() as conn:
        conn.execute("UPDATE jobs SET state = 'done' WHERE project_id = ?", (pid,))
        conn.execute(
            "UPDATE projects SET status = 'ready', error = ? WHERE id = ?",
            (jobs.TRANSLATE_FAILED, pid),
        )
    assert _retryable(client, pid) is True
    r = client.post(f"/api/projects/{pid}/retry", headers=XREQ)
    assert r.status_code == 202 and r.json()["stage"] == "translate"
    p = client.get(f"/api/projects/{pid}").json()
    assert (p["status"], p["error"]) == ("translating", None)
    queued = db.connect().execute(
        "SELECT kind FROM jobs WHERE project_id = ? AND state = 'queued'", (pid,)
    ).fetchall()
    assert [r["kind"] for r in queued] == ["translate"]


@pytest.mark.parametrize(
    "error",
    [
        "This video is too long. Trim it to 3 min or less, then upload it again.",
        "This file has no video in it. Upload a video file instead.",
        jobs.MSG_ASR_FAILED,
        jobs.MSG_NO_SOURCE,
    ],
)
def test_retry_refused_for_permanent_errors(client, error):
    pid = _failed(client, "ingest", error)
    assert _retryable(client, pid) is False
    r = client.post(f"/api/projects/{pid}/retry", headers=XREQ)
    assert r.status_code == 409 and r.json() == {"error": "not_retryable"}
    assert db.connect().execute(
        "SELECT state FROM jobs WHERE project_id = ?", (pid,)
    ).fetchone()["state"] == "failed"


def test_retry_ownership_and_budget(app, client, monkeypatch):
    from app import costs

    pid = _failed(client, "transcribe", jobs.MSG_TIMEOUT)
    with signed_in(app, "Mallory") as other:
        assert other.post(f"/api/projects/{pid}/retry", headers=XREQ).status_code == 404
    monkeypatch.setattr(costs, "hosting_usd", lambda settings, now=None: 10_000.0)
    r = client.post(f"/api/projects/{pid}/retry", headers=XREQ)
    assert r.status_code == 402
    assert client.get(f"/api/projects/{pid}").json()["status"] == "failed"
