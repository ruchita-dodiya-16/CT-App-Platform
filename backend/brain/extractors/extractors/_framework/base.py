"""BaseExtractor + lifecycle.

Every extractor inherits one of:
  - `WebhookExtractor`  — driven by Redpanda consumer over `raw.<source>`
  - `PollingExtractor`  — Celery beat-driven cron over upstream HTTP / files

Lifecycle (fixed): `parse → validate → pii_gate → batch → emit`.
Retries (3, exponential), DLQ on permanent fail, metrics on every phase.
"""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog

from extractors._framework.batch_writer import BatchWriter
from extractors._framework.config import get_settings
from extractors._framework.dlq import dlq_emit
from extractors._framework.metrics import (
    EXTRACTOR_EVENTS_IN,
    EXTRACTOR_LATENCY,
)
from extractors._framework.neo4j_writer import Neo4jWriter
from extractors._framework.pii_gate import PIIGate

_log = structlog.get_logger("brain_extractors.base")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class ExtractorContext:
    """Per-event context — request_id, org_id, change_id (if known)."""

    request_id: str
    org_id: int
    change_id: str | None = None


@dataclass
class ExtractorResult:
    atoms: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)


class BaseExtractor(ABC):
    """Abstract base. Subclasses implement `parse()`."""

    name: str = "base"
    target_topics: tuple[str, ...] = ()
    pii_allowlist: tuple[str, ...] = ()  # field names that bypass PII redaction
    pii_passthrough_types: tuple[str, ...] = ()
    reemit_atoms: bool = True

    def __init__(self) -> None:
        self._settings = get_settings()
        self._writer: Neo4jWriter | None = None
        self._batch: BatchWriter | None = None
        self._gate: PIIGate | None = None

    async def setup(self) -> None:
        self._writer = Neo4jWriter()
        await self._writer.start()
        self._batch = BatchWriter(
            extractor=self.name,
            neo4j_writer=self._writer,
            reemit_atoms=self.reemit_atoms,
        )
        self._gate = PIIGate(
            extractor=self.name,
            allowed_text_fields=self.pii_allowlist,
            strict=self._settings.BRAIN_PII_GATE_STRICT,
        )

    async def teardown(self) -> None:
        if self._batch:
            await self._batch.flush()
        if self._writer:
            await self._writer.close()

    @abstractmethod
    async def parse(self, raw: Mapping[str, Any], ctx: ExtractorContext) -> ExtractorResult:
        """Return atoms + edges from a raw event. NEVER returns None."""

    async def handle(self, raw: Mapping[str, Any], ctx: ExtractorContext, *, retries: int = 3) -> None:
        """Lifecycle: parse → validate → pii_gate → batch."""
        if self._gate is None or self._batch is None:
            await self.setup()
        gate = self._gate
        batch = self._batch
        assert gate and batch

        EXTRACTOR_EVENTS_IN.labels(extractor=self.name, topic="?").inc()
        attempt = 0
        backoff_s = 0.5
        while True:
            attempt += 1
            t0 = time.perf_counter()
            try:
                # parse
                t_parse = time.perf_counter()
                result = await self.parse(raw, ctx)
                EXTRACTOR_LATENCY.labels(extractor=self.name, phase="parse").observe(time.perf_counter() - t_parse)
                # validate (subclass may have already)
                # pii_gate
                t_pii = time.perf_counter()
                gated_atoms: list[dict[str, Any]] = []
                for atom in result.atoms:
                    if atom.get("type") in self.pii_passthrough_types:
                        payload = atom.get("payload") or {}
                        evidence = atom.get("evidence")
                    else:
                        payload, _ = gate.scan_payload(atom.get("payload") or {})
                        evidence, _ = gate.scan_text(atom.get("evidence"))
                    atom = {
                        **atom,
                        "payload": payload,
                        "evidence": evidence,
                        "ingest_time": atom.get("ingest_time") or _now_iso(),
                        "valid_from": atom.get("valid_from") or _now_iso(),
                    }
                    gated_atoms.append(atom)
                EXTRACTOR_LATENCY.labels(extractor=self.name, phase="pii").observe(time.perf_counter() - t_pii)
                # batch
                t_batch = time.perf_counter()
                await batch.add(gated_atoms)
                EXTRACTOR_LATENCY.labels(extractor=self.name, phase="batch").observe(time.perf_counter() - t_batch)
                EXTRACTOR_LATENCY.labels(extractor=self.name, phase="total").observe(time.perf_counter() - t0)
                return
            except Exception as exc:
                _log.warning(
                    "extractor.handle_error",
                    extractor=self.name,
                    attempt=attempt,
                    error=str(exc),
                )
                if attempt >= retries:
                    await dlq_emit(
                        extractor=self.name,
                        reason="handle_failed",
                        raw=raw,
                        error=str(exc),
                    )
                    return
                await asyncio.sleep(backoff_s)
                backoff_s *= 2


