"""D2: the full backend pipeline with FAKE_PROVIDERS (no network), real ffmpeg.

login -> name -> chunked upload -> ingest/transcribe/translate -> caption edit (If-Match)
-> render Both 9:16 -> download -> ffprobe; then costs, delete, and a retention purge.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import struct
import subprocess
import time
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app import db, janitor, jobs
from app.config import load_settings
from app.main import create_app

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg"
)

PASSWORD = "correct horse"
HASH = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(PASSWORD)
XREQ = {"X-Req": "1"}
CHUNK = 256 * 1024


def _clip(path: Path, size: str) -> Path:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d=10",
         "-f", "lavfi", "-i", "sine=f=440:r=44100:d=10",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(path)],
        check=True, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    return path


@pytest.fixture(scope="module")
def clips(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("clips")
    return {
        "portrait": _clip(d / "p.mp4", "720x1280"),
        "landscape": _clip(d / "l.mp4", "1280x720"),
    }


@pytest.fixture
def client(tmp_path):
    settings = load_settings({
        "DATA_DIR": str(tmp_path / "data"),
        "WEB_DIST": str(tmp_path / "nodist"),
        "APP_PASSWORD_HASH": HASH,
        "SESSION_SECRET": "s" * 48,
        "FAKE_PROVIDERS": "1",
    })  # fmt: skip
    settings = dataclasses.replace(settings, upload_chunk_bytes=CHUNK)
    with TestClient(create_app(settings), base_url="https://testserver") as c:
        c.app.state.jobs.stop()  # the test drives the runner itself
        r = c.post("/api/login", json={"password": PASSWORD}, headers=XREQ)
        assert r.status_code == 204
        assert c.put("/api/me", json={"name": "Robin"}, headers=XREQ).status_code == 200
        yield c


def upload(c: TestClient, path: Path, name: str | None = None) -> str:
    data = path.read_bytes()
    body = {"size": len(data), "type": "video/mp4", **({"name": name} if name else {})}
    r = c.post("/api/uploads", json=body, headers=XREQ)
    assert r.status_code == 201, r.text
    up = r.json()
    size = up["chunk_size"]
    chunks = [data[i : i + size] for i in range(0, len(data), size)]
    assert len(chunks) > 1
    for n, chunk in enumerate(chunks):
        r = c.put(f"/api/uploads/{up['upload_id']}/chunks/{n}", content=chunk, headers=XREQ)
        assert r.status_code == 204, r.text
    r = c.post(f"/api/uploads/{up['upload_id']}/complete", headers=XREQ)
    assert r.status_code == 200, r.text
    return up["project_id"]


def drive(c: TestClient, lane: str = jobs.DEFAULT_LANE) -> None:
    runner = jobs.Runner(c.app.state.settings)
    assert runner.run_until_idle(lane) > 0
    bad = db.connect().execute("SELECT kind, error FROM jobs WHERE state != 'done'").fetchall()
    assert not [dict(r) for r in bad]


def ffprobe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    )  # fmt: skip
    return json.loads(out.stdout)


def top_atoms(path: Path) -> list[str]:
    data, names, i = path.read_bytes(), [], 0
    while i + 8 <= len(data):
        size, name = struct.unpack(">I4s", data[i : i + 8])
        if size == 1:
            size = struct.unpack(">Q", data[i + 8 : i + 16])[0]
        names.append(name.decode("latin-1"))
        if size < 8:
            break
        i += size
    return names


def counts(pid: str) -> dict[str, int]:
    conn = db.connect()
    return {
        t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE project_id = ?", (pid,)).fetchone()[0]
        for t in ("captions", "jobs", "renders", "cost_events")
    }


def orphan_costs() -> int:
    return db.connect().execute(
        "SELECT COUNT(*) FROM cost_events WHERE project_id IS NULL"
    ).fetchone()[0]


@pytest.mark.parametrize("shape", ["portrait", "landscape"])
def test_full_pipeline(client, clips, tmp_path, shape):
    c = client
    pid = upload(c, clips[shape], name=f"My {shape} trip.MOV")
    drive(c)

    proj = c.get(f"/api/projects/{pid}").json()
    assert proj["status"] == "ready" and proj["retryable"] is False, proj
    assert proj["title"] == f"My {shape} trip"
    r = c.get(f"/api/projects/{pid}/captions")
    assert r.status_code == 200
    doc = r.json()
    assert doc["version"] >= 2  # transcript stored, then the translation saved
    blocks = doc["blocks"]
    assert blocks and all(b["en"].strip() for b in blocks)
    assert any(b["en"].startswith("[en] ") for b in blocks if b["lang"] == "it")
    for name in ("proxy.mp4", "poster.jpg", "peaks.json"):
        assert c.get(f"/api/projects/{pid}/{name}").status_code == 200

    # Edit with If-Match; the same (now stale) tag is refused.
    etag = r.headers["etag"]
    doc.pop("version")
    doc["blocks"][0]["en"] = "Edited line"
    r = c.put(f"/api/projects/{pid}/captions", json=doc, headers={**XREQ, "If-Match": etag})
    assert r.status_code == 200, r.text
    r = c.put(f"/api/projects/{pid}/captions", json=doc, headers={**XREQ, "If-Match": etag})
    assert r.status_code == 409
    assert c.get(f"/api/projects/{pid}/captions").json()["blocks"][0]["en"] == "Edited line"

    # Retranslate one Italian block and queue corrections: both go through the fake Claude.
    it_id = next(b["id"] for b in blocks if b["lang"] == "it")
    r = c.post(f"/api/projects/{pid}/retranslate", json={"block_ids": [it_id]}, headers=XREQ)
    assert r.status_code == 200, r.text
    assert r.json()["blocks"][0]["en"].startswith("[en] ") and r.json()["missing"] == []
    r = c.post(f"/api/projects/{pid}/corrections", json={"full": True}, headers=XREQ)
    assert r.status_code == 202
    drive(c)
    assert c.get(f"/api/projects/{pid}").json()["error"] is None

    # Render Both 9:16 on the render lane, download, ffprobe.
    r = c.post(
        f"/api/projects/{pid}/renders",
        json={"export": {"captions": "both", "aspect": "9:16"}},
        headers=XREQ,
    )
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    drive(c, jobs.RENDER_LANE)
    st = c.get(f"/api/renders/{rid}").json()
    assert st["state"] == "done" and st["progress"] == 1, st
    r = c.get(f"/api/renders/{rid}/download")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    out = tmp_path / "out.mp4"
    out.write_bytes(r.content)
    info = ffprobe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (v["width"], v["height"]) == (1080, 1920)
    assert (v["codec_name"], v["profile"], v["pix_fmt"]) == ("h264", "High", "yuv420p")
    assert (v.get("color_primaries"), v.get("color_transfer"), v.get("color_space")) == (
        "bt709", "bt709", "bt709"
    )  # fmt: skip
    assert (a["codec_name"], a["sample_rate"]) == ("aac", "48000")
    atoms = top_atoms(out)
    assert atoms.index("moov") < atoms.index("mdat")

    # Costs: rows per provider, attributed to the project; the summary is non-zero.
    rows = db.connect().execute(
        "SELECT provider, usd FROM cost_events WHERE project_id = ?", (pid,)
    ).fetchall()
    assert {"assemblyai", "anthropic"} <= {r["provider"] for r in rows}
    assert all(r["usd"] > 0 for r in rows)
    assert c.get("/api/costs").json()["total"] > 0

    # Delete: rows and files gone, cost rows kept without the project.
    n_cost = len(rows)
    assert c.delete(f"/api/projects/{pid}", headers=XREQ).status_code == 204
    assert c.get(f"/api/projects/{pid}").status_code == 404
    assert not db.project_dir(pid).exists()
    assert counts(pid) == {"captions": 0, "jobs": 0, "renders": 0, "cost_events": 0}
    assert orphan_costs() == n_cost


def test_retention_purge(client, clips):
    c = client
    keep = upload(c, clips["portrait"])
    c.app.state.settings = dataclasses.replace(c.app.state.settings, retention_hours=0)
    gone = upload(c, clips["landscape"])
    drive(c)
    for p in (keep, gone):
        assert c.get(f"/api/projects/{p}").json()["status"] == "ready"
    n_cost = counts(gone)["cost_events"]
    assert n_cost > 0

    assert janitor.purge_expired(time.time()) == [gone]
    assert c.get(f"/api/projects/{gone}").status_code == 404
    assert not db.project_dir(gone).exists()
    assert counts(gone) == {"captions": 0, "jobs": 0, "renders": 0, "cost_events": 0}
    assert orphan_costs() == n_cost
    assert c.get(f"/api/projects/{keep}").status_code == 200
    assert db.project_dir(keep).is_dir()


def test_retry_after_translation_failure(client, clips, monkeypatch):
    c = client

    class Down:
        def __getattr__(self, name):
            raise RuntimeError("provider down")

    monkeypatch.setattr(jobs, "make_claude", lambda settings: Down())
    pid = upload(c, clips["portrait"])
    jobs.Runner(c.app.state.settings).run_until_idle()
    p = c.get(f"/api/projects/{pid}").json()
    assert (p["status"], p["error"], p["retryable"]) == ("ready", jobs.TRANSLATE_FAILED, True)
    assert not any(b["en"].startswith("[en]") for b in c.get(
        f"/api/projects/{pid}/captions").json()["blocks"])

    monkeypatch.undo()
    assert c.post(f"/api/projects/{pid}/retry", headers=XREQ).status_code == 202
    drive(c)
    p = c.get(f"/api/projects/{pid}").json()
    assert (p["status"], p["error"], p["retryable"]) == ("ready", None, False)
    blocks = c.get(f"/api/projects/{pid}/captions").json()["blocks"]
    assert all(b["en"].strip() for b in blocks)
