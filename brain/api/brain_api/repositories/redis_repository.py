"""Async Redis client + single-flight helper.

Single-flight: when N concurrent callers ask for the same cache key and miss,
only ONE of them executes the builder; the others wait on the same Future
and receive the same result. Prevents cache stampedes (V1 §12).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import redis.asyncio as aioredis

from brain_api.config import Settings, get_settings
from brain_api.logging_config import get_logger

_log = get_logger(__name__)

T = TypeVar("T")


class RedisClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._redis: aioredis.Redis | None = None
        self._inflight: dict[str, asyncio.Future[Any]] = {}
        self._inflight_lock = asyncio.Lock()

    async def start(self) -> None:
        self._redis = aioredis.from_url(
            self._settings.REDIS_URL, encoding="utf-8", decode_responses=True
        )
        await self._redis.ping()
        _log.info("redis.connected", url=self._settings.REDIS_URL)

    async def close(self) -> None:
        if self._redis:
            await self._redis.close()
            self._redis = None

    @property
    def client(self) -> aioredis.Redis:
        if self._redis is None:
            raise RuntimeError("RedisClient not started")
        return self._redis

    def _ns(self, key: str) -> str:
        return f"{self._settings.REDIS_NAMESPACE}:{key}"

    async def get_json(self, key: str) -> Any:
        raw = await self.client.get(self._ns(key))
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    async def set_json(self, key: str, value: Any, *, ttl_s: int | None = None) -> None:
        ttl = ttl_s or self._settings.REDIS_CACHE_TTL_S
        await self.client.set(self._ns(key), json.dumps(value, default=str), ex=ttl)

    async def delete(self, *keys: str) -> int:
        if not keys:
            return 0
        ns_keys = [self._ns(k) for k in keys]
        return await self.client.delete(*ns_keys)

    async def invalidate_prefix(self, prefix: str) -> int:
        """SCAN-based invalidation; safer than KEYS for large dbs."""
        ns_prefix = self._ns(prefix)
        match = f"{ns_prefix}*"
        deleted = 0
        async for key in self.client.scan_iter(match=match, count=200):
            await self.client.delete(key)
            deleted += 1
        return deleted

    async def single_flight(
        self,
        key: str,
        builder: Callable[[], Awaitable[T]],
        *,
        ttl_s: int | None = None,
    ) -> T:
        """Cache get-or-build with stampede protection."""
        cached = await self.get_json(key)
        if cached is not None:
            return cached  # type: ignore[no-any-return]

        async with self._inflight_lock:
            existing = self._inflight.get(key)
            if existing is not None:
                fut = existing
                owner = False
            else:
                loop = asyncio.get_running_loop()
                fut = loop.create_future()
                self._inflight[key] = fut
                owner = True

        if not owner:
            return await fut  # type: ignore[no-any-return]

        try:
            t0 = time.perf_counter()
            value = await builder()
            await self.set_json(key, value, ttl_s=ttl_s)
            _log.info(
                "redis.single_flight.built",
                key=key,
                elapsed_ms=int((time.perf_counter() - t0) * 1000),
            )
            fut.set_result(value)
            return value
        except Exception as exc:
            fut.set_exception(exc)
            raise
        finally:
            async with self._inflight_lock:
                self._inflight.pop(key, None)


_singleton: RedisClient | None = None
_singleton_lock = asyncio.Lock()


async def redis_client() -> RedisClient:
    global _singleton
    async with _singleton_lock:
        if _singleton is None:
            r = RedisClient()
            await r.start()
            _singleton = r
    return _singleton
