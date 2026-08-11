"""Hot-path Redis cache with single-flight + event-driven invalidation.

Key shape: `{org_id}:{strategy}:{scope_hash}`. The "last_atom_event_time_for_scope"
component (V1 §8d.2 #1) is captured in `scope_hash` since the assembler hashes
the input fingerprint together with the most-recent affecting atom timestamp
fetched cheaply from a Neo4j scoped lookup.

Invalidation: the change_edge_linker emits a `brain.cache.invalidate` event
whenever atoms touching a Change land; the assembler subscribes (see
`prewarm.py`) and deletes the matching Change-scoped cache keys.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from prometheus_client import Counter

from brain_assembler.clients import redis_
from brain_assembler.config import get_settings

T = TypeVar("T")

CACHE_HIT = Counter(
    "brain_assembler_cache_hit_total",
    "Cache hits",
    ["strategy"],
)
CACHE_MISS = Counter(
    "brain_assembler_cache_miss_total",
    "Cache misses",
    ["strategy"],
)


def _hash_inputs(inputs: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(inputs, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]


class HotPathCache:
    """Per-process cache with stampede-protection.

    `single_flight(key, builder)` ensures concurrent misses do exactly ONE
    builder() call.
    """

    def __init__(self, ns: str | None = None) -> None:
        self._ns = ns or get_settings().REDIS_NAMESPACE
        self._inflight: dict[str, asyncio.Future[Any]] = {}
        self._lock = asyncio.Lock()

    def make_key(self, *, org_id: int, strategy: str, inputs: dict[str, Any]) -> str:
        scope = _hash_inputs(inputs)
        return f"asm:{org_id}:{strategy}:{scope}"

    def _ns_key(self, key: str) -> str:
        return f"{self._ns}:{key}"

    async def get(self, key: str) -> Any:
        client = (await redis_()).client
        raw = await client.get(self._ns_key(key))
        return json.loads(raw) if raw else None

    async def set(self, key: str, value: Any, ttl_s: int = 300) -> None:
        client = (await redis_()).client
        await client.set(self._ns_key(key), json.dumps(value, default=str), ex=ttl_s)

    async def invalidate_change(self, *, org_id: int, change_id: str) -> int:
        client = (await redis_()).client
        match = f"{self._ns}:asm:{org_id}:*"
        deleted = 0
        async for raw in client.scan_iter(match=match, count=200):
            payload = await client.get(raw)
            if not payload:
                continue
            try:
                obj = json.loads(payload)
            except json.JSONDecodeError:
                continue
            extras = (obj or {}).get("extras") or {}
            if extras.get("change_id") == change_id:
                await client.delete(raw)
                deleted += 1
        return deleted

    async def single_flight(
        self,
        key: str,
        builder: Callable[[], Awaitable[T]],
        *,
        ttl_s: int = 300,
        strategy: str = "default",
    ) -> tuple[T, bool]:
        """Returns (value, was_cache_hit)."""
        cached = await self.get(key)
        if cached is not None:
            CACHE_HIT.labels(strategy=strategy).inc()
            return cached, True

        async with self._lock:
            existing = self._inflight.get(key)
            if existing is not None:
                fut = existing
                owner = False
            else:
                fut = asyncio.get_running_loop().create_future()
                self._inflight[key] = fut
                owner = True

        if not owner:
            return await fut, False

        try:
            CACHE_MISS.labels(strategy=strategy).inc()
            value = await builder()
            await self.set(key, value, ttl_s=ttl_s)
            fut.set_result(value)
            return value, False
        except Exception as exc:
            fut.set_exception(exc)
            raise
        finally:
            async with self._lock:
                self._inflight.pop(key, None)


_cache: HotPathCache | None = None


def get_cache() -> HotPathCache:
    global _cache
    if _cache is None:
        _cache = HotPathCache()
    return _cache


def clamp_ttl(timeout_ms: int) -> int:
    """TTL is at least 30s and at most 10min, scaled to the call timeout."""
    return max(30, min(600, int(timeout_ms / 100) * 10))


def now_ms() -> int:
    return int(time.time() * 1000)
