"""Cost ledger, month-to-date totals, hosting + FX caches, budget reservations (plan §6).

* ``record()`` writes a ``cost_events`` row; totals sum *every* row in the UTC month, so rows
  INSERTed directly by other modules count too. Providers: ``assemblyai`` (transcription),
  ``anthropic`` (translation); anything else is added to the total only.
* Hosting and FX are fetched by ``CostRefresher`` (a daemon thread started in the FastAPI
  lifespan) and cached in ``kv``. Request handlers only read the cache; they never touch the
  network. Every network failure falls back silently (one warning, no secrets logged).
* ``reserve()`` / ``ensure_budget()`` stop concurrent jobs from overshooting ``MONTHLY_CAP_AUD``.

Railway (hosting), checked 2026-12-21:
  - Endpoint and token headers: https://docs.railway.com/integrations/api and
    https://docs.railway.com/integrations/api/graphql-overview (account/workspace tokens use
    ``Authorization: Bearer``; project tokens use ``Project-Access-Token``).
  - Query names/args were checked by introspecting the live schema at
    https://backboard.railway.com/graphql/v2 (``Query.project(id)`` -> ``Project.workspace`` ->
    ``Workspace.customer`` -> ``Customer.currentUsage: Float!``;
    ``Query.usage(projectId, startDate, endDate, measurements: [MetricMeasurement!]!)`` ->
    ``[AggregatedUsage {measurement, value}]``). Both queries below pass live validation
    (unauthenticated they fail with "Not Authorized", not a validation error). They have not been
    run with a real token.
  - Unit prices (fallback when only raw usage is readable): https://docs.railway.com/reference/pricing/plans
    ($0.000463/vCPU-min, $0.000231/GB-min RAM, $0.05/GB egress, $0.000003472/GB-min volume;
    Hobby $5/month incl. $5 usage). The units of ``usage`` values (CPU in vCPU-minutes, memory and
    disk in GB-minutes) are an assumption: Railway does not document them
    (https://station.railway.com/questions/is-there-a-way-to-access-per-project-cdf37adc).
FX: https://api.frankfurter.app/latest?from=USD&to=AUD (ECB reference rates), refreshed daily.
"""

from __future__ import annotations

import itertools
import json
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import httpx

from app import db
from app.auth import ApiError
from app.config import Settings

log = logging.getLogger("app.costs")

PROVIDER_TRANSCRIPTION = "assemblyai"
PROVIDER_TRANSLATION = "anthropic"

KV_FX = "costs.fx"
KV_HOSTING = "costs.hosting"

HOBBY_BASE_USD = 5.0
HOSTING_POLL_S = 15 * 60
FX_POLL_S = 24 * 3600
FX_RETRY_S = 3600
TICK_S = 60
STARTUP_DELAY_S = 5.0
HTTP_TIMEOUT = httpx.Timeout(5.0, connect=3.0)

RAILWAY_URL = "https://backboard.railway.com/graphql/v2"
FX_URL = "https://api.frankfurter.app/latest"
FX_PARAMS = {"from": "USD", "to": "AUD"}

Q_CUSTOMER_USAGE = """query HostingUsage($projectId: String!) {
  project(id: $projectId) { workspace { customer { currentUsage billingPeriod { start end } } } }
}"""
Q_PROJECT_USAGE = """query ProjectUsage($projectId: String!, $startDate: DateTime!, $measurements: [MetricMeasurement!]!) {
  usage(projectId: $projectId, startDate: $startDate, measurements: $measurements) { measurement value }
}"""
# USD per unit of each ``usage`` measurement (see module docstring for sources/assumptions).
RAILWAY_UNIT_USD = {
    "CPU_USAGE": 0.000463,  # vCPU-minute
    "MEMORY_USAGE_GB": 0.000231,  # GB-minute
    "NETWORK_TX_GB": 0.05,  # GB egress
    "DISK_USAGE_GB": 0.000003472222222,  # GB-minute (volume)
}

