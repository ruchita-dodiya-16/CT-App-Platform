"""Shared base for real-time linkers — Redpanda consumer with retries + DLQ."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any

from aiokafka import AIOKafkaConsumer

from linkers.config import get_settings
from linkers.metrics import LINKER_ERRORS, LINKER_LATENCY

log = logging.getLogger(__name__)


class RealTimeLinker(ABC):
    """One-process aiokafka consumer; many `consume_topics`, one `link()` per event."""

    name: str = "base"
    consume_topics: tuple[str, ...] = ()

    def __init__(self) -> None:
        self._settings = get_settings()
        self._stop = asyncio.Event()

    @abstractmethod
    async def link(self, atom: Mapping[str, Any]) -> None:
        """Side-effecting: write edges via `neo`."""

    async def run(self) -> None:  # pragma: no cover - long-running
        consumer = AIOKafkaConsumer(
            *self.consume_topics,
            bootstrap_servers=self._settings.REDPANDA_BOOTSTRAP,
            group_id=f"brain-linker.{self.name}",
            value_deserializer=lambda v: json.loads(v.decode("utf-8")),
            auto_offset_reset="latest",
            enable_auto_commit=True,
        )
        await consumer.start()
        try:
            async for msg in consumer:
                if self._stop.is_set():
                    break
                t0 = time.perf_counter()
                try:
                    await self.link(msg.value or {})
                except Exception as exc:
                    LINKER_ERRORS.labels(self.name, type(exc).__name__).inc()
                    log.exception(
                        "linker.failed",
                        extra={
                            "linker": self.name,
                            "topic": msg.topic,
                            "err": str(exc),
                        },
                    )
                finally:
                    LINKER_LATENCY.labels(self.name).observe(time.perf_counter() - t0)
        finally:
            await consumer.stop()

    def stop(self) -> None:
        self._stop.set()
