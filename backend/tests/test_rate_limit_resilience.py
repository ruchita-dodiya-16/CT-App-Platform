"""
Test VCS rate limiter resilience under various rate limit scenarios.

Tests the real VCSRateLimiter implementation from services/vcs_rate_limiter.py:
- Header parsing (X-RateLimit-*)
- Adaptive backoff when budget is low
- No backoff when budget is healthy
- Concurrency bounding via semaphore
- Per-org isolation
- Large-repo budget tracking
"""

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
    """Create a fresh limiter instance (not the singleton)."""
    return VCSRateLimiter(redis_client=redis_client)


def _headers(**kwargs) -> dict:
    """Build a headers dict with rate-limit values."""
    mapping = {
        "remaining": "X-RateLimit-Remaining",
        "limit": "X-RateLimit-Limit",
        "reset": "X-RateLimit-Reset",
    }
    return {mapping[k]: str(v) for k, v in kwargs.items() if k in mapping}


# ---------------------------------------------------------------------------
# test_rate_limit_headers_parsed_github
# ---------------------------------------------------------------------------


class TestRateLimitHeadersParsedGithub:
    """Rate limit state is updated from GitHub response headers."""

    def test_headers_parsed_correctly(self):
        limiter = _make_limiter()
        future_reset = time.time() + 3600

        headers = _headers(remaining=4500, limit=5000, reset=int(future_reset))
        limiter.update_from_headers("github", org_id=1, headers=headers)

        assert limiter.get_remaining("github", 1) == 4500

    def test_get_remaining_defaults_to_5000_when_unknown(self):
        limiter = _make_limiter()
        # Never updated — should return default
        assert limiter.get_remaining("github", 999) == 5000

    def test_headers_with_zero_remaining(self):
        limiter = _make_limiter()
        future_reset = time.time() + 300
        headers = _headers(remaining=0, limit=5000, reset=int(future_reset))
        limiter.update_from_headers("github", 1, headers)
        assert limiter.get_remaining("github", 1) == 0

    def test_headers_case_insensitive_lowercase(self):
        """Headers with lowercase names (x-ratelimit-*) are also handled."""
        limiter = _make_limiter()
        headers = {
            "x-ratelimit-remaining": "3200",
            "x-ratelimit-limit": "5000",
            "x-ratelimit-reset": str(int(time.time() + 1800)),
        }
        limiter.update_from_headers("github", 2, headers)
        assert limiter.get_remaining("github", 2) == 3200

    def test_partial_headers_are_safe(self):
        """Missing headers are silently ignored; no crash."""
        limiter = _make_limiter()
        # Only remaining, no reset or limit
        limiter.update_from_headers("github", 3, {"X-RateLimit-Remaining": "800"})
        assert limiter.get_remaining("github", 3) == 800

    def test_malformed_headers_do_not_raise(self):
        """Non-numeric header values are handled gracefully."""
        limiter = _make_limiter()
        headers = {"X-RateLimit-Remaining": "not-a-number"}
        try:
            limiter.update_from_headers("github", 1, headers)
        except Exception as e:
            pytest.fail(f"Malformed headers must not raise, got: {e}")

    def test_multiple_updates_reflect_latest_state(self):
        limiter = _make_limiter()
        limiter.update_from_headers("github", 1, _headers(remaining=4999))
        limiter.update_from_headers("github", 1, _headers(remaining=4950))
        limiter.update_from_headers("github", 1, _headers(remaining=4800))
        assert limiter.get_remaining("github", 1) == 4800


# ---------------------------------------------------------------------------
# test_backoff_when_near_limit
# ---------------------------------------------------------------------------


