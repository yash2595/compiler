"""Shared security helpers: production mode, rate/concurrency limiting
for the batch judge endpoints, failed-login limiting and CSV
formula-injection escaping.

One shared limiter covers BOTH the streaming engine and the batch
endpoints (/api/run, /api/submit, /api/custom, contest submit), so
alternating between them cannot double the 30/minute + 2-concurrent
caps. API-key callers are bucketed by client IP — a MyLAT exam server
calling for many candidates shares one bucket, so raise
CODEARENA_RATE_LIMIT / CODEARENA_MAX_CONCURRENT for that deployment.
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from typing import Iterator

# Batch judge admission control (same defaults as the streaming engine).
BATCH_RATE_LIMIT_PER_MINUTE = int(os.environ.get("CODEARENA_RATE_LIMIT", "30"))
BATCH_MAX_CONCURRENT = int(os.environ.get("CODEARENA_MAX_CONCURRENT", "2"))
# Failed logins per IP per minute before further attempts get 429.
# Only *failures* count: a classroom behind one NAT IP must not lock
# itself out by logging in successfully, while password guessing is
# still throttled.
LOGIN_FAILURE_LIMIT_PER_MINUTE = int(
    os.environ.get("CODEARENA_LOGIN_RATE_LIMIT", "10"))


def is_production() -> bool:
    """True when CODEARENA_ENV=production (set this on Render / any
    HTTPS deployment). Read dynamically so cookie/HSTS behaviour always
    matches the current environment; docs/openapi are disabled at app
    construction time from the same check (see app/main.py)."""
    return os.environ.get("CODEARENA_ENV", "").strip().lower() in (
        "production", "prod")


class RateLimitExceeded(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.status_code = 429
        self.message = message


class _Limiter:
    """Thread-safe sliding-window rate + in-flight concurrency limiter.

    The batch endpoints run in FastAPI's threadpool, so all state is
    guarded by one lock and check-and-acquire is atomic.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}
        self._active: dict[str, int] = {}

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
            self._active.clear()

    @contextmanager
    def slot(self, key: str, *, rate_limit: int, max_concurrent: int,
             window_seconds: float = 60.0) -> Iterator[None]:
        now = time.monotonic()
        with self._lock:
            active = self._active.get(key, 0)
            if active >= max_concurrent:
                raise RateLimitExceeded(
                    f"Too many running executions (max {max_concurrent}). "
                    "Wait for one to finish first.")
            window = [t for t in self._hits.get(key, [])
                      if now - t < window_seconds]
            if len(window) >= rate_limit:
                self._hits[key] = window
                raise RateLimitExceeded(
                    f"Rate limit reached ({rate_limit} runs/minute). "
                    "Wait a moment and try again.")
            window.append(now)
            self._hits[key] = window
            self._active[key] = active + 1
        try:
            yield
        finally:
            with self._lock:
                remaining = self._active.get(key, 1) - 1
                if remaining > 0:
                    self._active[key] = remaining
                else:
                    self._active.pop(key, None)

    # -- failed-login tracking (same sliding window, no concurrency) --
    def check_failures(self, key: str, *, limit: int,
                       window_seconds: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            window = [t for t in self._hits.get(key, [])
                      if now - t < window_seconds]
            self._hits[key] = window
            if len(window) >= limit:
                raise RateLimitExceeded(
                    "Too many failed login attempts. "
                    "Wait a minute and try again.")

    def record_failure(self, key: str,
                       window_seconds: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            window = [t for t in self._hits.get(key, [])
                      if now - t < window_seconds]
            window.append(now)
            self._hits[key] = window


judge_limiter = _Limiter()
login_limiter = _Limiter()


def actor_key(request, user) -> str:
    """Rate-limit identity: the logged-in user when there is one,
    otherwise the client IP (API-key / anonymous callers)."""
    if user is not None:
        return f"user:{user['id']}"
    host = request.client.host if getattr(request, "client", None) else "unknown"
    return f"ip:{host}"


@contextmanager
def judge_slot_key(key: str) -> Iterator[None]:
    """Admission control for one judging call under an explicit
    bucket key. Raises RateLimitExceeded (429) when over the rate or
    concurrency cap."""
    with judge_limiter.slot(
            key,
            rate_limit=BATCH_RATE_LIMIT_PER_MINUTE,
            max_concurrent=BATCH_MAX_CONCURRENT):
        yield


def judge_slot(request, user):
    """Admission control for one batch judging call (see judge_slot_key)."""
    return judge_slot_key(actor_key(request, user))


def check_login_allowed(request) -> None:
    host = request.client.host if getattr(request, "client", None) else "unknown"
    login_limiter.check_failures(
        f"ip:{host}", limit=LOGIN_FAILURE_LIMIT_PER_MINUTE)


def record_login_failure(request) -> None:
    host = request.client.host if getattr(request, "client", None) else "unknown"
    login_limiter.record_failure(f"ip:{host}")


def csv_safe_cell(value):
    """Neutralise spreadsheet formula injection: a text cell whose first
    non-whitespace character is one of = + - @ is prefixed with a single
    quote so Excel/Sheets show it as text instead of executing it.
    Non-string cells (numbers) pass through unchanged."""
    if isinstance(value, str):
        stripped = value.lstrip(" \t\r\n")
        if stripped[:1] in ("=", "+", "-", "@"):
            return "'" + value
    return value
