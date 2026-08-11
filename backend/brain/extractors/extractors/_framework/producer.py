"""Shared aiokafka producer (worker-process scoped)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from aiokafka import AIOKafkaProducer

from extractors._framework.config import get_settings


class _Producer:
    def __init__(self) -> None:
        self._p: AIOKafkaProducer | None = None
        self._lock = asyncio.Lock()

    async def get(self) -> AIOKafkaProducer:
        async with self._lock:
            if self._p is None:
                settings = get_settings()
                self._p = AIOKafkaProducer(
                    bootstrap_servers=settings.REDPANDA_BOOTSTRAP,
                    client_id="brain-extractor",
                    acks="all",
                    enable_idempotence=True,
                    compression_type="gzip",
                    value_serializer=lambda v: json.dumps(v, default=str).encode(
                        "utf-8"
                    ),
                    key_serializer=lambda k: (
                        str(k).encode("utf-8") if k is not None else None
                    ),
                    linger_ms=10,
                )
                await self._p.start()
        return self._p

    async def emit(
        self, *, topic: str, key: str | int | None, payload: Mapping[str, Any]
    ) -> None:
        p = await self.get()
        await p.send_and_wait(topic, value=dict(payload), key=key)

    async def close(self) -> None:
        if self._p:
            await self._p.stop()
            self._p = None


producer = _Producer()
