"""Typed settings from environment variables: the single source of configuration.

Secrets are read here and kept out of ``repr()`` so they never end up in logs.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SECRET_NAMES = (
    "APP_PASSWORD_HASH",
    "SESSION_SECRET",
    "ASSEMBLYAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "RAILWAY_API_TOKEN",
)

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"", "0", "false", "no", "off"}


class ConfigError(RuntimeError):
    """Invalid or unsafe configuration; raised at startup."""


# Claude list prices, USD per million tokens (Anthropic first-party API; claude-api skill
# model table, cached 2026-11-03; check https://platform.claude.com/docs/en/about-claude/pricing).
# cache_write = 5-minute TTL write (1.25x input). Override any of it with CLAUDE_PRICES_JSON,
# e.g. {"claude-sonnet-5-5": {"output": 11}}.
CLAUDE_PRICES: dict[str, dict[str, float]] = {
    "claude-sonnet-5-5": {
        "input": 2.00,
        "output": 10.00,
        "cache_write": 2.50,
        "cache_read": 0.10,
    },
    "claude-haiku-5-5": {
        "input": 0.10,
        "output": 0.50,
        "cache_write": 0.125,
        "cache_read": 0.01,
    },
    "claude-opus-5-5": {
        "input": 4.00,
        "output": 20.00,
        "cache_write": 5.00,
        "cache_read": 0.20,
    },
}
PRICE_KEYS = ("input", "output", "cache_write", "cache_read")


def load_claude_prices(
    env: Mapping[str, str] | None = None,
) -> dict[str, dict[str, float]]:
    """Built-in price table merged with the CLAUDE_PRICES_JSON override."""
    env = os.environ if env is None else env
    prices = {m: dict(p) for m, p in CLAUDE_PRICES.items()}
    raw = env.get("CLAUDE_PRICES_JSON", "").strip()
    if not raw:
        return prices
    try:
        override = json.loads(raw)
    except ValueError:
        raise ConfigError("CLAUDE_PRICES_JSON must be JSON") from None
    if not isinstance(override, dict):
        raise ConfigError("CLAUDE_PRICES_JSON must be an object keyed by model id")
    for model, rates in override.items():
        if not isinstance(rates, dict):
            raise ConfigError(f"CLAUDE_PRICES_JSON[{model!r}] must be an object")
        merged = prices.setdefault(model, {})
        for key, value in rates.items():
            if key not in PRICE_KEYS:
                raise ConfigError(f"CLAUDE_PRICES_JSON[{model!r}]: unknown key {key!r}")
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value < 0
            ):
                raise ConfigError(
                    f"CLAUDE_PRICES_JSON[{model!r}][{key!r}] must be a number >= 0"
                )
            merged[key] = float(value)
        missing = [k for k in PRICE_KEYS if k not in merged]
        if missing:
            raise ConfigError(f"CLAUDE_PRICES_JSON[{model!r}] is missing {missing}")
    return prices


def _int(env: Mapping[str, str], name: str, default: int, minimum: int = 0) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer") from None
    if value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}")
    return value


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number") from None
    if value <= 0:
        raise ConfigError(f"{name} must be > 0")
    return value


def _bool(env: Mapping[str, str], name: str) -> bool:
    raw = env.get(name, "").strip().lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise ConfigError(f"{name} must be true/false")


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    web_dist: Path
    retention_hours: float = 168.0  # fractional for smoke tests (D4: RETENTION_HOURS=0.05)
    max_upload_mb: int = 500
    upload_chunk_bytes: int = 8 * 1024 * 1024  # not env-configurable; tests shrink it
    max_duration_s: int = 180
    monthly_cap_aud: float = 50.0
    fx_usd_aud_fallback: float = 1.55
    hosting_usd_month: float = 5.0  # used when Railway usage can't be read (Hobby base)
    railway_project_id: str = ""  # RAILWAY_PROJECT_ID, injected by Railway at runtime
    claude_model: str = "claude-sonnet-5-5"
    claude_prices: dict[str, dict[str, float]] = field(
        default_factory=lambda: load_claude_prices({}), hash=False, compare=False
    )
    # AssemblyAI STT-3.7 $0.21/h + speaker diarization $0.02/h (pricing checked 2026-12-21).
    assemblyai_usd_per_hour: float = 0.23
    healthz_min_free_mb: int = 500
    disk_warn_used_mb: int = 4096
    disk_warn_free_mb: int = 1024
    janitor_interval_s: int = 3600
    fake_providers: bool = False
    on_railway: bool = False
    session_epoch: int = 1  # bump to revoke every session
    # Secrets: never logged (repr=False). Empty string = not set.
    app_password_hash: str = field(default="", repr=False)
    session_secret: str = field(default="", repr=False)
    assemblyai_api_key: str = field(default="", repr=False)
    anthropic_api_key: str = field(default="", repr=False)
    railway_api_token: str = field(default="", repr=False)

    def secrets_present(self) -> dict[str, bool]:
        """Which secrets are set (names only, safe to log)."""
        return {name: bool(getattr(self, name.lower())) for name in SECRET_NAMES}


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    on_railway = bool(env.get("RAILWAY_ENVIRONMENT", "").strip())
    fake = _bool(env, "FAKE_PROVIDERS")
    if fake and on_railway:
        raise ConfigError("FAKE_PROVIDERS must not be enabled on Railway")

    data_default = "/data" if on_railway else str(ROOT / ".data")
    data_dir = Path(env.get("DATA_DIR", "").strip() or data_default)
    web_dist = Path(env.get("WEB_DIST", "").strip() or ROOT / "web" / "dist")
    claude_model = env.get("CLAUDE_MODEL", "").strip() or "claude-sonnet-5-5"
    claude_prices = load_claude_prices(env)
    if claude_model not in claude_prices:
        raise ConfigError("CLAUDE_MODEL has no price; add it to CLAUDE_PRICES_JSON")

    return Settings(
        data_dir=data_dir,
        web_dist=web_dist,
        retention_hours=_float(env, "RETENTION_HOURS", 168.0),
        max_upload_mb=_int(env, "MAX_UPLOAD_MB", 500, minimum=1),
        max_duration_s=_int(env, "MAX_DURATION_S", 180, minimum=1),
        monthly_cap_aud=_float(env, "MONTHLY_CAP_AUD", 50.0),
        fx_usd_aud_fallback=_float(env, "FX_USD_AUD_FALLBACK", 1.55),
        hosting_usd_month=_float(env, "HOSTING_USD_MONTH", 5.0),
        railway_project_id=env.get("RAILWAY_PROJECT_ID", "").strip(),
        claude_model=claude_model,
        claude_prices=claude_prices,
        assemblyai_usd_per_hour=_float(env, "ASSEMBLYAI_USD_PER_HOUR", 0.23),
        healthz_min_free_mb=_int(env, "HEALTHZ_MIN_FREE_MB", 500),
        disk_warn_used_mb=_int(env, "DISK_WARN_USED_MB", 4096, minimum=1),
        disk_warn_free_mb=_int(env, "DISK_WARN_FREE_MB", 1024),
        janitor_interval_s=_int(env, "JANITOR_INTERVAL_S", 3600, minimum=60),
        fake_providers=fake,
        on_railway=on_railway,
        session_epoch=_int(env, "SESSION_EPOCH", 1, minimum=0),
        app_password_hash=env.get("APP_PASSWORD_HASH", ""),
        session_secret=env.get("SESSION_SECRET", ""),
        assemblyai_api_key=env.get("ASSEMBLYAI_API_KEY", ""),
        anthropic_api_key=env.get("ANTHROPIC_API_KEY", ""),
        railway_api_token=env.get("RAILWAY_API_TOKEN", ""),
    )