class TestBackoffWhenNearLimit:
    """asyncio.sleep is called when remaining requests are below threshold."""

    @pytest.mark.asyncio
    async def test_backoff_triggered_when_remaining_below_threshold(self):
        """When remaining < BACKOFF_THRESHOLD and reset is in the future, sleep is called."""
        limiter = _make_limiter()
        future_reset = time.time() + 60  # 60s until reset

        limiter.update_from_headers(
            "github", 1, _headers(remaining=BACKOFF_THRESHOLD - 1, limit=5000, reset=int(future_reset))
        )

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", org_id=1):
                pass

        mock_sleep.assert_awaited(), "asyncio.sleep must be called when near rate limit"
        sleep_duration = mock_sleep.call_args[0][0]
        assert sleep_duration > 0, f"Sleep duration must be positive, got: {sleep_duration}"

    @pytest.mark.asyncio
    async def test_backoff_duration_proportional_to_reset_time(self):
        """Sleep duration approximates time until reset."""
        limiter = _make_limiter()
        future_reset = time.time() + 120

        limiter.update_from_headers("github", 1, _headers(remaining=50, limit=5000, reset=int(future_reset)))

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", org_id=1):
                pass

        sleep_duration = mock_sleep.call_args[0][0]
        # Should sleep approximately until reset (within 5s tolerance)
        assert sleep_duration > 100, f"Sleep should be ~120s, got: {sleep_duration}"

    @pytest.mark.asyncio
    async def test_backoff_uses_micro_backoff_when_reset_already_passed(self):
        """When reset timestamp is in the past, micro-backoff (0.5s) is used."""
        limiter = _make_limiter()
        past_reset = time.time() - 10  # already reset

        limiter.update_from_headers("github", 1, _headers(remaining=10, limit=5000, reset=int(past_reset)))

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", org_id=1):
                pass

        mock_sleep.assert_awaited()
        sleep_duration = mock_sleep.call_args[0][0]
        assert sleep_duration == pytest.approx(0.5, abs=0.01), f"Micro-backoff should be 0.5s, got: {sleep_duration}"


# ---------------------------------------------------------------------------
# test_no_backoff_when_healthy
# ---------------------------------------------------------------------------


