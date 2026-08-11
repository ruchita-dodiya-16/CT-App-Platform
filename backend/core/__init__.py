"""
Core module - Configuration, caching, and utilities.

Submodules:
- cache: Thread-safe TTL cache
- redis_pool: Redis connection pooling
- circuit_breaker: Circuit breaker for external services
- async_utils: Async/sync bridge utilities
- metrics: Prometheus metrics

Import from submodules directly to avoid eager loading:
    from core.cache import TTLCache
    from core.redis_pool import get_redis
"""

__all__ = [
    # Submodules
    "cache",
    "redis_pool",
    "circuit_breaker",
    "async_utils",
    "metrics",
]
