"""Tests for Redis-backed rate limiting service."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

import redis

from services.rate_limit_service import (
    DEFAULT_CONFIGS,
    RateLimitConfig,
    RateLimitService,
    RateLimitType,
)


def _fake_redis(**counters):
    """Mock Redis client with per-key counter tracking."""
    r = MagicMock()
    store = dict(counters)

    def incr(key):
        store[key] = store.get(key, 0) + 1
        return store[key]

    def get(key):
        return store.get(key)

    r.incr = MagicMock(side_effect=incr)
    r.get = MagicMock(side_effect=get)
    r.expire = MagicMock()
    r.set = MagicMock()
    r.keys = MagicMock(return_value=[])
    r.delete = MagicMock()
    return r


class TestRateLimitConfig:
    def test_to_dict_roundtrip(self):
        cfg = RateLimitConfig(
            name="test",
            limit_type=RateLimitType.PREFIX,
            pattern="/api",
            requests_per_window=50,
            window_seconds=30,
        )
        d = cfg.to_dict()
        restored = RateLimitConfig.from_dict(d)
        assert restored.name == "test"
        assert restored.limit_type == RateLimitType.PREFIX
        assert restored.requests_per_window == 50

    def test_from_dict_defaults(self):
        cfg = RateLimitConfig.from_dict({})
        assert cfg.limit_type == RateLimitType.GLOBAL
        assert cfg.requests_per_window == 100


class TestMatchPattern:
    def test_global_matches_any(self):
        cfg = RateLimitConfig(
            limit_type=RateLimitType.GLOBAL,
            pattern="*",
        )
        assert (
            RateLimitService._match_pattern(
                "/anything",
                cfg,
            )
            is True
        )

    def test_exact_match(self):
        cfg = RateLimitConfig(
            limit_type=RateLimitType.EXACT,
            pattern="/api/contact",
        )
        assert (
            RateLimitService._match_pattern(
                "/api/contact",
                cfg,
            )
            is True
        )
        assert (
            RateLimitService._match_pattern(
                "/api/contact/",
                cfg,
            )
            is True
        )
        assert (
            RateLimitService._match_pattern(
                "/api/other",
                cfg,
            )
            is False
        )

    def test_prefix_match(self):
        cfg = RateLimitConfig(
            limit_type=RateLimitType.PREFIX,
            pattern="/admin",
        )
        assert (
            RateLimitService._match_pattern(
                "/admin/users",
                cfg,
            )
            is True
        )
        assert (
            RateLimitService._match_pattern(
                "/api/admin",
                cfg,
            )
            is False
        )

    def test_regex_match(self):
        cfg = RateLimitConfig(
            limit_type=RateLimitType.REGEX,
            pattern=r"/api/v\d+/.*",
        )
        assert (
            RateLimitService._match_pattern(
                "/api/v1/users",
                cfg,
            )
            is True
        )
        assert (
            RateLimitService._match_pattern(
                "/web/page",
                cfg,
            )
            is False
        )


class TestCheckRateLimit:
    @patch("services.rate_limit_service.get_redis")
    @patch.object(RateLimitService, "get_matching_config")
    def test_allowed_request(self, mock_config, mock_redis):
        mock_config.return_value = RateLimitConfig(
            name="test",
            requests_per_window=100,
            window_seconds=60,
        )
        mock_redis.return_value = _fake_redis()

        allowed, info = RateLimitService.check_rate_limit(
            "/api/test",
        )
        assert allowed is True
        assert info["remaining"] == 99

    @patch("services.rate_limit_service.get_redis")
    @patch.object(RateLimitService, "get_matching_config")
    def test_rate_limited(self, mock_config, mock_redis):
        mock_config.return_value = RateLimitConfig(
            name="tight",
            requests_per_window=1,
            window_seconds=60,
        )
        r = _fake_redis()
        r.incr = MagicMock(return_value=2)
        mock_redis.return_value = r

        allowed, info = RateLimitService.check_rate_limit(
            "/api/test",
        )
        assert allowed is False
        assert info["remaining"] == 0
        assert info["retry_after"] > 0

    @patch("services.rate_limit_service.get_redis")
    @patch.object(RateLimitService, "get_matching_config")
    def test_per_user_limit(self, mock_config, mock_redis):
        mock_config.return_value = RateLimitConfig(
            name="user_limit",
            requests_per_window=1000,  # DDoS circuit-breaker (high)
            window_seconds=60,
            user_requests_per_window=1,  # per-identity limit (tight)
            user_window_seconds=60,
        )
        r = MagicMock()
        # identity counter returns 2 → exceeds user_requests_per_window=1
        # endpoint counter is never reached because identity check blocks first
        r.incr = MagicMock(return_value=2)
        r.expire = MagicMock()
        mock_redis.return_value = r

        allowed, info = RateLimitService.check_rate_limit(
            "/api/test",
            user_id=42,
        )
        assert allowed is False
        assert info["limit_type"] == "user"

    @patch("services.rate_limit_service.get_redis")
    @patch.object(RateLimitService, "get_matching_config")
    def test_per_ip_limit_unauthenticated(self, mock_config, mock_redis):
        """Unauthenticated request limited by IP, not by shared endpoint counter."""
        mock_config.return_value = RateLimitConfig(
            name="ip_limit",
            requests_per_window=5000,  # DDoS circuit-breaker (high)
            window_seconds=60,
            user_requests_per_window=5,  # per-IP limit
            user_window_seconds=60,
        )
        r = MagicMock()
        # ip identity counter exceeds limit; endpoint counter is never reached
        r.incr = MagicMock(return_value=6)
        r.expire = MagicMock()
        mock_redis.return_value = r

        allowed, info = RateLimitService.check_rate_limit(
            "/api/test",
            user_id=None,
            client_ip="10.0.0.1",
        )
        assert allowed is False
        assert info["limit_type"] == "ip"

    @patch("services.rate_limit_service.get_redis")
    @patch.object(RateLimitService, "get_matching_config")
    def test_two_ips_independent(self, mock_config, mock_redis):
        """Flooding from one IP must not block requests from another IP."""
        mock_config.return_value = RateLimitConfig(
            name="tight",
            requests_per_window=5000,
            window_seconds=60,
            user_requests_per_window=3,
            user_window_seconds=60,
        )
        store: dict = {}

        def incr(key):
            store[key] = store.get(key, 0) + 1
            return store[key]

        r = MagicMock()
        r.incr = MagicMock(side_effect=incr)
        r.get = MagicMock(side_effect=lambda k: store.get(k))
        r.expire = MagicMock()
        mock_redis.return_value = r

        # Flood from IP A (4 requests, limit=3 → 4th is blocked)
        for i in range(3):
            RateLimitService.check_rate_limit("/api/test", client_ip="1.1.1.1")
        allowed_a, _ = RateLimitService.check_rate_limit("/api/test", client_ip="1.1.1.1")
        assert allowed_a is False

        # IP B has a clean counter and must still be allowed
        allowed_b, info_b = RateLimitService.check_rate_limit("/api/test", client_ip="2.2.2.2")
        assert allowed_b is True

    @patch("services.rate_limit_service.get_redis")
    @patch.object(RateLimitService, "get_matching_config")
    def test_redis_error_fails_open(self, mock_cfg, mock_redis):
        mock_cfg.return_value = RateLimitConfig(
            name="test",
            requests_per_window=100,
            window_seconds=60,
        )
        mock_redis.return_value.incr.side_effect = redis.RedisError("down")

        allowed, info = RateLimitService.check_rate_limit(
            "/api/test",
        )
        assert allowed is True
        assert info["limit_type"] == "error"


class TestGetMatchingConfig:
    @patch.object(
        RateLimitService,
        "_get_configs_from_redis",
    )
    def test_priority_ordering(self, mock_configs):
        low = RateLimitConfig(
            name="global",
            limit_type=RateLimitType.GLOBAL,
            pattern="*",
            priority=0,
            enabled=True,
        )
        high = RateLimitConfig(
            name="admin",
            limit_type=RateLimitType.PREFIX,
            pattern="/admin",
            priority=10,
            enabled=True,
        )
        mock_configs.return_value = [low, high]

        result = RateLimitService.get_matching_config(
            "/admin/users",
        )
        assert result.name == "admin"

    @patch.object(
        RateLimitService,
        "_get_configs_from_redis",
    )
    def test_falls_back_to_global(self, mock_configs):
        global_cfg = RateLimitConfig(
            name="global",
            limit_type=RateLimitType.GLOBAL,
            pattern="*",
            priority=0,
            enabled=True,
        )
        mock_configs.return_value = [global_cfg]

        result = RateLimitService.get_matching_config(
            "/unknown/path",
        )
        assert result.name == "global"


class TestDefaultConfigs:
    def test_default_configs_not_empty(self):
        assert len(DEFAULT_CONFIGS) > 0

    def test_auth_login_has_hard_limit(self):
        login = next(c for c in DEFAULT_CONFIGS if c.name == "auth_login_limit")
        assert login.pattern == "/v1/auth/login"
        # Per-identity limit (primary enforcement)
        assert login.user_requests_per_window == 20
        # DDoS circuit-breaker is 50× the per-identity limit
        assert login.requests_per_window == 50 * login.user_requests_per_window
        assert login.priority == 100

    def test_plugin_connect_regex(self):
        rule = next(c for c in DEFAULT_CONFIGS if c.name == "plugin_connect_limit")
        assert rule.limit_type == RateLimitType.REGEX
        assert rule.priority == 90

    def test_global_default_lowest_priority(self):
        global_cfg = next(c for c in DEFAULT_CONFIGS if c.name == "global_default")
        assert global_cfg.priority == 0
        assert global_cfg.limit_type == RateLimitType.GLOBAL

    def test_all_v1_paths(self):
        """Every non-global rule should target a /v1/ path."""
        for cfg in DEFAULT_CONFIGS:
            if cfg.limit_type != RateLimitType.GLOBAL:
                assert "/v1/" in cfg.pattern, f"{cfg.name} pattern missing /v1/ prefix"
