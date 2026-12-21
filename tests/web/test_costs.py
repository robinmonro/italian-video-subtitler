"""B12: cost ledger, hosting/FX caches with fallbacks, reservations, cap, GET /api/costs."""

import json
import logging
import threading
from datetime import UTC, datetime

import httpx
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app import costs, db
from app.auth import ApiError
from app.config import load_settings
from app.main import create_app

PASSWORD = "correct horse"
HASH = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(PASSWORD)
TOKEN = "rw-secret-token-0123456789"
PROJECT = "proj-123"
XREQ = {"X-Req": "1"}


def ts(*args):
    return datetime(*args, tzinfo=UTC).timestamp()


NOW = ts(2026, 12, 15, 12)


def make_settings(tmp_path, **extra):
    env = {
        "DATA_DIR": str(tmp_path / "data"),
        "WEB_DIST": str(tmp_path / "nodist"),
        "APP_PASSWORD_HASH": HASH,
        "SESSION_SECRET": "s" * 48,
        "FX_USD_AUD_FALLBACK": "2.0",
        "MONTHLY_CAP_AUD": "50",
        "HOSTING_USD_MONTH": "5",
        "RAILWAY_API_TOKEN": TOKEN,
        "RAILWAY_PROJECT_ID": PROJECT,
    }
    env.update(extra)
    return load_settings(env)


@pytest.fixture
def settings(tmp_path):
    s = make_settings(tmp_path)
    db.init(s.data_dir)
    yield s
    db.close()


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------- ledger


def test_mtd_sums_record_and_direct_inserts_within_utc_month(settings):
    costs.record(
        "ann", None, "assemblyai", 180, 0.01, ts=ts(2026, 12, 1)
    )  # first instant
    costs.record("ann", None, "anthropic", 5000, 0.02, ts=ts(2026, 12, 31, 23, 59, 59))
    with db.tx() as conn:  # another module writing the ledger directly
        conn.execute(
            "INSERT INTO cost_events (ts, owner, provider, units, usd) VALUES (?,?,?,?,?)",
            (NOW, "bob", "anthropic", 1, 0.5),
        )
    costs.record("ann", None, "assemblyai", 1, 9.0, ts=ts(2026, 11, 30, 23, 59, 59))
    costs.record("ann", None, "assemblyai", 1, 9.0, ts=ts(2027, 1, 1))
    by = costs.mtd_by_provider(NOW)
    assert by == {"assemblyai": pytest.approx(0.01), "anthropic": pytest.approx(0.52)}
    assert costs.month_bounds(ts(2026, 12, 31, 23, 59, 59))[2] == "2026-12"
    assert costs.month_bounds(ts(2027, 1, 1))[2] == "2027-01"


# --------------------------------------------------------------------------- hosting


def test_hosting_customer_usage_success_and_hobby_floor(settings):
    seen = []

    def handler(req):
        seen.append(req)
        assert str(req.url) == costs.RAILWAY_URL
        assert req.headers["authorization"] == f"Bearer {TOKEN}"
        body = json.loads(req.content)
        assert "currentUsage" in body["query"]
        assert body["variables"] == {"projectId": PROJECT}
        usage = 7.25 if len(seen) == 1 else 3.0
        return httpx.Response(
            200,
            json={
                "data": {
                    "project": {"workspace": {"customer": {"currentUsage": usage}}}
                }
            },
        )

    with client_for(handler) as c:
        assert costs.refresh_hosting(settings, c, NOW) == 7.25
        assert costs.hosting_usd(settings, NOW) == 7.25
        assert costs.kv_get(costs.KV_HOSTING)["source"] == "customer"
        costs.refresh_hosting(settings, c, NOW)
    assert costs.hosting_usd(settings, NOW) == costs.HOBBY_BASE_USD  # max($5, usage)


def test_hosting_falls_back_to_usage_times_unit_prices(settings):
    calls = []

    def handler(req):
        body = json.loads(req.content)
        kind = "customer" if "currentUsage" in body["query"] else "usage"
        auth = "project" if "project-access-token" in req.headers else "bearer"
        calls.append((kind, auth))
        if kind == "customer":
            return httpx.Response(200, json={"errors": [{"message": "Not Authorized"}]})
        if auth == "bearer":
            return httpx.Response(401, json={})
        assert req.headers["project-access-token"] == TOKEN
        assert body["variables"]["startDate"] == "2026-12-01T00:00:00Z"
        rows = [
            {"measurement": "CPU_USAGE", "value": 10000.0},
            {"measurement": "MEMORY_USAGE_GB", "value": 20000.0},
            {"measurement": "NETWORK_TX_GB", "value": 2.0},
            {"measurement": "DISK_USAGE_GB", "value": 0.0},
        ]
        return httpx.Response(200, json={"data": {"usage": rows}})

    with client_for(handler) as c:
        usd = costs.refresh_hosting(settings, c, NOW)
    assert calls == [("customer", "bearer"), ("usage", "bearer"), ("usage", "project")]
    assert usd == pytest.approx(10000 * 0.000463 + 20000 * 0.000231 + 2 * 0.05)
    assert costs.hosting_usd(settings, NOW) == pytest.approx(usd)
    assert costs.kv_get(costs.KV_HOSTING)["source"] == "usage/project"