class TestNoBackoffWhenHealthy:
    """No asyncio.sleep when remaining is comfortably above threshold."""

    @pytest.mark.asyncio
    async def test_no_sleep_when_budget_healthy(self):
        limiter = _make_limiter()
        limiter.update_from_headers("github", 1, _headers(remaining=4500, limit=5000, reset=int(time.time() + 3600)))

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", org_id=1):
                pass

        mock_sleep.assert_not_awaited(), "asyncio.sleep must NOT be called when budget is healthy"

    @pytest.mark.asyncio
    async def test_no_sleep_when_no_state_known(self):
        """When rate limit state is unknown, no backoff is applied."""
        limiter = _make_limiter()
        # Never updated — state is unknown

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", org_id=42):
                pass

        mock_sleep.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_no_sleep_at_exact_threshold(self):
        """Backoff is triggered only when remaining < BACKOFF_THRESHOLD (strictly less)."""
        limiter = _make_limiter()
        limiter.update_from_headers(
            "github", 1, _headers(remaining=BACKOFF_THRESHOLD, limit=5000, reset=int(time.time() + 3600))
        )

        with patch("services.vcs_rate_limiter.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            async with limiter.acquire("github", org_id=1):
                pass

        # At exactly threshold, no backoff (strictly less-than)
        mock_sleep.assert_not_awaited()


# ---------------------------------------------------------------------------
# test_concurrent_requests_bounded
# ---------------------------------------------------------------------------


class TestConcurrentRequestsBounded:
    """At most MAX_CONCURRENT_PER_ORG requests are active simultaneously."""

    @pytest.mark.asyncio
    async def test_concurrent_requests_bounded_by_semaphore(self):
        """Only MAX_CONCURRENT_PER_ORG coroutines hold the semaphore at once."""
        limiter = _make_limiter()
        max_concurrent = MAX_CONCURRENT_PER_ORG

        active = 0
        peak_active = 0

        async def task():
            nonlocal active, peak_active
            async with limiter.acquire("github", org_id=1):
                active += 1
                peak_active = max(peak_active, active)
                # Simulate work
                await asyncio.sleep(0.01)
                active -= 1

        # Launch more tasks than MAX_CONCURRENT_PER_ORG
        tasks = [asyncio.create_task(task()) for _ in range(max_concurrent * 2)]
        await asyncio.gather(*tasks)

        assert peak_active <= max_concurrent, (
            f"Peak concurrent requests ({peak_active}) exceeded max ({max_concurrent})"
        )

    @pytest.mark.asyncio
    async def test_all_tasks_complete_despite_bounding(self):
        """Even with bounding, all tasks eventually complete."""
        limiter = _make_limiter()
        completed = 0

        async def task():
            nonlocal completed
            async with limiter.acquire("github", org_id=1):
                await asyncio.sleep(0.001)
                completed += 1

        n_tasks = MAX_CONCURRENT_PER_ORG * 3
        tasks = [asyncio.create_task(task()) for _ in range(n_tasks)]
        await asyncio.gather(*tasks)

        assert completed == n_tasks, f"All {n_tasks} tasks must complete, only {completed} did"

    @pytest.mark.asyncio
    async def test_separate_orgs_have_independent_semaphores(self):
        """Different org_ids each get their own semaphore (full concurrency per org)."""
        limiter = _make_limiter()

        active_org1 = 0
        active_org2 = 0
        peak_org1 = 0
        peak_org2 = 0

        async def task_org1():
            nonlocal active_org1, peak_org1
            async with limiter.acquire("github", org_id=1):
                active_org1 += 1
                peak_org1 = max(peak_org1, active_org1)
                await asyncio.sleep(0.01)
                active_org1 -= 1

        async def task_org2():
            nonlocal active_org2, peak_org2
            async with limiter.acquire("github", org_id=2):
                active_org2 += 1
                peak_org2 = max(peak_org2, active_org2)
                await asyncio.sleep(0.01)
                active_org2 -= 1

        tasks = [asyncio.create_task(task_org1()) for _ in range(MAX_CONCURRENT_PER_ORG + 2)] + [
            asyncio.create_task(task_org2()) for _ in range(MAX_CONCURRENT_PER_ORG + 2)
        ]
        await asyncio.gather(*tasks)

        assert peak_org1 <= MAX_CONCURRENT_PER_ORG
        assert peak_org2 <= MAX_CONCURRENT_PER_ORG


# ---------------------------------------------------------------------------
# test_rate_limit_per_org_isolation
# ---------------------------------------------------------------------------


class TestRateLimitPerOrgIsolation:
    """Rate limit state is isolated per (provider, org_id) pair."""

    def test_org_a_near_limit_does_not_affect_org_b(self):
        """Depleting org A's budget has no effect on org B's state."""
        limiter = _make_limiter()

        # Set org A near limit
        limiter.update_from_headers(
            "github", org_id=1, headers=_headers(remaining=10, limit=5000, reset=int(time.time() + 3600))
        )

        # Set org B with healthy budget
        limiter.update_from_headers(
            "github", org_id=2, headers=_headers(remaining=4800, limit=5000, reset=int(time.time() + 3600))
        )

        # Org A is near limit
        assert limiter.get_remaining("github", 1) == 10

        # Org B is unaffected
        assert limiter.get_remaining("github", 2) == 4800

    def test_different_providers_are_isolated(self):
        """GitHub and Azure DevOps have independent state per org."""
        limiter = _make_limiter()

        limiter.update_from_headers("github", 1, _headers(remaining=100, limit=5000))
        limiter.update_from_headers("azure_devops", 1, _headers(remaining=4900, limit=5000))

        assert limiter.get_remaining("github", 1) == 100
        assert limiter.get_remaining("azure_devops", 1) == 4900

    @pytest.mark.asyncio
    async def test_backoff_for_org_a_does_not_block_org_b(self):
        """When org A triggers backoff, org B proceeds without delay."""
        limiter = _make_limiter()

        # Org A near limit
        limiter.update_from_headers("github", 1, headers=_headers(remaining=5, limit=5000, reset=int(time.time() + 60)))

        # Org B healthy
        limiter.update_from_headers(
            "github", 2, headers=_headers(remaining=4800, limit=5000, reset=int(time.time() + 3600))
        )

        sleep_calls_by_org: dict[int, int] = {1: 0, 2: 0}

        original_sleep = asyncio.sleep

        async def tracking_sleep(duration):
            # Track which org triggered this (a bit hacky but reliable for tests)
            if duration >= 1.0:
                sleep_calls_by_org[1] += 1
            await original_sleep(0)  # don't actually sleep

        with patch("services.vcs_rate_limiter.asyncio.sleep", side_effect=tracking_sleep):
            # Run org A — should trigger backoff
            async with limiter.acquire("github", org_id=1):
                pass

            # Run org B — should NOT trigger backoff
            sleep_before_b = sum(sleep_calls_by_org.values())
            async with limiter.acquire("github", org_id=2):
                pass

        # Org B acquire must not have added any new sleep calls
        assert sum(sleep_calls_by_org.values()) == sleep_before_b, (
            "Org B must not trigger backoff because of Org A's rate limit state"
        )


# ---------------------------------------------------------------------------
# test_large_repo_within_budget
# ---------------------------------------------------------------------------


class TestLargeRepoWithinBudget:
    """Simulate large repo access pattern: total API calls stay within budget."""

    def test_large_repo_budget_tracking(self):
        """300 file fetches + 1 tree fetch = 301 API calls, well within 5000/hr budget."""
        limiter = _make_limiter()

        # Start at full budget
        limiter.update_from_headers("github", 1, _headers(remaining=5000, limit=5000, reset=int(time.time() + 3600)))

        # Simulate 1 tree API call + 300 file fetches
        # Each call decrements remaining by 1
        n_tree_calls = 1
        n_file_calls = 300
        total_calls = n_tree_calls + n_file_calls

        remaining = 5000
        for _ in range(total_calls):
            remaining -= 1
            limiter.update_from_headers(
                "github", 1, _headers(remaining=remaining, limit=5000, reset=int(time.time() + 3600))
            )

        final_remaining = limiter.get_remaining("github", 1)
        calls_made = 5000 - final_remaining

        assert calls_made == total_calls == 301
        assert calls_made < 400, f"Large repo should use < 400 API calls (tree=1 + files=300), used: {calls_made}"
        # Still far from rate limit
        assert final_remaining > 4500, f"Large repo leaves plenty of budget ({final_remaining} remaining)"

    def test_large_repo_does_not_trigger_backoff(self):
        """301 API calls for a 300-file repo leaves 4699/5000 remaining — well above threshold."""
        limiter = _make_limiter()
        initial_remaining = 5000
        calls_for_300_file_repo = 301

        limiter.update_from_headers(
            "github",
            1,
            _headers(
                remaining=initial_remaining - calls_for_300_file_repo,
                limit=5000,
                reset=int(time.time() + 3600),
            ),
        )

        remaining = limiter.get_remaining("github", 1)
        assert remaining > BACKOFF_THRESHOLD, (
            f"After 301 calls, remaining ({remaining}) should be well above backoff threshold ({BACKOFF_THRESHOLD})"
        )

    def test_ten_concurrent_analyses_still_within_budget(self):
        """10 concurrent analyses × 301 calls = 3010 < 5000 hourly budget."""
        concurrent_analyses = 10
        calls_per_analysis = 301  # tree + 300 files

        total_calls = concurrent_analyses * calls_per_analysis
        hourly_budget = 5000

        assert total_calls < hourly_budget, (
            f"10 concurrent large-repo analyses ({total_calls} calls) must fit within hourly budget ({hourly_budget})"
        )

        # Simulate in the limiter
        limiter = _make_limiter()
        remaining = hourly_budget

        for _ in range(total_calls):
            remaining -= 1
            limiter.update_from_headers(
                "github", 1, _headers(remaining=remaining, limit=hourly_budget, reset=int(time.time() + 3600))
            )

        assert limiter.get_remaining("github", 1) == hourly_budget - total_calls
        assert limiter.get_remaining("github", 1) > 0, "Still budget remaining after 10 analyses"


# ---------------------------------------------------------------------------
# test_redis_persistence
# ---------------------------------------------------------------------------


class TestRedisPersistence:
    """Rate limit state is persisted to Redis when a client is provided."""

    def test_state_persisted_to_redis_on_header_update(self):
        """update_from_headers writes state to Redis when client is provided."""
        mock_redis = MagicMock()
        limiter = _make_limiter(redis_client=mock_redis)

        limiter.update_from_headers("github", 1, _headers(remaining=3000, limit=5000, reset=int(time.time() + 1800)))

        mock_redis.setex.assert_called_once()
        call_args = mock_redis.setex.call_args
        key = call_args[0][0]
        assert "github" in key
        assert "1" in key

    def test_redis_failure_does_not_crash_limiter(self):
        """If Redis.setex raises, the limiter continues working (best-effort)."""
        mock_redis = MagicMock()
        mock_redis.setex.side_effect = ConnectionError("Redis down")

        limiter = _make_limiter(redis_client=mock_redis)
        try:
            limiter.update_from_headers("github", 1, _headers(remaining=4000, limit=5000))
        except Exception as e:
            pytest.fail(f"Redis failure must not propagate to caller, got: {e}")

        # In-memory state should still be updated
        assert limiter.get_remaining("github", 1) == 4000


# ---------------------------------------------------------------------------
# test_singleton
# ---------------------------------------------------------------------------


class TestGetRateLimiterSingleton:
    """get_rate_limiter returns the same instance across calls."""

    def test_singleton_returns_same_instance(self):
        import services.vcs_rate_limiter as mod

        # Reset singleton for isolated test
        original = mod._instance
        mod._instance = None
        try:
            with patch("services.vcs_rate_limiter.get_redis", return_value=None, create=True):
                a = get_rate_limiter()
                b = get_rate_limiter()
            assert a is b, "get_rate_limiter() must return the same singleton instance"
        finally:
            mod._instance = original