# Upload estimate: ASR + one translation pass, with headroom.
ESTIMATE_SAFETY = 1.5
TRANSLATE_FIXED_IN_TOKENS = 3000  # system prompt + glossary
TRANSLATE_IN_TOKENS_PER_MIN = 800
TRANSLATE_OUT_TOKENS_PER_MIN = 900
ASSUMED_BYTES_PER_S = (
    500_000  # low bitrate guess -> long duration -> conservative estimate
)


# --------------------------------------------------------------------------- ledger


def record(
    owner: str,
    project_id: str | None,
    provider: str,
    units: float,
    usd: float,
    ts: float | None = None,
) -> None:
    """Append one ``cost_events`` row."""
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO cost_events (ts, owner, project_id, provider, units, usd)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                time.time() if ts is None else ts,
                owner,
                project_id,
                provider,
                units,
                usd,
            ),
        )


def month_bounds(now: float | None = None) -> tuple[float, float, str]:
    """(start_ts, end_ts, 'YYYY-MM') of the UTC calendar month containing ``now``."""
    dt = datetime.fromtimestamp(time.time() if now is None else now, UTC)
    start = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start.timestamp(), end.timestamp(), start.strftime("%Y-%m")


def mtd_by_provider(now: float | None = None) -> dict[str, float]:
    """USD per provider for the current UTC month (all rows, however they were written)."""
    start, end, _ = month_bounds(now)
    rows = db.connect().execute(
        "SELECT provider, SUM(usd) AS usd FROM cost_events WHERE ts >= ? AND ts < ?"
        " GROUP BY provider",
        (start, end),
    )
    return {r["provider"]: float(r["usd"] or 0.0) for r in rows}


# --------------------------------------------------------------------------- kv cache


def kv_get(key: str) -> dict[str, Any] | None:
    row = db.connect().execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    try:
        value = json.loads(row["value"])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def kv_put(key: str, value: dict[str, Any], now: float | None = None) -> None:
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO kv (key, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (key, json.dumps(value), time.time() if now is None else now),
        )


def fx_rate(settings: Settings) -> float:
    """Cached USD->AUD rate (any age beats the fallback), else ``FX_USD_AUD_FALLBACK``."""
    cached = kv_get(KV_FX)
    rate = cached.get("rate") if cached else None
    if isinstance(rate, (int, float)) and rate > 0:
        return float(rate)
    return settings.fx_usd_aud_fallback


def hosting_usd(settings: Settings, now: float | None = None) -> float:
    """max(Hobby base, cached Railway usage this month), else ``HOSTING_USD_MONTH``."""
    cached = kv_get(KV_HOSTING)
    _, _, month = month_bounds(now)
    usd = cached.get("usd") if cached else None
    if cached and cached.get("month") == month and isinstance(usd, (int, float)):
        return max(HOBBY_BASE_USD, float(usd))
    return settings.hosting_usd_month


# --------------------------------------------------------------------------- network refresh


