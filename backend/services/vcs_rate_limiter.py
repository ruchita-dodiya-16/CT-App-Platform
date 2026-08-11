"""VCS Rate Limiter — adaptive token-bucket with header-driven backoff.

Tracks per-provider/per-org rate limits from VCS API response headers
(``X-RateLimit-Remaining``, ``X-RateLimit-Reset``, ``X-RateLimit-Limit``).
Uses an ``asyncio.Semaphore`` to cap concurrent requests per org and
sleeps adaptively when the remaining budget runs low.

Usage::

    limiter = get_rate_limiter()
    async with limiter.acquire("github", org_id=1):
        response = await httpx_client.get(...)
        limiter.update_from_headers("github", 1, response.headers)
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# Maximum concurrent requests per org per provider
MAX_CONCURRENT_PER_ORG = 10

# When remaining requests fall below this threshold, start adaptive backoff
BACKOFF_THRESHOLD = 100

# Key used in Redis (and in-memory fallback) to store rate-limit state
_REDIS_KEY_TEMPLATE = "vcs:ratelimit:{provider}:{org_id}"


def _redis_key(provider: str, org_id: int) -> str:
    return _REDIS_KEY_TEMPLATE.format(provider=provider, org_id=org_id)


class _RateLimitState:
    """In-memory rate-limit state for one provider+org combination."""

    __slots__ = ("remaining", "limit", "reset_at")

    def __init__(self) -> None:
        self.remaining: int = 5000
        self.limit: int = 5000
        self.reset_at: float = 0.0


class VCSRateLimiter:
    """Token-bucket rate limiter with adaptive backoff and concurrency control.

    Maintains:
    - One ``asyncio.Semaphore`` per (provider, org_id) pair to cap concurrency.
    - Rate-limit state (remaining, limit, reset_at) updated from response headers.
    - Optional Redis persistence; falls back to in-memory on Redis failure.
    """

    def __init__(self, redis_client: Optional[Any] = None) -> None:
        self._redis = redis_client
        # (provider, org_id) -> asyncio.Semaphore
        self._semaphores: Dict[tuple, asyncio.Semaphore] = {}
        # (provider, org_id) -> _RateLimitState
        self._states: Dict[tuple, _RateLimitState] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @asynccontextmanager
    async def acquire(self, provider: str, org_id: int):
        """Async context manager that acquires a semaphore slot and
        applies adaptive backoff when the rate-limit budget is low."""
        key = (provider, org_id)
        sem = self._get_semaphore(key)
        async with sem:
            await self._maybe_backoff(provider, org_id)
            yield

    def update_from_headers(self, provider: str, org_id: int, headers: Any) -> None:
        """Parse VCS API response headers and update in-memory state.

        Handles both dict-like objects (httpx.Headers) and plain dicts.
        Missing headers are silently ignored.
        """
        try:
            remaining = headers.get("X-RateLimit-Remaining") or headers.get("x-ratelimit-remaining")
            reset = headers.get("X-RateLimit-Reset") or headers.get("x-ratelimit-reset")
            limit = headers.get("X-RateLimit-Limit") or headers.get("x-ratelimit-limit")

            state = self._get_state((provider, org_id))
            if remaining is not None:
                state.remaining = int(remaining)
            if reset is not None:
                state.reset_at = float(reset)
            if limit is not None:
                state.limit = int(limit)

            self._persist_state(provider, org_id, state)
        except Exception as exc:
            logger.debug("VCSRateLimiter.update_from_headers: ignoring error %s", exc)

    def get_remaining(self, provider: str, org_id: int) -> int:
        """Return current remaining request budget (defaults to limit if unknown)."""
        state = self._states.get((provider, org_id))
        if state is None:
            return 5000
        return state.remaining

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_semaphore(self, key: tuple) -> asyncio.Semaphore:
        if key not in self._semaphores:
            self._semaphores[key] = asyncio.Semaphore(MAX_CONCURRENT_PER_ORG)
        return self._semaphores[key]

    def _get_state(self, key: tuple) -> _RateLimitState:
        if key not in self._states:
            self._states[key] = _RateLimitState()
        return self._states[key]

    async def _maybe_backoff(self, provider: str, org_id: int) -> None:
        """Sleep if remaining budget is dangerously low."""
        state = self._states.get((provider, org_id))
        if state is None:
            return

        if state.remaining < BACKOFF_THRESHOLD:
            now = time.time()
            wait = max(0.0, state.reset_at - now)
            if wait > 0:
                logger.warning(
                    "VCS rate limit low (%d remaining for %s org=%d); sleeping %.1fs",
                    state.remaining,
                    provider,
                    org_id,
                    wait,
                )
                await asyncio.sleep(wait)
            else:
                # Micro-backoff to avoid bursting at reset boundary
                await asyncio.sleep(0.5)

    def _persist_state(self, provider: str, org_id: int, state: _RateLimitState) -> None:
        """Write rate-limit state to Redis (best-effort; failures are silent)."""
        if self._redis is None:
            return
        try:
            import json

            key = _redis_key(provider, org_id)
            payload = json.dumps(
                {
                    "remaining": state.remaining,
                    "limit": state.limit,
                    "reset_at": state.reset_at,
                }
            )
            self._redis.setex(key, 3600, payload)
        except Exception as exc:
            logger.debug("VCSRateLimiter: Redis persist failed (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_instance: Optional[VCSRateLimiter] = None


def get_rate_limiter() -> VCSRateLimiter:
    """Return the process-global VCSRateLimiter singleton."""
    global _instance
    if _instance is None:
        try:
            from core.redis_pool import get_redis

            redis_client = get_redis()
        except Exception:
            redis_client = None
        _instance = VCSRateLimiter(redis_client=redis_client)
    return _instance
