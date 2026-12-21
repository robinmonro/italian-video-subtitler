"""B10: caption document validation and the captions API."""

import copy
import json
import time

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app import db
from app import translate as tr
from app.captions import DocError, validate_doc
from app.config import load_settings
from app.main import create_app

PASSWORD = "correct horse"
HASH = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(PASSWORD)
XREQ = {"X-Req": "1"}

DOC = {
    "schema": 1,
    "speakers": [{"id": "A", "name": "Speaker 1", "color": "#142D78"}],
    "detected_speakers": False,
    "blocks": [
        {
            "id": "b1",
            "start": 0.0,
            "end": 2.0,
            "speaker": "A",
            "lang": "it",
            "it": "ho visto {+gl}i{-l} amici",
            "en": "I saw the friends",
            "words": [[0.0, 0.3, "ho"]],
        },
        {"id": "b2", "start": 2.0, "end": 4.0, "speaker": None, "lang": "en",
         "it": "", "en": "hello there"},
    ],
    "style": {"size": 1.0, "position": "bottom", "y": None},
    "export": {"captions": "both", "aspect": "source", "fill": "blur",
               "fill_color": "#000000", "fps": "source", "whatsapp": False},
}


def make_app(tmp_path):
    env = {
        "DATA_DIR": str(tmp_path / "data"),
        "WEB_DIST": str(tmp_path / "nodist"),
        "APP_PASSWORD_HASH": HASH,
        "SESSION_SECRET": "s" * 48,
    }
    return create_app(load_settings(env))


def sign_in(c, name="Robin"):
    assert c.post("/api/login", json={"password": PASSWORD}, headers=XREQ).status_code == 204
    assert c.put("/api/me", json={"name": name}, headers=XREQ).status_code == 200


def add_project(owner="robin", captions=True, duration=10.0):
    pid = db.new_id()
    now = time.time()
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO projects (id, owner, created_at, expires_at, duration) "
            "VALUES (?, ?, ?, ?, ?)",
            (pid, owner, now, now + 86400, duration),
        )
        if captions:
            doc = json.dumps(validate_doc(DOC, duration))
            conn.execute(
                "INSERT INTO captions (project_id, version, doc, auto_doc, updated_at) "
                "VALUES (?, 1, ?, ?, ?)",
                (pid, doc, doc, now),
            )
    return pid


@pytest.fixture
def client(tmp_path):
    with TestClient(make_app(tmp_path), base_url="https://testserver") as c:
        c.app.state.jobs.stop()  # API tests check queued rows; the runner is tested elsewhere
        sign_in(c)
        yield c


def url(pid, tail="captions"):
    return f"/api/projects/{pid}/{tail}"


def put(c, pid, doc, version):
    h = dict(XREQ)
    if version is not None:
        h["If-Match"] = f'"v{version}"'
    return c.put(url(pid), content=json.dumps(doc), headers=h)


# --------------------------------------------------------------------------- validation
def bad(doc, **kw):
    with pytest.raises(DocError) as e:
        validate_doc(doc, **kw)
    return e.value.payload


def test_validate_normalises_and_drops_unknown_keys():
    doc = copy.deepcopy(DOC)
    doc["junk"] = 1
    doc["version"] = 9
    doc["blocks"][0]["extra"] = "x"
    out = validate_doc(doc, 10.0)
    assert "junk" not in out and "version" not in out
    assert "extra" not in out["blocks"][0]
    assert out["speakers"][0]["color"] == "#142d78"
    assert out["blocks"][0]["words"] == [[0.0, 0.3, "ho"]]


def test_overlap_rejected():
    doc = copy.deepcopy(DOC)
    doc["blocks"][1]["start"] = 1.5
    p = bad(doc)
    assert p["error"] == "invalid_doc" and "overlap" in p["detail"]


def test_unsorted_and_bounds_rejected():
    doc = copy.deepcopy(DOC)
    doc["blocks"].reverse()
    assert bad(doc)["error"] == "invalid_doc"
    doc = copy.deepcopy(DOC)
    doc["blocks"][1]["end"] = 20
    assert "after the video" in bad(doc, duration=10.0)["detail"]
    doc["blocks"][1]["end"] = 1.0  # end < start
    assert bad(doc)["error"] == "invalid_doc"


