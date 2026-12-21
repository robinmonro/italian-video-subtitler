"""B4: login, signed session cookie, display name, CSRF and login rate limit."""

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app.auth import COOKIE_NAME, clean_name, issue_token, read_token
from app.config import load_settings
from app.main import create_app
from app.ratelimit import RateLimiter

PASSWORD = "correct horse"
SECRET = "s" * 48
HASH = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(PASSWORD)
XREQ = {"X-Req": "1"}


def make_settings(tmp_path, **extra):
    env = {
        "DATA_DIR": str(tmp_path / "data"),
        "WEB_DIST": str(tmp_path / "nodist"),
        "APP_PASSWORD_HASH": HASH,
        "SESSION_SECRET": SECRET,
    }
    env.update(extra)
    return load_settings(env)


def make_client(tmp_path, **extra):
    return TestClient(
        create_app(make_settings(tmp_path, **extra)), base_url="https://testserver"
    )


def login(client, password=PASSWORD, headers=XREQ):
    return client.post("/api/login", json={"password": password}, headers=headers)


@pytest.fixture
def client(tmp_path):
    return make_client(tmp_path)


def test_wrong_password_401(client):
    r = login(client, "nope")
    assert r.status_code == 401
    assert r.json() == {"error": "wrong_password"}
    assert COOKIE_NAME not in client.cookies
    assert client.get("/api/me").json() == {"authenticated": False, "name": None}


def test_login_sets_cookie_and_me(client):
    r = login(client)
    assert r.status_code == 204
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE_NAME}=")
    for attr in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age=2592000"):
        assert attr.lower() in cookie.lower()
    assert "domain" not in cookie.lower()
    me = client.get("/api/me")
    assert me.json() == {"authenticated": True, "name": None}
    assert me.headers["cache-control"] == "no-store"


def test_unset_hash_always_fails(tmp_path, caplog):
    c = make_client(tmp_path, APP_PASSWORD_HASH="")
    assert login(c).status_code == 401
    assert "APP_PASSWORD_HASH is not set" in caplog.text


def test_tampered_cookie_401(tmp_path, client):
    login(client)
    token = client.cookies[COOKIE_NAME]
    body, sig = token.split(".")
    forged = issue_token(make_settings(tmp_path, SESSION_SECRET="x" * 48), "mallory")
    for bad in (
        body + "A." + sig,
        body + "." + sig[:-2] + ("AA" if not sig.endswith("AA") else "BB"),
        forged,
        "garbage",
        "",
    ):
        fresh = make_client(tmp_path)
        h = {**XREQ, "Cookie": f"{COOKIE_NAME}={bad}"}
        assert (
            fresh.put("/api/me", json={"name": "Robin"}, headers=h).status_code == 401
        )
        assert (
            fresh.get("/api/me", headers={"Cookie": f"{COOKIE_NAME}={bad}"}).json()[
                "authenticated"
            ]
            is False
        )


def test_expired_token_rejected(tmp_path):
    s = make_settings(tmp_path)
    token = issue_token(s, now=1_000)
    assert read_token(s, token, now=1_001) is not None
    assert read_token(s, token, now=1_000 + 30 * 24 * 3600) is None


def test_epoch_bump_invalidates(tmp_path, client):
    login(client)
    token = client.cookies[COOKIE_NAME]
    bumped = make_client(tmp_path, SESSION_EPOCH="2")
    h = {**XREQ, "Cookie": f"{COOKIE_NAME}={token}"}
    assert bumped.put("/api/me", json={"name": "Robin"}, headers=h).status_code == 401
    same = make_client(tmp_path)
    assert same.put("/api/me", json={"name": "Robin"}, headers=h).status_code == 200


def test_sixth_login_in_a_minute_429(client):
    for _ in range(5):
        assert login(client, "nope").status_code == 401
    r = login(client)
    assert r.status_code == 429
    assert r.json() == {"error": "rate_limited"}
    assert 1 <= int(r.headers["retry-after"]) <= 60