def test_hosting_error_falls_back_and_token_never_logged(settings, caplog):
    def handler(req):
        return httpx.Response(500, text=f"boom {TOKEN}")

    caplog.set_level(logging.DEBUG)
    with client_for(handler) as c:
        assert costs.refresh_hosting(settings, c, NOW) is None
    assert costs.hosting_usd(settings, NOW) == settings.hosting_usd_month
    assert "Railway usage unavailable" in caplog.text
    assert TOKEN not in caplog.text

    def raises(req):
        raise httpx.ConnectTimeout(f"timeout {req.headers['authorization']}")

    with client_for(raises) as c:
        assert costs.refresh_hosting(settings, c, NOW) is None
    assert TOKEN not in caplog.text


def test_hosting_skipped_without_token_and_stale_month_ignored(tmp_path, settings):
    no_token = make_settings(tmp_path, RAILWAY_API_TOKEN="")

    def handler(req):  # pragma: no cover - must not be called
        raise AssertionError("network used without a token")

    with client_for(handler) as c:
        assert costs.refresh_hosting(no_token, c, NOW) is None
    costs.kv_put(costs.KV_HOSTING, {"usd": 12.0, "month": "2026-11", "fetched_at": NOW})
    assert costs.hosting_usd(settings, NOW) == settings.hosting_usd_month


# --------------------------------------------------------------------------- FX


def test_fx_success_cached_then_failure_keeps_cache(settings):
    assert costs.fx_rate(settings) == 2.0  # fallback before any fetch

    def ok(req):
        assert req.url.params["from"] == "USD" and req.url.params["to"] == "AUD"
        return httpx.Response(200, json={"base": "USD", "rates": {"AUD": 1.6123}})

    with client_for(ok) as c:
        assert costs.refresh_fx(settings, c, NOW) == 1.6123
    assert costs.fx_rate(settings) == 1.6123

    with client_for(lambda req: httpx.Response(503)) as c:
        assert costs.refresh_fx(settings, c, NOW) is None
    assert costs.fx_rate(settings) == 1.6123


def test_fx_failure_uses_fallback(settings, caplog):
    for handler in (
        lambda req: httpx.Response(500),
        lambda req: httpx.Response(200, json={"rates": {"AUD": 0}}),
        lambda req: httpx.Response(200, text="not json"),
    ):
        with client_for(handler) as c:
            assert costs.refresh_fx(settings, c, NOW) is None
    assert costs.fx_rate(settings) == settings.fx_usd_aud_fallback
    assert "fx: USD->AUD refresh failed" in caplog.text


def test_refresher_tick_schedules_polls(settings):
    hits = {"fx": 0, "railway": 0}

    def handler(req):
        if req.url.host == "api.frankfurter.app":
            hits["fx"] += 1
            return httpx.Response(200, json={"rates": {"AUD": 1.5}})
        hits["railway"] += 1
        return httpx.Response(
            200,
            json={
                "data": {"project": {"workspace": {"customer": {"currentUsage": 6.0}}}}
            },
        )

    r = costs.CostRefresher(settings, transport=httpx.MockTransport(handler))
    r.tick(NOW)
    r.tick(NOW + 60)  # nothing due
    assert hits == {"fx": 1, "railway": 1}
    r.tick(NOW + costs.HOSTING_POLL_S)
    assert hits == {"fx": 1, "railway": 2}
    r.tick(NOW + costs.FX_POLL_S)
    assert hits["fx"] == 2
    assert costs.fx_rate(settings) == 1.5 and costs.hosting_usd(settings, NOW) == 6.0


def test_refresher_disabled_with_fake_providers(tmp_path):
    r = costs.CostRefresher(make_settings(tmp_path, FAKE_PROVIDERS="1"))
    r.start()
    assert r._thread is None
    r.stop()


# --------------------------------------------------------------------------- budget


