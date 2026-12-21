"""In-memory token-bucket rate limiter (single process, so in-memory is enough).

Usage: ``limiter_for(request.app).check("login", ip, rate=5, per=60)``.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

MAX_BUCKETS = 10_000


@dataclass
class _Bucket:
    tokens: float
    updated: float


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after: int = 0  # whole seconds until one token is available


class RateLimiter:
    """Buckets keyed by (bucket name, key). Each holds ``rate`` tokens, refilled over ``per`` s."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._buckets: dict[tuple[str, str], _Bucket] = {}
        self._lock = threading.Lock()

    def check(self, name: str, key: str, rate: int, per: float) -> Decision:
        now = self._clock()
        refill = rate / per  # tokens per second
        with self._lock:
            bucket = self._buckets.get((name, key))
            if bucket is None:
                if len(self._buckets) >= MAX_BUCKETS:
                    self._prune(now, refill, rate)
                bucket = self._buckets[(name, key)] = _Bucket(float(rate), now)
            else:
                elapsed = max(0.0, now - bucket.updated)
                bucket.tokens = min(float(rate), bucket.tokens + elapsed * refill)
                bucket.updated = now
            if bucket.tokens >= 1.0:
                bucket.tokens -= 1.0
                return Decision(True)
            return Decision(False, max(1, math.ceil((1.0 - bucket.tokens) / refill)))

    def _prune(self, now: float, refill: float, rate: int) -> None:
        """Drop buckets that would be full again; if still too many, drop everything."""
        full = [
            k
            for k, b in self._buckets.items()
            if b.tokens + (now - b.updated) * refill >= rate
        ]
        for k in full:
            del self._buckets[k]
        if len(self._buckets) >= MAX_BUCKETS:
            self._buckets.clear()

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


def limiter_for(app) -> RateLimiter:
    """One limiter per app instance (kept on ``app.state``)."""
    limiter = getattr(app.state, "rate_limiter", None)
    if limiter is None:
        limiter = app.state.rate_limiter = RateLimiter()
    return limiter


def client_ip(request) -> str:
    """Client IP; uvicorn --proxy-headers already resolved X-Forwarded-For."""
    return request.client.host if request.client else "unknown"
