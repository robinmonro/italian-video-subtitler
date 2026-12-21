"""B11: export renders + preview (framing, encoding profile, HDR -> SDR, reuse, ownership, cancel)."""

from __future__ import annotations

import io
import json
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from PIL import Image

from app import db, media, render
from app.config import load_settings
from app.main import create_app

PASSWORD = "correct horse"
HASH = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(PASSWORD)
XREQ = {"X-Req": "1"}
OWNER = "Alice"


def _ff(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
        stdin=subprocess.DEVNULL,
    )


def _clip(path: Path, size: str, rate: int, dur: float, *vf: str) -> Path:
    _ff(
        "-f", "lavfi", "-i", f"testsrc2=s={size}:r={rate}:d={dur}",
        "-f", "lavfi", "-i", f"sine=f=440:r=44100:d={dur}",
        *vf, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    )  # fmt: skip
    return path


@pytest.fixture(scope="module")
def clips(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("clips")
    hdr_tags = (
        "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc"
    )
    return {
        "landscape": _clip(d / "landscape.mp4", "640x360", 25, 3),
        "portrait": _clip(d / "portrait.mp4", "360x640", 30, 3),
        "hdr": _clip(d / "hdr.mp4", "320x240", 25, 2, "-vf", hdr_tags),
        "long": _clip(d / "long.mp4", "640x360", 30, 60),
    }


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory):
    d = tmp_path_factory.mktemp("web")
    settings = load_settings({
        "DATA_DIR": str(d / "data"),
        "WEB_DIST": str(d / "nodist"),
        "APP_PASSWORD_HASH": HASH,
        "SESSION_SECRET": "s" * 48,
    })  # fmt: skip
    with TestClient(create_app(settings), base_url="https://testserver") as c:
        assert (
            c.post("/api/login", json={"password": PASSWORD}, headers=XREQ).status_code
            == 204
        )
        _as(c, OWNER)
        c.app.state.jobs.stop()  # tests drive run_render / the runner themselves
        yield c


def _as(client: TestClient, name: str) -> None:
    assert client.put("/api/me", json={"name": name}, headers=XREQ).status_code == 200


def _doc() -> dict:
    return {
        "schema": 1,
        "version": 1,
        "speakers": [{"id": "A", "name": "Speaker 1", "color": "#142D78"},
                     {"id": "B", "name": "Speaker 2", "color": "#8C0A14"}],
        "detected_speakers": True,
        "blocks": [
            {"id": "b1", "start": 0.2, "end": 1.4, "speaker": "A", "lang": "it",
             "it": "ho visto {+gl}i{-l} amici", "en": "I saw the friends", "words": []},
            {"id": "b2", "start": 1.6, "end": 2.6, "speaker": "B", "lang": "en",
             "it": "e tu?", "en": "and you?", "words": []},
        ],
        "style": dict(render.DEFAULT_STYLE),
        "export": dict(render.DEFAULT_EXPORT),
    }  # fmt: skip


def _project(src: Path, owner: str = OWNER, title: str = "Gita a Roma.MOV") -> str:
    pid = db.new_id()
    now = time.time()
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO projects (id, owner, title, status, created_at, expires_at)"
            " VALUES (?, ?, ?, 'ready', ?, ?)",
            (pid, owner.casefold(), title, now, now + 86400),
        )
        doc = json.dumps(_doc())
        conn.execute(
            "INSERT INTO captions (project_id, version, doc, auto_doc, updated_at)"
            " VALUES (?, 1, ?, ?, ?)",
            (pid, doc, doc, now),
        )
    pdir = db.project_dir(pid)
    pdir.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, pdir / render.SOURCE_NAME)
    return pid


def _start(client: TestClient, pid: str, **export) -> dict:
    r = client.post(
        f"/api/projects/{pid}/renders", json={"export": export}, headers=XREQ
    )
    assert r.status_code == 200, r.text
    return r.json()


def _render(client: TestClient, pid: str, **export) -> Path:
    rid = _start(client, pid, **export)["id"]
    seen: list[float] = []
    render.run_render(pid, rid, threading.Event(), seen.append)
    assert seen[-1] == 1.0
    status = client.get(f"/api/renders/{rid}").json()
    assert status["state"] == "done" and status["progress"] == 1.0
    out = db.project_dir(pid) / "renders" / f"{rid}.mp4"
    assert status["bytes"] == out.stat().st_size
    return out


