"""Extended coverage tests for RateLimitService — targeting previously-uncovered paths."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import redis

from services.rate_limit_service import (
    RateLimitConfig,
    RateLimitService,
    RateLimitType,
    _config_cache,
)


def _make_redis(**counters):
    r = MagicMock()
    store = dict(counters)

    def incr(key):
        store[key] = store.get(key, 0) + 1
        return store[key]

    def get(key):
        v = store.get(key)
        return str(v).encode() if v is not None else None

    r.incr = MagicMock(side_effect=incr)
    r.get = MagicMock(side_effect=get)
    r.expire = MagicMock()
    r.set = MagicMock()
    r.keys = MagicMock(return_value=[])
    r.delete = MagicMock()
    r.ttl = MagicMock(return_value=30)
    return r


# ---------------------------------------------------------------------------
# _save_configs_to_redis — Redis error branch (line 279-280)
# ---------------------------------------------------------------------------


def test_save_configs_redis_error_is_swallowed():
    """Redis failure in _save_configs_to_redis must not propagate."""
    config = RateLimitConfig(name="c", pattern="/api", requests_per_window=10, window_seconds=60)
    with patch("services.rate_limit_service.get_redis", side_effect=redis.RedisError("down")):
        # Should not raise
        RateLimitService._save_configs_to_redis([config])


# ---------------------------------------------------------------------------
# _match_pattern — REGEX branch (lines 354-360)
# ---------------------------------------------------------------------------


def test_match_pattern_regex_match():
    config = RateLimitConfig(
        name="regex_config",
        pattern=r"^/api/v\d+/users$",
        requests_per_window=100,
        window_seconds=60,
        limit_type=RateLimitType.REGEX,
    )
    assert RateLimitService._match_pattern("/api/v1/users", config) is True
    assert RateLimitService._match_pattern("/api/v99/users", config) is True
    assert RateLimitService._match_pattern("/api/v1/orders", config) is False


def test_match_pattern_regex_invalid_pattern():
    """Invalid regex must return False without raising."""
    config = RateLimitConfig(
        name="bad_regex",
        pattern="[invalid",
        requests_per_window=10,
        window_seconds=60,
        limit_type=RateLimitType.REGEX,
    )
    assert RateLimitService._match_pattern("/any/path", config) is False


def test_match_pattern_fallback_returns_false():
    """Unknown limit_type not matching any branch returns False (line 360)."""
    config = RateLimitConfig(
        name="x",
        pattern="/x",
        requests_per_window=10,
        window_seconds=60,
        limit_type=RateLimitType.EXACT,
    )
    # Force an unknown string into limit_type to hit the final `return False`
    config.__dict__["limit_type"] = "unknown_type"
    assert RateLimitService._match_pattern("/x", config) is False


# ---------------------------------------------------------------------------
# get_matching_config — GLOBAL fallback branch (lines 380-381)
# ---------------------------------------------------------------------------


def test_get_matching_config_returns_global_when_no_endpoint_match():
    global_cfg = RateLimitConfig(
        name="global",
        pattern="",
        requests_per_window=1000,
        window_seconds=60,
        limit_type=RateLimitType.GLOBAL,
        enabled=True,
        priority=1,
    )
    with patch.object(RateLimitService, "_get_configs_from_redis", return_value=[global_cfg]):
        result = RateLimitService.get_matching_config("/no/match/here")
    assert result.name == "global"


# ---------------------------------------------------------------------------
# _get_counter_key — unknown branch (line 405)
# ---------------------------------------------------------------------------


def test_get_counter_key_unknown_falls_back():
    key = RateLimitService._get_counter_key("not_a_known_type", "/api", window_start=0)
    assert "unknown" in key


# ---------------------------------------------------------------------------
# check_rate_limit — increment=False branch (line 442)
# ---------------------------------------------------------------------------


def test_check_rate_limit_no_increment():
    """increment=False should read counter without incrementing."""
    r = _make_redis()
    r.get = MagicMock(return_value=b"5")
    with patch("services.rate_limit_service.get_redis", return_value=r):
        allowed, info = RateLimitService.check_rate_limit("/api/test", client_ip="127.0.0.1", increment=False)
    assert isinstance(allowed, bool)
    r.incr.assert_not_called()


# ---------------------------------------------------------------------------
# check_rate_limit — user limit exceeded branches (lines 469-471, 489-490)
# ---------------------------------------------------------------------------


def test_check_rate_limit_user_limit_exceeded():
    """When user-specific count exceeds per-user limit, must be blocked."""
    r = _make_redis()
    # Always return a count way over any limit (identity counter is checked first)
    r.incr = MagicMock(return_value=9999)
    r.get = MagicMock(return_value=b"9999")
    r.expire = MagicMock()

    cfg = RateLimitConfig(
        name="strict",
        pattern="/api",
        requests_per_window=50000,  # DDoS circuit-breaker (very high)
        window_seconds=60,
        user_requests_per_window=1,  # per-identity limit (tight)
        limit_type=RateLimitType.EXACT,
        enabled=True,
        priority=10,
    )
    with (
        patch.object(RateLimitService, "get_matching_config", return_value=cfg),
        patch("services.rate_limit_service.get_redis", return_value=r),
    ):
        allowed, info = RateLimitService.check_rate_limit("/api", user_id=42)
    assert allowed is False


# ---------------------------------------------------------------------------
# get_usage_stats (lines 526-546)
# ---------------------------------------------------------------------------


def test_get_usage_stats_returns_counters():
    r = _make_redis()
    r.keys = MagicMock(return_value=[b"ct:rl:ep:_api:0", b"ct:rl:user:1:0"])
    r.ttl = MagicMock(return_value=55)
    r.get = MagicMock(return_value=b"7")
    with patch("services.rate_limit_service.get_redis", return_value=r):
        stats = RateLimitService.get_usage_stats()
    assert "counters" in stats
    assert len(stats["counters"]) == 2
    assert stats["counters"][0]["count"] == 7


def test_get_usage_stats_redis_error_returns_error():
    with patch("services.rate_limit_service.get_redis", side_effect=redis.RedisError("boom")):
        stats = RateLimitService.get_usage_stats()
    assert "error" in stats


# ---------------------------------------------------------------------------
# reset_user_limits (lines 551-559)
# ---------------------------------------------------------------------------


def test_reset_user_limits_with_keys():
    r = _make_redis()
    r.keys = MagicMock(return_value=[b"ct:rl:user:42:0"])
    with patch("services.rate_limit_service.get_redis", return_value=r):
        result = RateLimitService.reset_user_limits(42)
    assert result is True
    r.delete.assert_called_once()


def test_reset_user_limits_redis_error():
    with patch("services.rate_limit_service.get_redis", side_effect=redis.RedisError("x")):
        result = RateLimitService.reset_user_limits(42)
    assert result is False


# ---------------------------------------------------------------------------
# reset_all_limits (lines 564-572)
# ---------------------------------------------------------------------------


def test_reset_all_limits_with_keys():
    r = _make_redis()
    r.keys = MagicMock(return_value=[b"ct:rl:ep:_api:0", b"ct:rl:user:1:0"])
    with patch("services.rate_limit_service.get_redis", return_value=r):
        result = RateLimitService.reset_all_limits()
    assert result is True
    r.delete.assert_called_once()


def test_reset_all_limits_no_keys():
    r = _make_redis()
    r.keys = MagicMock(return_value=[])
    with patch("services.rate_limit_service.get_redis", return_value=r):
        result = RateLimitService.reset_all_limits()
    assert result is True


def test_reset_all_limits_redis_error():
    with patch("services.rate_limit_service.get_redis", side_effect=redis.RedisError("x")):
        result = RateLimitService.reset_all_limits()
    assert result is False


# ---------------------------------------------------------------------------
# invalidate_config_cache (lines 578-579)
# ---------------------------------------------------------------------------


def test_invalidate_config_cache_clears_cache():
    import services.rate_limit_service as _m

    _m._config_cache = {"configs": ["something"]}
    _m._config_cache_time = 9999999
    RateLimitService.invalidate_config_cache()
    assert _m._config_cache == {}
    assert _m._config_cache_time == 0