def refresh_fx(
    settings: Settings, client: httpx.Client, now: float | None = None
) -> float | None:
    """Fetch USD->AUD and cache it; None (and a warning) on any failure."""
    try:
        r = client.get(FX_URL, params=FX_PARAMS, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        rate = float(r.json()["rates"]["AUD"])
        if not 0.5 < rate < 5.0:
            raise ValueError("implausible rate")
    except Exception as exc:  # noqa: BLE001 - any failure falls back
        log.warning(
            "fx: USD->AUD refresh failed (%s); using cached/fallback",
            type(exc).__name__,
        )
        return None
    kv_put(
        KV_FX, {"rate": rate, "fetched_at": time.time() if now is None else now}, now
    )
    return rate


class _RailwayError(Exception):
    pass


def _railway_post(
    client: httpx.Client, headers: dict[str, str], query: str, variables: dict[str, Any]
) -> dict[str, Any]:
    r = client.post(
        RAILWAY_URL,
        json={"query": query, "variables": variables},
        headers=headers,
        timeout=HTTP_TIMEOUT,
    )
    if r.status_code != 200:
        raise _RailwayError(f"HTTP {r.status_code}")
    body = r.json()
    if body.get("errors") or not body.get("data"):
        raise _RailwayError("GraphQL errors")
    return body["data"]


def fetch_railway_usd(
    settings: Settings, client: httpx.Client, now: float | None = None
) -> tuple[float, str]:
    """Railway usage so far this month in USD, and how it was read.

    1. Bearer (account/workspace token): ``Customer.currentUsage`` (billed USD, billing period).
    2. Raw ``usage`` x unit prices, with Bearer then with ``Project-Access-Token``.
    Raises ``_RailwayError`` if all fail. Never includes the token in an exception message.
    """
    token = settings.railway_api_token
    pid = settings.railway_project_id
    start, _, _ = month_bounds(now)
    start_iso = datetime.fromtimestamp(start, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    bearer = {"Authorization": f"Bearer {token}"}
    project = {"Project-Access-Token": token}
    usage_vars = {
        "projectId": pid,
        "startDate": start_iso,
        "measurements": list(RAILWAY_UNIT_USD),
    }
    errors: list[str] = []
    try:
        data = _railway_post(client, bearer, Q_CUSTOMER_USAGE, {"projectId": pid})
        return float(
            data["project"]["workspace"]["customer"]["currentUsage"]
        ), "customer"
    except (_RailwayError, httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        errors.append(
            f"customer:{exc if isinstance(exc, _RailwayError) else type(exc).__name__}"
        )
    for name, headers in (("bearer", bearer), ("project", project)):
        try:
            data = _railway_post(client, headers, Q_PROJECT_USAGE, usage_vars)
            usd = sum(
                float(row["value"]) * RAILWAY_UNIT_USD.get(row["measurement"], 0.0)
                for row in data["usage"]
            )
            return usd, f"usage/{name}"
        except (_RailwayError, httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            errors.append(
                f"usage/{name}:{exc if isinstance(exc, _RailwayError) else type(exc).__name__}"
            )
    raise _RailwayError("; ".join(errors))


def refresh_hosting(
    settings: Settings, client: httpx.Client, now: float | None = None
) -> float | None:
    """Poll Railway and cache this month's usage; None if skipped or failed."""
    if not settings.railway_api_token or not settings.railway_project_id:
        return None
    now = time.time() if now is None else now
    try:
        usd, source = fetch_railway_usd(settings, client, now)
    except Exception as exc:  # noqa: BLE001 - any failure falls back
        detail = str(exc) if isinstance(exc, _RailwayError) else type(exc).__name__
        log.warning("hosting: Railway usage unavailable (%s); using fallback", detail)
        return None
    _, _, month = month_bounds(now)
    kv_put(
        KV_HOSTING,
        {"usd": usd, "month": month, "source": source, "fetched_at": now},
        now,
    )
    return usd


class CostRefresher:
    """Daemon thread: FX daily, Railway usage every 15 min. Disabled with FAKE_PROVIDERS."""

    def __init__(
        self, settings: Settings, transport: httpx.BaseTransport | None = None
    ):
        self.settings = settings
        self.transport = transport
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_fx = 0.0
        self._next_hosting = 0.0

    def _seed_from_cache(self) -> None:
        fx = kv_get(KV_FX) or {}
        hosting = kv_get(KV_HOSTING) or {}
        self._next_fx = float(fx.get("fetched_at") or 0) + FX_POLL_S
        self._next_hosting = float(hosting.get("fetched_at") or 0) + HOSTING_POLL_S

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        due_fx = now >= self._next_fx
        due_hosting = now >= self._next_hosting and bool(
            self.settings.railway_api_token and self.settings.railway_project_id
        )
        if not (due_fx or due_hosting):
            return
        with httpx.Client(transport=self.transport, timeout=HTTP_TIMEOUT) as client:
            if due_fx:
                ok = refresh_fx(self.settings, client, now) is not None
                self._next_fx = now + (FX_POLL_S if ok else FX_RETRY_S)
            if due_hosting:
                refresh_hosting(self.settings, client, now)
                self._next_hosting = now + HOSTING_POLL_S

    def _loop(self) -> None:
        try:
            if self._stop.wait(STARTUP_DELAY_S):
                return
            self._seed_from_cache()
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception:
                    log.exception("cost refresh failed")
                self._stop.wait(TICK_S)
        finally:
            db.close()

    def start(self) -> None:
        if self._thread is not None or self.settings.fake_providers:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="costs", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None


# --------------------------------------------------------------------------- budget

_lock = threading.RLock()
_reserved: dict[int, float] = {}
_ids = itertools.count(1)


def reserved_usd() -> float:
    with _lock:
        return sum(_reserved.values())


def mtd_total_usd(settings: Settings, now: float | None = None) -> float:
    return sum(mtd_by_provider(now).values()) + hosting_usd(settings, now)


def ensure_budget(
    settings: Settings, estimate_usd: float, now: float | None = None
) -> None:
    """Raise 402 ``budget_reached`` if MTD + reservations + estimate would reach the cap."""
    with _lock:
        total_usd = (
            mtd_total_usd(settings, now) + reserved_usd() + max(0.0, estimate_usd)
        )
        if total_usd * fx_rate(settings) >= settings.monthly_cap_aud:
            raise ApiError(402, "budget_reached")


@contextmanager
def reserve(
    estimate_usd: float, settings: Settings | None = None, now: float | None = None
) -> Iterator[None]:
    """Hold ``estimate_usd`` against the cap until the block exits (success or failure).

    With ``settings``, ``ensure_budget`` runs atomically with the reservation, so two
    concurrent jobs can't both pass the check and overshoot together.
    """
    with _lock:
        if settings is not None:
            ensure_budget(settings, estimate_usd, now)
        rid = next(_ids)
        _reserved[rid] = max(0.0, estimate_usd)
    try:
        yield
    finally:
        with _lock:
            _reserved.pop(rid, None)


def estimate_translation_usd(settings: Settings, duration_s: float) -> float:
    prices = settings.claude_prices[settings.claude_model]
    minutes = max(0.0, duration_s) / 60
    tokens_in = TRANSLATE_FIXED_IN_TOKENS + TRANSLATE_IN_TOKENS_PER_MIN * minutes
    tokens_out = TRANSLATE_OUT_TOKENS_PER_MIN * minutes
    return (tokens_in * prices["input"] + tokens_out * prices["output"]) / 1e6


def estimate_upload_usd(
    settings: Settings, duration_s: float | None = None, size_bytes: int | None = None
) -> float:
    """ASR + translation for one video, with headroom. Without a duration, guess from size
    (low bitrate -> long), capped at ``MAX_DURATION_S``; with neither, assume the max."""
    if duration_s is None:
        if size_bytes:
            duration_s = min(settings.max_duration_s, size_bytes / ASSUMED_BYTES_PER_S)
        else:
            duration_s = settings.max_duration_s
    asr = max(0.0, duration_s) / 3600 * settings.assemblyai_usd_per_hour
    return (asr + estimate_translation_usd(settings, duration_s)) * ESTIMATE_SAFETY


def estimate_render_usd(settings: Settings | None = None) -> float:
    """Renders are compute only (already in hosting)."""
    return 0.0


# --------------------------------------------------------------------------- summary


def summary(settings: Settings, now: float | None = None) -> dict[str, Any]:
    """Body of GET /api/costs (AUD, cents)."""
    now = time.time() if now is None else now
    fx = fx_rate(settings)
    by = mtd_by_provider(now)
    hosting = hosting_usd(settings, now)
    total_usd = sum(by.values()) + hosting
    cap = settings.monthly_cap_aud
    total_aud = total_usd * fx
    _, _, month = month_bounds(now)
    return {
        "month": month,
        "cap_aud": round(cap, 2),
        "hosting": round(hosting * fx, 2),
        "transcription": round(by.get(PROVIDER_TRANSCRIPTION, 0.0) * fx, 2),
        "translation": round(by.get(PROVIDER_TRANSLATION, 0.0) * fx, 2),
        "total": round(total_aud, 2),
        "pct": int(total_aud / cap * 100 + 1e-9),
        "blocked": (total_usd + reserved_usd()) * fx >= cap,
        "as_of": datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
