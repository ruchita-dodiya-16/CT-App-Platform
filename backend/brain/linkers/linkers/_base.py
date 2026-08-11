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

    # Seconds to wait before re-creating the consumer after the consume loop
    # dies with an unexpected error. Capped so a persistent fault doesn't busy
    # loop while still recovering quickly from transient broker hiccups.
    _RESTART_BACKOFF_S: tuple[float, ...] = (1.0, 2.0, 5.0, 10.0, 30.0)

    async def run(self) -> None:  # pragma: no cover - long-running
        """Supervise the consume loop so the task stays a live group member.

        A failure *inside* the consume loop — broker batch decompression
        (e.g. a missing snappy codec), JSON deserialization of a poison
        message, or a transient broker disconnect — is raised by
        ``async for msg in consumer`` itself, i.e. *outside* the per-message
        ``link()`` try/except. Historically that exception escaped, hit the
        ``finally: consumer.stop()`` and silently killed the asyncio task
        (LeaveGroup, group goes Empty, no traceback). We now log it at ERROR
        with a full traceback and re-create the consumer with backoff so the
        linker self-heals instead of disappearing.
        """
        attempt = 0
        while not self._stop.is_set():
            try:
                await self._consume_once()
                # Clean exit (stop requested mid-iteration); leave the loop.
                break
            except asyncio.CancelledError:
                # Cooperative shutdown from runtime.main(): propagate.
                raise
            except BaseException as exc:  # noqa: BLE001 - supervisor must catch all
                LINKER_ERRORS.labels(self.name, type(exc).__name__).inc()
                log.exception(
                    "linker.consume_loop_crashed",
                    extra={
                        "linker": self.name,
                        "err": str(exc),
                        "err_type": type(exc).__name__,
                    },
                )
                if self._stop.is_set():
                    break
                backoff = self._RESTART_BACKOFF_S[
                    min(attempt, len(self._RESTART_BACKOFF_S) - 1)
                ]
                attempt += 1
                log.warning(
                    "linker.consume_loop_restarting",
                    extra={"linker": self.name, "backoff_s": backoff, "attempt": attempt},
                )
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass

    async def _consume_once(self) -> None:
        """Create, drain and tear down a single consumer instance."""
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