def test_ensure_budget_402_at_cap(settings):
    # cap A$50 at fx 2.0 = US$25; hosting fallback US$5 -> US$20 headroom
    costs.ensure_budget(settings, 19.99, NOW)
    with pytest.raises(ApiError) as exc:
        costs.ensure_budget(settings, 20.0, NOW)
    assert exc.value.status_code == 402 and exc.value.error == "budget_reached"
    costs.record("ann", None, "anthropic", 1, 15.0, ts=NOW)
    costs.ensure_budget(settings, 4.99, NOW)
    with pytest.raises(ApiError):
        costs.ensure_budget(settings, 5.0, NOW)


def test_reservations_block_overshoot_and_release(settings):
    with costs.reserve(12.0, settings, NOW):
        assert costs.reserved_usd() == 12.0
        with pytest.raises(ApiError) as exc, costs.reserve(8.0, settings, NOW):
            pass
        assert exc.value.status_code == 402
        assert costs.reserved_usd() == 12.0
    assert costs.reserved_usd() == 0.0
    with pytest.raises(RuntimeError), costs.reserve(8.0, settings, NOW):
        raise RuntimeError("job failed")
    assert costs.reserved_usd() == 0.0  # released on failure too
    with costs.reserve(19.0, settings, NOW):
        pass


def test_concurrent_reservations_cannot_overshoot(settings):
    # US$20 headroom, US$3 each -> at most 6 may hold a reservation at once
    gate = threading.Barrier(10)
    release = threading.Event()
    results = []

    def job():
        gate.wait()
        try:
            with costs.reserve(3.0, settings, NOW):
                results.append("ok")
                release.wait(5)
        except ApiError as e:
            results.append(e.error)

    threads = [threading.Thread(target=job) for _ in range(10)]
    for t in threads:
        t.start()
    for _ in range(200):
        if len(results) == 10:
            break
        threading.Event().wait(0.01)
    assert results.count("ok") == 6 and results.count("budget_reached") == 4
    release.set()
    for t in threads:
        t.join()
    assert costs.reserved_usd() == 0.0


def test_estimates(settings):
    three_min = costs.estimate_upload_usd(settings, duration_s=180)
    assert 0.02 < three_min <= 0.08  # plan: <= US$0.08 per 3-minute video
    assert costs.estimate_upload_usd(settings) == pytest.approx(three_min)  # assume max
    assert costs.estimate_upload_usd(settings, size_bytes=10**12) == pytest.approx(
        three_min
    )
    assert costs.estimate_upload_usd(settings, size_bytes=5_000_000) < three_min
    assert costs.estimate_render_usd(settings) == 0.0


# --------------------------------------------------------------------------- GET /api/costs


def test_api_costs_requires_session_and_shape(tmp_path):
    app = create_app(make_settings(tmp_path, RAILWAY_API_TOKEN=""))
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/costs").status_code == 401
        assert (
            client.post(
                "/api/login", json={"password": PASSWORD}, headers=XREQ
            ).status_code
            == 204
        )
        r = client.get("/api/costs")
        assert r.status_code == 200
        assert r.headers["cache-control"] == "no-store"
        body = r.json()
        assert set(body) == {
            "month",
            "cap_aud",
            "hosting",
            "transcription",
            "translation",
            "total",
            "pct",
            "blocked",
            "as_of",
        }
        assert body["month"] == datetime.now(UTC).strftime("%Y-%m")
        assert body["hosting"] == 10.0 and body["total"] == 10.0 and body["pct"] == 20
        assert body["blocked"] is False and isinstance(body["pct"], int)


def test_api_costs_80_and_100_percent(tmp_path):
    app = create_app(make_settings(tmp_path, RAILWAY_API_TOKEN=""))
    with TestClient(app, base_url="https://testserver") as client:
        client.post("/api/login", json={"password": PASSWORD}, headers=XREQ)
        costs.record("ann", None, "assemblyai", 3600, 5.0)
        costs.record("ann", None, "anthropic", 1000, 10.0)
        body = client.get("/api/costs").json()
        assert body | {"month": None, "as_of": None} == {
            "month": None,
            "as_of": None,
            "cap_aud": 50.0,
            "hosting": 10.0,
            "transcription": 10.0,
            "translation": 20.0,
            "total": 40.0,
            "pct": 80,
            "blocked": False,
        }
        costs.record("ann", None, "anthropic", 1000, 4.999)
        body = client.get("/api/costs").json()
        assert body["total"] == 50.0 and body["pct"] == 99 and body["blocked"] is False
        costs.record("ann", None, "anthropic", 1000, 0.001)
        body = client.get("/api/costs").json()
        assert body["translation"] == 30.0 and body["total"] == 50.0
        assert body["pct"] == 100 and body["blocked"] is True
