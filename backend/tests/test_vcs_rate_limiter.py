"""Unit tests for VCSRateLimiter."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.vcs_rate_limiter import (
    BACKOFF_THRESHOLD,
    MAX_CONCURRENT_PER_ORG,
    VCSRateLimiter,
    get_rate_limiter,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_limiter(redis_client=None) -> VCSRateLimiter:
    return VCSRateLimiter(redis_client=redis_client)


# ---------------------------------------------------------------------------
# Basic acquire
# ---------------------------------------------------------------------------


class TestAcquireBasic:
    @pytest.mark.asyncio
    async def test_acquire_basic(self):
        """acquire() completes without error when rate limit is healthy."""
        limiter = _make_limiter()
        async with limiter.acquire("github", 1):
            pass  # No exception = success

    @pytest.mark.asyncio
    async def test_acquire_returns_async_context(self):
        """acquire() is an async context manager."""
        limiter = _make_limiter()
        ctx = limiter.acquire("github", 1)
        assert hasattr(ctx, "__aenter__")
        assert hasattr(ctx, "__aexit__")
        async with ctx:
            pass


# ---------------------------------------------------------------------------
# Header parsing
# ---------------------------------------------------------------------------


class TestUpdateFromHeaders:
    def test_update_from_headers_github(self):
        """Parses X-RateLimit-Remaining/Reset/Limit correctly."""
        limiter = _make_limiter()
        headers = {
            "X-RateLimit-Remaining": "4321",
            "X-RateLimit-Reset": "1750000000",
            "X-RateLimit-Limit": "5000",
        }
        limiter.update_from_headers("github", 1, headers)

        state = limiter._states[("github", 1)]
        assert state.remaining == 4321
        assert state.reset_at == 1750000000.0
        assert state.limit == 5000

    def test_update_from_headers_lowercase_keys(self):
        """Also parses lowercase header variants."""
        limiter = _make_limiter()
        headers = {
            "x-ratelimit-remaining": "3000",
            "x-ratelimit-reset": "1700000000",
            "x-ratelimit-limit": "5000",
        }
        limiter.update_from_headers("github", 2, headers)
        state = limiter._states[("github", 2)]
        assert state.remaining == 3000

    def test_update_from_headers_missing(self):
        """Handles missing headers gracefully — no crash."""
        limiter = _make_limiter()
        limiter.update_from_headers("github", 1, {})  # must not raise

    def test_update_from_headers_partial_missing(self):
        """Only present headers are applied; absent keys leave state unchanged."""
        limiter = _make_limiter()
        limiter.update_from_headers("github", 1, {"X-RateLimit-Remaining": "100"})
        state = limiter._states[("github", 1)]
        assert state.remaining == 100
        assert state.limit == 5000  # default

    def test_update_from_headers_invalid_value(self):
        """Non-numeric header value is silently swallowed."""
        limiter = _make_limiter()
        limiter.update_from_headers("github", 1, {"X-RateLimit-Remaining": "not-a-number"})
        # No exception raised


# ---------------------------------------------------------------------------
# get_remaining
# ---------------------------------------------------------------------------


class TestGetRemaining:
    def test_get_remaining_default(self):
        """Returns high default (5000) when no state stored."""
        limiter = _make_limiter()
        assert limiter.get_remaining("github", 999) == 5000

    def test_get_remaining_after_update(self):
        """Returns correct value after header update."""
        limiter = _make_limiter()
        limiter.update_from_headers("github", 1, {"X-RateLimit-Remaining": "42"})
        assert limiter.get_remaining("github", 1) == 42


# ---------------------------------------------------------------------------
# Adaptive backoff
# ---------------------------------------------------------------------------


class TestAdaptiveBackoff:
    @pytest.mark.asyncio
    async def test_adaptive_backoff_triggered(self):
        """When remaining < BACKOFF_THRESHOLD and reset is in the future, sleep is called."""
        limiter = _make_limiter()
        future_reset = time.time() + 30
        limiter.update_from_headers(
            "github",
            1,
            {"X-RateLimit-Remaining": "50", "X-RateLimit-Reset": str(future_reset)},
        )

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", 1):
                pass
            mock_sleep.assert_called_once()
            sleep_duration = mock_sleep.call_args[0][0]
            assert sleep_duration > 0

    @pytest.mark.asyncio
    async def test_adaptive_backoff_not_triggered(self):
        """When remaining > BACKOFF_THRESHOLD, no sleep is called."""
        limiter = _make_limiter()
        limiter.update_from_headers(
            "github",
            1,
            {"X-RateLimit-Remaining": "4000", "X-RateLimit-Reset": str(time.time() + 3600)},
        )

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", 1):
                pass
            mock_sleep.assert_not_called()

    @pytest.mark.asyncio
    async def test_adaptive_backoff_past_reset(self):
        """When remaining < threshold but reset already passed, micro-sleep (0.5s) is used."""
        limiter = _make_limiter()
        past_reset = time.time() - 1
        limiter.update_from_headers(
            "github",
            1,
            {"X-RateLimit-Remaining": "5", "X-RateLimit-Reset": str(past_reset)},
        )

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", 1):
                pass
            mock_sleep.assert_called_once_with(0.5)

    @pytest.mark.asyncio
    async def test_backoff_threshold_boundary(self):
        """remaining == BACKOFF_THRESHOLD does not trigger sleep (boundary is strictly less-than)."""
        limiter = _make_limiter()
        limiter.update_from_headers(
            "github",
            1,
            {
                "X-RateLimit-Remaining": str(BACKOFF_THRESHOLD),
                "X-RateLimit-Reset": str(time.time() + 3600),
            },
        )

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", 1):
                pass
            mock_sleep.assert_not_called()


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------


class TestSingleton:
    def test_singleton(self):
        """get_rate_limiter() returns the same instance on repeated calls."""
        import services.vcs_rate_limiter as module

        # Reset singleton for isolation
        original = module._instance
        module._instance = None
        try:
            with patch("services.vcs_rate_limiter.get_redis", side_effect=Exception("no redis"), create=True):
                with patch("core.redis_pool.get_redis", side_effect=Exception("no redis")):
                    a = get_rate_limiter()
                    b = get_rate_limiter()
            assert a is b
        finally:
            module._instance = original

    def test_singleton_works_without_redis(self):
        """Singleton initialises even when Redis is unavailable."""
        import services.vcs_rate_limiter as module

        original = module._instance
        module._instance = None
        try:
            with patch("core.redis_pool.get_redis", side_effect=Exception("redis down")):
                limiter = get_rate_limiter()
            assert isinstance(limiter, VCSRateLimiter)
            assert limiter._redis is None
        finally:
            module._instance = original


# ---------------------------------------------------------------------------
# Concurrency limit
# ---------------------------------------------------------------------------


class TestConcurrencyLimit:
    @pytest.mark.asyncio
    async def test_concurrency_limit(self):
        """Semaphore limits concurrent acquire() calls to MAX_CONCURRENT_PER_ORG."""
        limiter = _make_limiter()
        key = ("github", 1)
        sem = limiter._get_semaphore(key)
        assert sem._value == MAX_CONCURRENT_PER_ORG

    @pytest.mark.asyncio
    async def test_separate_semaphores_per_org(self):
        """Different (provider, org_id) pairs have independent semaphores."""
        limiter = _make_limiter()
        sem1 = limiter._get_semaphore(("github", 1))
        sem2 = limiter._get_semaphore(("github", 2))
        sem3 = limiter._get_semaphore(("azure", 1))
        assert sem1 is not sem2
        assert sem1 is not sem3
        assert sem2 is not sem3

    @pytest.mark.asyncio
    async def test_concurrent_requests_respect_semaphore(self):
        """MAX_CONCURRENT_PER_ORG requests can proceed concurrently; extras wait."""
        limiter = _make_limiter()
        in_flight: list[int] = []
        max_observed = 0

        async def _worker(i: int):
            nonlocal max_observed
            async with limiter.acquire("github", 1):
                in_flight.append(i)
                max_observed = max(max_observed, len(in_flight))
                await asyncio.sleep(0.01)
                in_flight.remove(i)

        await asyncio.gather(*[_worker(i) for i in range(MAX_CONCURRENT_PER_ORG + 5)])
        assert max_observed <= MAX_CONCURRENT_PER_ORG


# ---------------------------------------------------------------------------
# Redis fallback
# ---------------------------------------------------------------------------


class TestRedisFallback:
    def test_redis_fallback_persist_silent(self):
        """Works even if Redis is unavailable — _persist_state silently ignores errors."""
        bad_redis = MagicMock()
        bad_redis.setex.side_effect = Exception("Redis connection refused")
        limiter = _make_limiter(redis_client=bad_redis)
        # Should not raise
        limiter.update_from_headers("github", 1, {"X-RateLimit-Remaining": "100"})

    @pytest.mark.asyncio
    async def test_redis_fallback_acquire_still_works(self):
        """acquire() works even when Redis is unavailable (in-memory fallback)."""
        bad_redis = MagicMock()
        bad_redis.setex.side_effect = Exception("Redis down")
        limiter = _make_limiter(redis_client=bad_redis)
        limiter.update_from_headers("github", 1, {"X-RateLimit-Remaining": "4000"})

        async with limiter.acquire("github", 1):
            pass  # No exception expected

    def test_no_redis_persist_skipped(self):
        """_persist_state is a no-op when redis_client is None."""
        limiter = _make_limiter(redis_client=None)
        state = limiter._get_state(("github", 1))
        # No exception; nothing written
        limiter._persist_state("github", 1, state)

    def test_redis_persist_called_on_header_update(self):
        """Redis setex is called when headers update state."""
        mock_redis = MagicMock()
        limiter = _make_limiter(redis_client=mock_redis)
        limiter.update_from_headers("github", 1, {"X-RateLimit-Remaining": "200"})
        mock_redis.setex.assert_called_once()
        call_args = mock_redis.setex.call_args
        key = call_args[0][0]
        assert "github" in key
        assert "1" in key
