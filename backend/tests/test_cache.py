"""Tests for core.cache TTLCache."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import time
from unittest.mock import MagicMock, patch

from core.cache import TTLCache, get_all_cache_stats


class TestTTLCacheBasics:
    def test_set_and_get(self):
        c = TTLCache(ttl_seconds=60, max_size=10, name="test")
        c.set("k1", "v1")
        assert c.get("k1") == "v1"

    def test_miss_returns_none(self):
        c = TTLCache(ttl_seconds=60, max_size=10)
        assert c.get("missing") is None

    def test_expiry(self):
        c = TTLCache(ttl_seconds=1, max_size=10)
        c.set("k", "v")
        time.sleep(1.1)
        assert c.get("k") is None

    def test_lru_eviction(self):
        c = TTLCache(ttl_seconds=60, max_size=2)
        c.set("a", 1)
        c.set("b", 2)
        c.set("c", 3)
        assert c.get("a") is None
        assert c.get("b") == 2
        assert c.get("c") == 3


class TestTTLCacheGetOrSet:
    def test_computes_on_miss(self):
        c = TTLCache(ttl_seconds=60, max_size=10)
        val = c.get_or_set("k", lambda: 42)
        assert val == 42
        assert c.get("k") == 42

    def test_returns_cached_on_hit(self):
        c = TTLCache(ttl_seconds=60, max_size=10)
        c.set("k", "first")
        val = c.get_or_set("k", lambda: "second")
        assert val == "first"


class TestTTLCacheInvalidation:
    def test_delete_key(self):
        c = TTLCache(ttl_seconds=60, max_size=10)
        c.set("k", 1)
        assert c.delete("k") is True
        assert c.get("k") is None
        assert c.delete("k") is False

    def test_invalidate_all(self):
        c = TTLCache(ttl_seconds=60, max_size=10)
        c.set("a", 1)
        c.set("b", 2)
        removed = c.invalidate()
        assert removed == 2
        assert c.get("a") is None

    def test_invalidate_pattern(self):
        c = TTLCache(ttl_seconds=60, max_size=10)
        c.set("user:1", "alice")
        c.set("user:2", "bob")
        c.set("org:1", "acme")
        removed = c.invalidate("user:")
        assert removed == 2
        assert c.get("org:1") == "acme"


class TestTTLCacheStats:
    def test_stats_structure(self):
        c = TTLCache(ttl_seconds=60, max_size=10, name="t")
        c.set("k", 1)
        c.get("k")
        c.get("miss")
        s = c.stats()
        assert s["name"] == "t"
        assert s["hits"] == 1
        assert s["misses"] == 1
        assert s["size"] == 1

    def test_global_cache_stats(self):
        stats = get_all_cache_stats()
        assert "roles" in stats
        assert "permissions" in stats
        assert "users" in stats
        assert "rate_limits" in stats


# ─────────────────────────────────────────────────────────────
# core.redis_pool — coverage for uncovered paths
# ─────────────────────────────────────────────────────────────


class TestRedisPool:
    def test_redis_connection_context_manager(self):
        from core.redis_pool import redis_connection

        mock_client = MagicMock()
        with patch("core.redis_pool.get_redis", return_value=mock_client):
            with redis_connection() as r:
                assert r is mock_client

    def test_get_pool_stats(self):
        from core.redis_pool import get_pool_stats

        mock_pool = MagicMock()
        mock_pool.max_connections = 50
        mock_pool._in_use_connections = set()
        mock_pool._available_connections = [MagicMock()]
        with patch("core.redis_pool.get_redis_pool", return_value=mock_pool):
            stats = get_pool_stats()
        assert stats["max_connections"] == 50
        assert stats["current_connections"] == 0
        assert stats["available_connections"] == 1
