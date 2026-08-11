"""
Thread-safe caching with TTL and size limits.

Provides LRU cache with:
- Thread-safe operations (RLock)
- Automatic TTL expiration
- Max size with LRU eviction
- Atomic get-or-set operations
"""

import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Optional, TypeVar

T = TypeVar("T")


class TTLCache:
    """
    Thread-safe cache with TTL and max size.

    Features:
    - Thread-safe with RLock (reentrant)
    - Automatic expiration based on TTL
    - LRU eviction when max size reached
    - Atomic get-or-set operations

    Usage:
        cache = TTLCache(ttl_seconds=300, max_size=1000)
        cache.set("key", value)
        value = cache.get("key")

        # Atomic get-or-compute
        value = cache.get_or_set("key", lambda: expensive_computation())
    """

    def __init__(self, ttl_seconds: int = 300, max_size: int = 1000, name: str = "cache"):
        self.ttl = ttl_seconds
        self.max_size = max_size
        self.name = name
        self._cache: OrderedDict[str, tuple] = OrderedDict()
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Optional[Any]:
        """Get value from cache if not expired."""
        with self._lock:
            if key not in self._cache:
                self._misses += 1
                return None

            value, timestamp = self._cache[key]
            if time.time() - timestamp > self.ttl:
                del self._cache[key]
                self._misses += 1
                return None

            # Move to end (LRU)
            self._cache.move_to_end(key)
            self._hits += 1
            return value

    def set(self, key: str, value: Any) -> None:
        """Set value in cache."""
        with self._lock:
            # Remove oldest if at max size
            while len(self._cache) >= self.max_size:
                self._cache.popitem(last=False)

            self._cache[key] = (value, time.time())
            self._cache.move_to_end(key)

    def get_or_set(self, key: str, factory: Callable[[], T]) -> T:
        """
        Get from cache or compute and store.
        Thread-safe: only one thread computes if cache miss.
        """
        # Fast path: check cache
        value = self.get(key)
        if value is not None:
            return value

        # Slow path: compute with lock
        with self._lock:
            # Double-check after acquiring lock
            if key in self._cache:
                val, ts = self._cache[key]
                if time.time() - ts <= self.ttl:
                    self._cache.move_to_end(key)
                    return val

            # Compute and cache
            value = factory()
            self.set(key, value)
            return value

    def delete(self, key: str) -> bool:
        """Delete specific key from cache."""
        with self._lock:
            if key in self._cache:
                del self._cache[key]
                return True
            return False

    def invalidate(self, pattern: str = None) -> int:
        """
        Invalidate cache entries.

        Args:
            pattern: If None, clear all. Otherwise, delete keys containing pattern.

        Returns:
            Number of entries removed.
        """
        with self._lock:
            if pattern is None:
                count = len(self._cache)
                self._cache.clear()
                return count

            keys_to_delete = [k for k in self._cache if pattern in k]
            for key in keys_to_delete:
                del self._cache[key]
            return len(keys_to_delete)

    def stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        with self._lock:
            total = self._hits + self._misses
            hit_rate = (self._hits / total * 100) if total > 0 else 0
            return {
                "name": self.name,
                "size": len(self._cache),
                "max_size": self.max_size,
                "ttl_seconds": self.ttl,
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate_percent": round(hit_rate, 2),
            }


# Global cache instances for different use cases
role_cache = TTLCache(ttl_seconds=300, max_size=100, name="roles")

permission_cache = TTLCache(ttl_seconds=60, max_size=1000, name="permissions")

user_cache = TTLCache(ttl_seconds=60, max_size=500, name="users")

rate_limit_config_cache = TTLCache(ttl_seconds=60, max_size=100, name="rate_limit_configs")

plan_cache = TTLCache(ttl_seconds=600, max_size=20, name="plans")

plugin_cache = TTLCache(ttl_seconds=300, max_size=200, name="plugins")


def get_all_cache_stats() -> Dict[str, Dict[str, Any]]:
    """Get statistics for all caches."""
    return {
        "roles": role_cache.stats(),
        "permissions": permission_cache.stats(),
        "users": user_cache.stats(),
        "rate_limits": rate_limit_config_cache.stats(),
        "plans": plan_cache.stats(),
        "plugins": plugin_cache.stats(),
    }
