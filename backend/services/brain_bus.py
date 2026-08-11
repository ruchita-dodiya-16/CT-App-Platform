"""Lightweight Redpanda producer for the main backend.

Emits events directly to ``raw.*`` topics so the Brain extractors can
consume them without going through the HTTP-based brain_bridge outbox.

The backend container shares the ``appnet`` Docker network with Redpanda,
so ``redpanda:9092`` is reachable.  ``aiokafka`` is already available in
the backend image (transitive dependency).

Usage from sync FastAPI endpoints::

    from services.brain_bus import emit_raw

    emit_raw("raw.governance", org_id=1, payload={...})
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

_log = logging.getLogger(__name__)

_BOOTSTRAP = os.getenv("REDPANDA_BOOTSTRAP", "redpanda:9092")


def emit_raw(topic: str, *, org_id: int, payload: dict[str, Any]) -> bool:
    """Fire-and-forget produce to a Redpanda ``raw.*`` topic.

    Safe to call from synchronous FastAPI endpoint code (which runs in a
    threadpool).  Creates a throwaway event-loop + producer for simplicity;
    production workloads may want a persistent connection.

    Returns True on success, False on error (never raises).
    """
    try:
        asyncio.run(_produce(topic, org_id, payload))
        return True
    except Exception:
        _log.exception("brain_bus.emit_raw failed topic=%s org_id=%s", topic, org_id)
        return False


async def _produce(topic: str, org_id: int, payload: dict[str, Any]) -> None:
    from aiokafka import AIOKafkaProducer

    producer = AIOKafkaProducer(
        bootstrap_servers=_BOOTSTRAP,
        client_id="backend-brain-bus",
        acks="all",
        value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
        key_serializer=lambda k: str(k).encode("utf-8") if k is not None else None,
        request_timeout_ms=5000,
    )
    await producer.start()
    try:
        await producer.send_and_wait(topic, value=payload, key=org_id)
        _log.info("brain_bus.emit_raw ok topic=%s org_id=%s", topic, org_id)
    finally:
        await producer.stop()
