"""B2 skeleton: config, security headers, /healthz, /api 404s, SPA mount."""

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import ConfigError, load_settings
from app.main import CSP, create_app


def make_client(tmp_path, dist=None, **extra):
    env = {"DATA_DIR": str(tmp_path / "data"), "WEB_DIST": str(dist or tmp_path / "nodist")}
    env.update(extra)
    return TestClient(create_app(load_settings(env)))


@pytest.fixture
def ffmpeg_ok(monkeypatch):
    monkeypatch.setattr(main, "ffmpeg_available", lambda: True)


@pytest.fixture
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><title>SPA</title>")
    (d / "assets" / "app-abc123.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("nope")
    return d


def assert_security_headers(r):
    assert r.headers["content-security-policy"] == CSP
    assert "max-age=" in r.headers["strict-transport-security"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"


def test_healthz_ok(tmp_path, ffmpeg_ok):
    r = make_client(tmp_path).get("/healthz")
    assert r.status_code == 200
    assert r.json() == {
        "ok": True,
        "checks": {"data_writable": True, "disk_free": True, "ffmpeg": True},
    }
    assert (tmp_path / "data").is_dir()
    assert list((tmp_path / "data").iterdir()) == []  # probe file cleaned up


def test_healthz_503_without_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ffmpeg_available", lambda: False)
    r = make_client(tmp_path).get("/healthz")
    assert r.status_code == 503
    assert r.json()["checks"]["ffmpeg"] is False


def test_healthz_503_low_disk(tmp_path, ffmpeg_ok):
    r = make_client(tmp_path, HEALTHZ_MIN_FREE_MB=str(10**12)).get("/healthz")
    assert r.status_code == 503
    assert r.json()["checks"]["disk_free"] is False


def test_healthz_503_unwritable(tmp_path, ffmpeg_ok):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    client = TestClient(create_app(load_settings({"DATA_DIR": str(blocker / "data")})))
    r = client.get("/healthz")
    assert r.status_code == 503
    assert r.json()["checks"]["data_writable"] is False


@pytest.mark.parametrize("path", ["/", "/api/x", "/healthz", "/some/page"])
def test_security_headers(tmp_path, path, ffmpeg_ok):
    assert_security_headers(make_client(tmp_path).get(path))


def test_unknown_api_route_is_json_404(tmp_path):
    client = make_client(tmp_path)
    for method in ("get", "post", "delete"):
        r = getattr(client, method)("/api/does/not/exist")
        assert r.status_code == 404
        assert r.headers["content-type"].startswith("application/json")
        assert r.json() == {"error": "not_found"}


def test_placeholder_when_dist_missing(tmp_path):
    r = make_client(tmp_path).get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "<script" not in r.text and "<style" not in r.text and "style=" not in r.text


def test_spa_fallback_and_assets(tmp_path, dist):
    client = make_client(tmp_path, dist=dist)
    r = client.get("/projects/abc")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "SPA" in r.text
    assert r.headers["cache-control"] == "no-cache"

    a = client.get("/assets/app-abc123.js")
    assert a.status_code == 200
    assert a.text == "console.log(1)"
    assert "immutable" in a.headers["cache-control"]


def test_spa_blocks_path_traversal(tmp_path, dist):
    client = make_client(tmp_path, dist=dist)
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt"):
        r = client.get(path)
        assert "nope" not in r.text


def test_head_root(tmp_path):
    r = make_client(tmp_path).head("/")
    assert r.status_code == 200
    assert_security_headers(r)


def test_fake_providers_refused_on_railway():
    with pytest.raises(ConfigError):
        load_settings({"FAKE_PROVIDERS": "1", "RAILWAY_ENVIRONMENT": "production"})


def test_fake_providers_allowed_locally(tmp_path):
    s = load_settings({"FAKE_PROVIDERS": "true", "DATA_DIR": str(tmp_path)})
    assert s.fake_providers and not s.on_railway


def test_defaults_and_secrets_not_in_repr():
    s = load_settings({"ANTHROPIC_API_KEY": "sk-ant-SECRET", "SESSION_SECRET": "s3cr3t"})
    assert s.data_dir.name == ".data"
    assert (s.retention_hours, s.max_upload_mb, s.max_duration_s) == (168, 500, 180)
    assert s.monthly_cap_aud == 50.0
    assert s.claude_model == "claude-sonnet-5-5"
    assert "SECRET" not in repr(s) and "s3cr3t" not in repr(s)
    assert s.secrets_present()["ANTHROPIC_API_KEY"] is True
    assert load_settings({"RAILWAY_ENVIRONMENT": "production"}).data_dir.as_posix() == "/data"


def test_bad_int_raises():
    with pytest.raises(ConfigError):
        load_settings({"MAX_UPLOAD_MB": "lots"})
