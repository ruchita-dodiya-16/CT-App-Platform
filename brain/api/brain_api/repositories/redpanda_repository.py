"""Async Redpanda producer wrapper (aiokafka).

Single shared producer per process. Keys = `org_id` so all atoms for a tenant
land on the same partition (the change_edge_linker depends on this).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from aiokafka import AIOKafkaProducer

from brain_api.config import Settings, get_settings
from brain_api.logging_config import get_logger

_log = get_logger(__name__)


class RedpandaProducer:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._producer: AIOKafkaProducer | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        self._producer = AIOKafkaProducer(
            bootstrap_servers=self._settings.REDPANDA_BOOTSTRAP,
            client_id="brain-api",
            acks="all",
            enable_idempotence=True,
            compression_type="gzip",
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            key_serializer=lambda k: str(k).encode("utf-8") if k is not None else None,
            linger_ms=10,
            request_timeout_ms=10000,
        )
        await self._producer.start()
        _log.info(
            "redpanda.producer.started", bootstrap=self._settings.REDPANDA_BOOTSTRAP
        )

    async def close(self) -> None:
        if self._producer:
            await self._producer.stop()
            self._producer = None

    async def emit(
        self,
        *,
        topic: str,
        payload: Mapping[str, Any],
        key: str | int,
    ) -> None:
        if self._producer is None:
            raise RuntimeError("RedpandaProducer not started")
        await self._producer.send_and_wait(topic, value=dict(payload), key=key)
        _log.debug("redpanda.emit", topic=topic, key=str(key))

    async def emit_batch(
        self,
        *,
        topic: str,
        items: list[tuple[str | int, Mapping[str, Any]]],
    ) -> None:
        if self._producer is None:
            raise RuntimeError("RedpandaProducer not started")
        # Send all in parallel; aiokafka batches under the hood.
        await asyncio.gather(
            *(
                self._producer.send_and_wait(topic, value=dict(payload), key=key)
                for key, payload in items
            )
        )
        _log.debug("redpanda.emit_batch", topic=topic, n=len(items))


_singleton: RedpandaProducer | None = None
_singleton_lock = asyncio.Lock()


async def redpanda_producer() -> RedpandaProducer:
    global _singleton
    async with _singleton_lock:
        if _singleton is None:
            p = RedpandaProducer()
            await p.start()
            _singleton = p
    return _singleton
