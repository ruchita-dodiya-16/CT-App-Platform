"""
Redis connection pool for high concurrency.

Provides:
- Connection pooling (50 connections)
- Automatic reconnection
- Health checks
- Both sync and async clients
- Distributed locking via redis_lock()
"""

import os
from contextlib import contextmanager
from typing import Optional

import redis
from redis import ConnectionPool

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Sync connection pool
_sync_pool: Optional[ConnectionPool] = None


def get_redis_pool() -> ConnectionPool:
    """Get or create Redis connection pool."""
    global _sync_pool
    if _sync_pool is None:
        _sync_pool = ConnectionPool.from_url(
            REDIS_URL,
            max_connections=50,
            socket_timeout=5,
            socket_connect_timeout=5,
            retry_on_timeout=True,
            health_check_interval=30,
        )
    return _sync_pool


def get_redis() -> redis.Redis:
    """
    Get Redis client from pool.

    Usage:
        r = get_redis()
        r.set("key", "value")
        value = r.get("key")
    """
    return redis.Redis(
        connection_pool=get_redis_pool(),
        decode_responses=True,
    )


@contextmanager
def redis_connection():
    """
    Context manager for Redis operations.

    Usage:
        with redis_connection() as r:
            r.set("key", "value")
    """
    client = get_redis()
    try:
        yield client
    finally:
        pass  # Connection returns to pool automatically


def get_pool_stats() -> dict:
    """Get Redis pool statistics."""
    pool = get_redis_pool()
    return {
        "max_connections": pool.max_connections,
        "current_connections": len(pool._in_use_connections),
        "available_connections": len(pool._available_connections),
    }


# Async Redis support
_async_pool = None


async def get_async_redis():
    """
    Get async Redis client for use in async functions.

    Usage:
        r = await get_async_redis()
        await r.set("key", "value")
    """
    import redis.asyncio as aioredis

    global _async_pool
    if _async_pool is None:
        _async_pool = await aioredis.from_url(
            REDIS_URL,
            max_connections=50,
            socket_timeout=5,
            decode_responses=True,
        )
    return _async_pool


async def close_async_pool():
    """Close async Redis pool on shutdown."""
    global _async_pool
    if _async_pool is not None:
        await _async_pool.close()
        _async_pool = None


# ── Distributed locking ────────────────────────────────────────────────────


class LockNotAcquired(Exception):
    """Raised when a distributed Redis lock cannot be acquired."""


@contextmanager
def redis_lock(key: str, timeout: int = 30, blocking_timeout: int = 5):
    """Distributed lock using Redis SET NX with automatic expiry.

    Args:
        key: Redis key for the lock (should be unique per logical resource).
        timeout: Seconds until the lock auto-expires (prevents deadlocks).
        blocking_timeout: Seconds to wait for the lock before raising.

    Raises:
        LockNotAcquired: When the lock cannot be obtained within blocking_timeout.

    Usage::

        try:
            with redis_lock(f"pr_analysis:{org_id}:{repo}:{pr_number}", timeout=2400):
                run_heavy_work()
        except LockNotAcquired:
            return {"ok": False, "error": "analysis_already_running"}
    """
    r = get_redis()
    lock = r.lock(key, timeout=timeout, blocking_timeout=blocking_timeout)
    acquired = lock.acquire(blocking=True)
    if not acquired:
        raise LockNotAcquired(f"Could not acquire lock: {key}")
    try:
        yield lock
    finally:
        try:
            lock.release()
        except redis.exceptions.LockNotOwnedError:
            pass