def _probe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
        check=True, capture_output=True, stdin=subprocess.DEVNULL,
    ).stdout  # fmt: skip
    streams = json.loads(out)["streams"]
    return {s["codec_type"]: s for s in streams}


def _top_atoms(path: Path) -> list[str]:
    names, data, pos = [], path.read_bytes(), 0
    while pos + 8 <= len(data):
        size, kind = struct.unpack(">I4s", data[pos : pos + 8])
        if size == 1:
            size = struct.unpack(">Q", data[pos + 8 : pos + 16])[0]
        elif size == 0:
            size = len(data) - pos
        names.append(kind.decode("latin-1"))
        pos += size
    return names


def _assert_profile(path: Path, w: int, h: int, rate: str) -> None:
    s = _probe(path)
    v, a = s["video"], s["audio"]
    assert (v["width"], v["height"]) == (w, h)
    assert v["codec_name"] == "h264" and v["profile"] == "High"
    assert v["pix_fmt"] == "yuv420p"
    assert v["color_space"] == v["color_primaries"] == v["color_transfer"] == "bt709"
    assert v["r_frame_rate"] == rate
    assert a["codec_name"] == "aac" and a["sample_rate"] == "48000"
    atoms = _top_atoms(path)
    assert atoms.index("moov") < atoms.index("mdat")  # +faststart


# --------------------------------------------------------------------------- renders


@pytest.mark.parametrize(
    ("clip", "export", "size", "rate"),
    [
        ("landscape", {}, (640, 360), "25/1"),
        ("portrait", {}, (360, 640), "30/1"),
        ("landscape", {"aspect": "9:16", "fill": "blur"}, (1080, 1920), "25/1"),
        (
            "landscape",
            {"aspect": "4:5", "fill": "color", "fill_color": "#ff8800"},
            (1080, 1350),
            "25/1",
        ),
        ("portrait", {"aspect": "1:1", "fps": 30}, (1080, 1080), "30/1"),
        (
            "portrait",
            {"aspect": "16:9", "fill": "color", "fps": "30"},
            (1920, 1080),
            "30/1",
        ),
        ("landscape", {"aspect": "9:16", "whatsapp": True}, (720, 1280), "25/1"),
    ],
)
def test_render_profile_per_aspect(client, clips, clip, export, size, rate):
    pid = _project(clips[clip])
    _assert_profile(_render(client, pid, **export), *size, rate)


def test_hdr_source_becomes_sdr(client, clips):
    assert media.probe(clips["hdr"]).hdr
    out = _render(client, _project(clips["hdr"]))
    _assert_profile(out, 320, 240, "25/1")
    assert not media.probe(out).hdr


def test_framing_sizes():
    assert render.output_size(3840, 2160, "source", False) == (1920, 1080)
    assert render.output_size(2160, 3840, "source", True) == (720, 1280)
    assert render.output_size(1001, 333, "source", False) == (1002, 334)
    assert render.output_size(100, 100, "4:5", True) == (1024, 1280)


def test_doc_to_core_lines_and_renderer():
    doc = _doc()
    lines = render.doc_lines(doc)
    assert lines[0]["speaker"] == "A" and lines[1]["en"] == "and you?"
    assert lines[0]["tokens"][2]["parts"][0] == {"t": "gl", "kind": "added"}
    exp = render.normalize_export({"captions": "it"})
    rend = render.make_renderer(
        1920, 1080, doc, exp, render.normalize_style({"y": 0.3})
    )
    assert rend.colors["A"] == (0x14, 0x2D, 0x78, 255) and rend.y == 0.3
    assert rend.show_it and not rend.show_en
    with pytest.raises(ValueError):
        render.normalize_export({"aspect": "2:1"})
    with pytest.raises(ValueError):
        render.normalize_style({"size": 9})
    with pytest.raises(TypeError):
        render.normalize_export({"whatsapp": "yes"})


# --------------------------------------------------------------------------- preview