class WebhookExtractor(BaseExtractor):
    """Subscribes to one or more raw.* topics."""

    consume_topics: tuple[str, ...] = ()

    async def consume_loop(self) -> None:  # pragma: no cover - long-running
        import json

        from aiokafka import AIOKafkaConsumer

        def _safe_json_value(v: object) -> dict[str, Any] | None:
            """Deserialise a Kafka value to dict, returning *None* on bad JSON
            so the consume loop can DLQ the record instead of crashing."""
            try:
                if v is None:
                    return {}
                if isinstance(v, dict):
                    return v
                if isinstance(v, str):
                    return json.loads(v)
                if isinstance(v, (bytes, bytearray, memoryview)):
                    return json.loads(bytes(v))
                return json.loads(str(v))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                _log.warning("kafka_json_decode_error", error=str(exc))
                return None

        await self.setup()
        consumer = AIOKafkaConsumer(
            *self.consume_topics,
            bootstrap_servers=self._settings.REDPANDA_BOOTSTRAP,
            group_id=f"brain-extractor.{self.name}",
            auto_offset_reset=self._settings.BRAIN_STREAM_KAFKA_AUTO_OFFSET_RESET,
            enable_auto_commit=True,
        )
        await consumer.start()
        flush_task = asyncio.create_task(self._periodic_flush())
        try:
            async for msg in consumer:
                EXTRACTOR_EVENTS_IN.labels(extractor=self.name, topic=msg.topic).inc()
                value = _safe_json_value(msg.value)
                if value is None:
                    await dlq_emit(
                        extractor=self.name,
                        reason="json_decode_error",
                        raw={"topic": msg.topic, "partition": msg.partition, "offset": msg.offset},
                    )
                    continue
                if not isinstance(value, dict):
                    _log.warning(
                        "kafka_non_dict_value",
                        extractor=self.name,
                        topic=msg.topic,
                        value_type=type(value).__name__,
                    )
                    await dlq_emit(
                        extractor=self.name,
                        reason="kafka_non_dict_value",
                        raw={"repr": repr(value)[:500]},
                    )
                    continue
                ctx = ExtractorContext(
                    request_id=f"{msg.topic}:{msg.partition}:{msg.offset}",
                    org_id=int(value.get("org_id") or 0),
                    change_id=value.get("change_id"),
                )
                if ctx.org_id <= 0:
                    await dlq_emit(extractor=self.name, reason="missing_org_id", raw=value)
                    continue
                await self.handle(value, ctx)
                await self._batch.maybe_flush()  # type: ignore[union-attr]
        finally:
            flush_task.cancel()
            try:
                await flush_task
            except asyncio.CancelledError:
                pass
            await consumer.stop()
            await self.teardown()

    async def _periodic_flush(self) -> None:
        """Flush sparse streams that may not receive a second event soon."""
        interval = max(1.0, self._settings.BRAIN_BATCH_TIMEOUT_MS / 1000.0)
        while True:
            await asyncio.sleep(interval)
            if self._batch:
                await self._batch.maybe_flush()


class PollingExtractor(BaseExtractor):
    """Celery-beat cron-driven polling extractor."""

    polling_topic: str = "raw.intel"

    @abstractmethod
    async def poll(self) -> AsyncIterable[Mapping[str, Any]]:
        """Yield raw events; the framework will call `parse()` on each."""

    async def run_one(self, *, default_org_id: int) -> int:
        """Run one polling iteration; returns events processed.

        ``default_org_id`` may be ``0`` (the system tenant used for shared
        external-feed atoms — see ``brain/docs/adr/012-external-feed-minio-cache.md``
        and ``intel_overlay_linker``); negative values are still rejected.
        """
        await self.setup()
        n = 0
        try:
            async for raw in self.poll():
                ctx = ExtractorContext(
                    request_id=f"{self.name}-poll-{int(time.time())}",
                    org_id=int(raw.get("org_id") if raw.get("org_id") is not None else default_org_id),
                )
                if ctx.org_id < 0:
                    await dlq_emit(extractor=self.name, reason="missing_org_id", raw=raw)
                    continue
                await self.handle(raw, ctx)
                n += 1
            await self._batch.flush() if self._batch else None
        finally:
            await self.teardown()
        return n