def test_token_bucket_refills():
    now = [0.0]
    rl = RateLimiter(clock=lambda: now[0])
    assert all(rl.check("login", "ip", 5, 60).allowed for _ in range(5))
    blocked = rl.check("login", "ip", 5, 60)
    assert not blocked.allowed and blocked.retry_after == 12
    assert rl.check("login", "other-ip", 5, 60).allowed
    now[0] = 12.0
    assert rl.check("login", "ip", 5, 60).allowed
    assert not rl.check("login", "ip", 5, 60).allowed


def test_post_without_xreq_403(client):
    r = login(client, headers={})
    assert r.status_code == 403
    assert r.json() == {"error": "csrf"}
    assert login(client, headers={"X-Req": "0"}).status_code == 403
    assert client.post("/api/logout").status_code == 403


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://testserver", "https://testserver:8443", "null"],
)
def test_foreign_origin_403(client, origin):
    assert login(client, headers={**XREQ, "Origin": origin}).status_code == 403


def test_same_origin_ok(client):
    assert (
        login(client, headers={**XREQ, "Origin": "https://testserver"}).status_code
        == 204
    )


def test_forwarded_proto_respected(tmp_path):
    # Production runs uvicorn --proxy-headers: the scheme comes from X-Forwarded-Proto.
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    app = ProxyHeadersMiddleware(create_app(make_settings(tmp_path)), trusted_hosts="*")
    c = TestClient(app, base_url="http://testserver")
    h = {**XREQ, "X-Forwarded-Proto": "https"}
    assert login(c, headers={**h, "Origin": "https://testserver"}).status_code == 204
    assert login(c, headers={**h, "Origin": "http://testserver"}).status_code == 403


def test_put_me_requires_session(client):
    assert (
        client.put("/api/me", json={"name": "Robin"}, headers=XREQ).status_code == 401
    )


@pytest.mark.parametrize(
    "name", ["", "   ", "x" * 31, "<script>", "a\nb", "a\tb", "...", "emoji 🙂", "a/b"]
)
def test_put_me_rejects_bad_names(client, name):
    login(client)
    r = client.put("/api/me", json={"name": name}, headers=XREQ)
    assert r.status_code == 422
    assert client.get("/api/me").json()["name"] is None


def test_put_me_sets_name_and_survives_relogin(client):
    login(client)
    r = client.put(
        "/api/me", json={"name": "  Niccolò   O'Brien-Smith_2.  "}, headers=XREQ
    )
    assert r.status_code == 200
    assert r.json() == {"authenticated": True, "name": "Niccolò O'Brien-Smith_2."}
    assert client.get("/api/me").json()["name"] == "Niccolò O'Brien-Smith_2."
    assert login(client).status_code == 204
    assert client.get("/api/me").json()["name"] == "Niccolò O'Brien-Smith_2."


def test_put_me_rejects_unknown_fields(client):
    login(client)
    r = client.put("/api/me", json={"name": "Robin", "admin": True}, headers=XREQ)
    assert r.status_code == 422


def test_logout_clears_cookie(client):
    login(client)
    r = client.post("/api/logout", headers=XREQ)
    assert r.status_code == 204
    assert "max-age=0" in r.headers["set-cookie"].lower()
    assert client.get("/api/me").json()["authenticated"] is False


def test_name_rules():
    assert clean_name("ROBIN") == "ROBIN"
    assert clean_name("田中 健") == "田中 健"
    assert clean_name(None) is None
    assert clean_name(42) is None


def test_require_name_dependency(tmp_path):
    from fastapi import Depends

    from app.auth import Session, require_name

    app = create_app(make_settings(tmp_path))

    @app.get("/needs-name")
    def needs_name(session: Session = Depends(require_name)):
        return {"key": session.owner_key}

    # Routes added after the SPA catch-all are shadowed, so move it to the front.
    app.router.routes.insert(0, app.router.routes.pop())
    c = TestClient(app, base_url="https://testserver")
    assert c.get("/needs-name").status_code == 401
    login(c)
    r = c.get("/needs-name")
    assert r.status_code == 409 and r.json() == {"error": "name_required"}
    c.put("/api/me", json={"name": "Robin"}, headers=XREQ)
    assert c.get("/needs-name").json() == {"key": "robin"}