def test_preview_jpeg_of_render_size(client, clips):
    pid = _project(clips["landscape"])
    r = client.post(
        f"/api/projects/{pid}/preview",
        json={"t": 0.8, "export": {"aspect": "4:5"}, "style": {"size": 1.2}},
        headers=XREQ,
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/jpeg"
    img = Image.open(io.BytesIO(r.content))
    assert img.format == "JPEG" and img.size == (1080, 1350)
    # same frame without the caption differs (the caption is drawn)
    plain = client.post(
        f"/api/projects/{pid}/preview",
        json={"t": 0.8, "export": {"aspect": "4:5"}, "style": {"size": 1.2, "y": 0.0}},
        headers=XREQ,
    )
    assert plain.status_code == 200 and plain.content != r.content
    bad = client.post(
        f"/api/projects/{pid}/preview",
        json={"t": 1, "export": {"aspect": "x"}},
        headers=XREQ,
    )
    assert bad.status_code == 422


# --------------------------------------------------------------------------- API


def test_identical_render_reused(client, clips):
    pid = _project(clips["landscape"])
    first = _start(client, pid)
    assert first["state"] == "queued" and first["reused"] is False
    again = _start(client, pid)
    assert again["id"] == first["id"] and again["reused"] is True
    other = _start(client, pid, aspect="1:1")
    assert other["id"] != first["id"]
    jobs = (
        db.connect()
        .execute(
            "SELECT lane, params FROM jobs WHERE project_id = ? AND kind = 'render'",
            (pid,),
        )
        .fetchall()
    )
    assert sorted(json.loads(j["params"])["render_id"] for j in jobs) == sorted(
        [first["id"], other["id"]]
    )
    assert {j["lane"] for j in jobs} == {"render"}
    runner = client.app.state.jobs  # the real job runner's render handler -> run_render
    # (also drains earlier tests' already-done render jobs)
    runner.run_until_idle("render")
    assert client.get(f"/api/renders/{other['id']}").json()["state"] == "done"
    done = _start(client, pid)
    assert done["id"] == first["id"] and done["state"] == "done"


def test_download_attachment_and_range(client, clips):
    pid = _project(clips["landscape"], title="Gita a Roma / día 1.MOV")
    out = _render(client, pid)
    rid = out.stem
    r = client.get(f"/api/renders/{rid}/download")
    assert r.status_code == 200 and r.content == out.read_bytes()
    assert r.headers["content-type"] == "video/mp4"
    cd = r.headers["content-disposition"]
    assert (
        cd.startswith("attachment;")
        and "Gita_a_Roma_d" in cd
        and "_subtitled.mp4" in cd
    )
    part = client.get(f"/api/renders/{rid}/download", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.content == out.read_bytes()[:100]


def test_download_name_sanitised():
    from app.api.renders import download_name

    assert download_name(None) == "video_subtitled.mp4"
    assert download_name("../../etc/passwd") == "etc_passwd_subtitled.mp4"
    assert download_name("clip.mp4") == "clip_subtitled.mp4"


def test_other_owner_gets_404(client, clips):
    pid = _project(clips["landscape"])
    rid = _start(client, pid)["id"]
    _as(client, "Bob")
    try:
        assert client.get(f"/api/renders/{rid}").status_code == 404
        assert client.get(f"/api/renders/{rid}/download").status_code == 404
        assert (
            client.post(
                f"/api/projects/{pid}/renders", json={}, headers=XREQ
            ).status_code
            == 404
        )
        r = client.post(f"/api/projects/{pid}/preview", json={"t": 0}, headers=XREQ)
        assert r.status_code == 404
        assert client.get("/api/renders/not-an-id").status_code == 404
    finally:
        _as(client, OWNER)
    assert client.get(f"/api/renders/{rid}").status_code == 200


def test_cancel_stops_ffmpeg(client, clips):
    pid = _project(clips["long"])
    rid = _start(client, pid, aspect="9:16")["id"]
    cancel, seen, errors = threading.Event(), [], []

    def work() -> None:
        try:
            render.run_render(pid, rid, cancel, seen.append)
        except BaseException as exc:  # noqa: BLE001 - recorded for the assert
            errors.append(exc)

    th = threading.Thread(target=work)
    th.start()
    deadline = time.monotonic() + 30
    while (
        not any(0 < p < 1 for p in seen)
        and th.is_alive()
        and time.monotonic() < deadline
    ):
        time.sleep(0.05)
    assert th.is_alive(), "render finished before it could be cancelled"
    cancel.set()
    th.join(10)
    assert not th.is_alive()
    assert errors and isinstance(errors[0], media.Cancelled)
    left = subprocess.run(
        ["pgrep", "-f", rid], check=False, capture_output=True, text=True
    ).stdout
    assert left.strip() == ""
    renders = db.project_dir(pid) / "renders"
    assert (
        not (renders / f"{rid}.part.mp4").exists()
        and not (renders / f"{rid}.mp4").exists()
    )
    assert client.get(f"/api/renders/{rid}").json()["state"] == "failed"
