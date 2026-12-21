"""Typed settings from environment variables: the single source of configuration.

Secrets are read here and kept out of ``repr()`` so they never end up in logs.
"""

from __future__ import annotations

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
    retention_hours: int = 24
    max_upload_mb: int = 500
    max_duration_s: int = 180
    monthly_cap_aud: float = 50.0
    fx_usd_aud_fallback: float = 1.55
    claude_model: str = "claude-sonnet-5-5"
    healthz_min_free_mb: int = 500
    fake_providers: bool = False
    on_railway: bool = False
    # Secrets: never logged (repr=False). Empty string = not set.
    app_password_hash: str = field(default="", repr=False)
    session_secret: str = field(default="", repr=False)
    assemblyai_api_key: str = field(default="", repr=False)
    anthropic_api_key: str = field(default="", repr=False)
    railway_api_token: str = field(default="", repr=False)

    def secrets_present(self) -> dict[str, bool]:
        """Which secrets are set (names only, safe to log)."""
        return {
            name: bool(getattr(self, name.lower())) for name in SECRET_NAMES
        }


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    on_railway = bool(env.get("RAILWAY_ENVIRONMENT", "").strip())
    fake = _bool(env, "FAKE_PROVIDERS")
    if fake and on_railway:
        raise ConfigError("FAKE_PROVIDERS must not be enabled on Railway")

    data_default = "/data" if on_railway else str(ROOT / ".data")
    data_dir = Path(env.get("DATA_DIR", "").strip() or data_default)
    web_dist = Path(env.get("WEB_DIST", "").strip() or ROOT / "web" / "dist")

    return Settings(
        data_dir=data_dir,
        web_dist=web_dist,
        retention_hours=_int(env, "RETENTION_HOURS", 24, minimum=1),
        max_upload_mb=_int(env, "MAX_UPLOAD_MB", 500, minimum=1),
        max_duration_s=_int(env, "MAX_DURATION_S", 180, minimum=1),
        monthly_cap_aud=_float(env, "MONTHLY_CAP_AUD", 50.0),
        fx_usd_aud_fallback=_float(env, "FX_USD_AUD_FALLBACK", 1.55),
        claude_model=env.get("CLAUDE_MODEL", "").strip() or "claude-sonnet-5-5",
        healthz_min_free_mb=_int(env, "HEALTHZ_MIN_FREE_MB", 500),
        fake_providers=fake,
        on_railway=on_railway,
        app_password_hash=env.get("APP_PASSWORD_HASH", ""),
        session_secret=env.get("SESSION_SECRET", ""),
        assemblyai_api_key=env.get("ASSEMBLYAI_API_KEY", ""),
        anthropic_api_key=env.get("ANTHROPIC_API_KEY", ""),
        railway_api_token=env.get("RAILWAY_API_TOKEN", ""),
    )