@pytest.mark.parametrize("color", ["#12345", "red", "#12345g", None, "#1234567"])
def test_colour_validation(color):
    doc = copy.deepcopy(DOC)
    doc["speakers"][0]["color"] = color
    assert "color" in bad(doc)["detail"]
    doc = copy.deepcopy(DOC)
    doc["export"]["fill_color"] = color
    assert "fill_color" in bad(doc)["detail"]


@pytest.mark.parametrize(
    "path,value",
    [
        (("export", "aspect"), "3:2"),
        (("export", "captions"), "fr"),
        (("export", "fill"), "none"),
        (("export", "fps"), 60),
        (("style", "position"), "middle"),
        (("style", "size"), 2.0),
        (("style", "y"), 1.5),
        (("schema",), 2),
    ],
)
def test_enums_and_ranges(path, value):
    doc = copy.deepcopy(DOC)
    target = doc
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert bad(doc)["error"] == "invalid_doc"


def test_speaker_and_id_rules():
    doc = copy.deepcopy(DOC)
    doc["blocks"][0]["speaker"] = "Z"
    assert "speaker" in bad(doc)["detail"]
    doc = copy.deepcopy(DOC)
    doc["blocks"][1]["id"] = "b1"
    assert "duplicate" in bad(doc)["detail"]
    doc = copy.deepcopy(DOC)
    doc["speakers"] = [{"id": str(i), "name": "x", "color": "#000000"} for i in range(7)]
    assert bad(doc)["error"] == "invalid_doc"
    doc = copy.deepcopy(DOC)
    doc["blocks"][0]["en"] = "x" * 301
    assert bad(doc)["error"] == "invalid_doc"


def test_bad_markup_names_block():
    doc = copy.deepcopy(DOC)
    doc["blocks"][1]["it"] = "ciao {+"
    p = bad(doc)
    assert p["error"] == "bad_markup" and p["block_id"] == "b2" and p["message"]


# --------------------------------------------------------------------------- API
def test_get_and_put_roundtrip(client):
    pid = add_project()
    r = client.get(url(pid))
    assert r.status_code == 200 and r.headers["etag"] == '"v1"'
    doc = r.json()
    assert doc["version"] == 1 and doc["blocks"][0]["id"] == "b1"
    doc["blocks"][1]["en"] = "hi"
    r = put(client, pid, doc, 1)
    assert r.status_code == 200 and r.json() == {"version": 2}
    got = client.get(url(pid)).json()
    assert got["version"] == 2 and got["blocks"][1]["en"] == "hi"


def test_stale_if_match_409_with_server_doc(client):
    pid = add_project()
    doc = client.get(url(pid)).json()
    assert put(client, pid, doc, 1).status_code == 200
    doc["blocks"][1]["en"] = "stale edit"
    r = put(client, pid, doc, 1)
    assert r.status_code == 409
    body = r.json()
    assert body["error"] == "version_conflict"
    assert body["doc"]["version"] == 2 and body["doc"]["blocks"][1]["en"] == "hello there"


def test_missing_if_match_428(client):
    pid = add_project()
    r = put(client, pid, DOC, None)
    assert r.status_code == 428 and r.json() == {"error": "if_match_required"}


def test_put_bad_markup_422(client):
    pid = add_project()
    doc = copy.deepcopy(DOC)
    doc["blocks"][0]["it"] = "{x>"
    r = put(client, pid, doc, 1)
    assert r.status_code == 422
    assert r.json()["error"] == "bad_markup" and r.json()["block_id"] == "b1"


def test_put_overlap_422(client):
    pid = add_project()
    doc = copy.deepcopy(DOC)
    doc["blocks"][1]["start"] = 1.0
    r = put(client, pid, doc, 1)
    assert r.status_code == 422 and r.json()["error"] == "invalid_doc"


def test_body_too_big_413(client):
    pid = add_project()
    big = b'{"schema":1,"pad":"' + b"x" * (513 * 1024) + b'"}'
    r = client.put(url(pid), content=big, headers={**XREQ, "If-Match": "1"})
    assert r.status_code == 413 and r.json() == {"error": "too_large"}


def test_reset(client):
    pid = add_project()
    doc = client.get(url(pid)).json()
    doc["blocks"] = doc["blocks"][:1]
    assert put(client, pid, doc, 1).status_code == 200
    r = client.post(url(pid, "captions/reset"), headers=XREQ)
    assert r.status_code == 200
    assert r.json()["version"] == 3 and len(r.json()["blocks"]) == 2
    assert client.get(url(pid)).headers["etag"] == '"v3"'


def test_retranslate(client, monkeypatch):
    pid = add_project()
    seen = {}

    def fake(blocks, ids, model, client=None):
        seen["ids"] = list(ids)
        seen["langs"] = {b["id"]: b["lang"] for b in blocks}
        out = copy.deepcopy(blocks)
        for b in out:
            if b["id"] in ids:
                b["en" if b["lang"] == "it" else "it"] = f"new {b['id']}"
        usage = tr.Usage(model=model, input_tokens=1000, output_tokens=200, requests=1)
        return out, usage

    monkeypatch.setattr(tr, "retranslate", fake)
    r = client.post(url(pid, "retranslate"), json={"block_ids": ["b1", "b2"]}, headers=XREQ)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == 2 and body["missing"] == []
    by_id = {b["id"]: b for b in body["blocks"]}
    assert by_id["b1"]["en"] == "new b1" and by_id["b2"]["it"] == "new b2"
    assert by_id["b1"]["it"] == "ho visto {+gl}i{-l} amici"  # source line untouched
    assert client.get(url(pid)).json()["blocks"][0]["en"] == "new b1"
    ev = db.connect().execute(
        "SELECT owner, project_id, provider, units, usd FROM cost_events"
    ).fetchall()
    assert len(ev) == 1 and ev[0]["provider"] == "anthropic" and ev[0]["owner"] == "robin"
    assert ev[0]["project_id"] == pid and ev[0]["usd"] > 0 and ev[0]["units"] == 1200

    # direction forces the source line
    r = client.post(
        url(pid, "retranslate"),
        json={"block_ids": ["b2"], "direction": "it_to_en"},
        headers=XREQ,
    )
    assert seen["langs"]["b2"] == "it" and r.json()["version"] == 3


def test_retranslate_limits(client):
    pid = add_project()
    ids = [f"b{i}" for i in range(51)]
    r = client.post(url(pid, "retranslate"), json={"block_ids": ids}, headers=XREQ)
    assert r.status_code == 422


def test_corrections_queues_job(client):
    pid = add_project()
    r = client.post(url(pid, "corrections"), headers=XREQ)
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    row = db.connect().execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    assert row["kind"] == "corrections" and row["state"] == "queued"
    assert row["project_id"] == pid
    # a second request while queued reuses the job
    assert client.post(url(pid, "corrections"), headers=XREQ).json()["job_id"] == job_id


def test_ownership_404(client):
    pid = add_project(owner="someone")
    assert client.get(url(pid)).status_code == 404
    assert put(client, pid, DOC, 1).status_code == 404
    assert client.post(url(pid, "captions/reset"), headers=XREQ).status_code == 404
    assert client.post(url(pid, "corrections"), headers=XREQ).status_code == 404
    assert client.get(url("nope")).json() == {"error": "not_found"}


def test_not_ready_409(client):
    pid = add_project(captions=False)
    r = client.get(url(pid))
    assert r.status_code == 409 and r.json() == {"error": "not_ready"}
    assert client.post(url(pid, "corrections"), headers=XREQ).status_code == 409


def test_csrf_and_auth(client, tmp_path):
    pid = add_project()
    assert client.put(url(pid), content=json.dumps(DOC)).status_code == 403
    with TestClient(make_app(tmp_path / "other"), base_url="https://testserver") as anon:
        assert anon.get(url(pid)).status_code == 401


def test_retranslate_refused_at_budget_cap(client, monkeypatch):
    from app import costs

    pid = add_project()
    monkeypatch.setattr(costs, "hosting_usd", lambda settings, now=None: 10_000.0)
    monkeypatch.setattr(tr, "retranslate", lambda *a, **k: pytest.fail("must not call Claude"))
    r = client.post(url(pid, "retranslate"), json={"block_ids": ["b1"]}, headers=XREQ)
    assert r.status_code == 402
    assert r.json() == {"error": "budget_reached"}
