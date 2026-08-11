"""Common helper to emit FeedbackAtom to the bus."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from aiokafka import AIOKafkaProducer
from ulid import ULID

from learning.config import get_settings

_PRODUCER: AIOKafkaProducer | None = None


async def _producer() -> AIOKafkaProducer:
    global _PRODUCER
    if _PRODUCER is None:
        import json

        s = get_settings()
        _PRODUCER = AIOKafkaProducer(
            bootstrap_servers=s.REDPANDA_BOOTSTRAP,
            client_id="brain-learning-feedback",
            acks="all",
            enable_idempotence=True,
            compression_type="gzip",
            value_serializer=lambda v: json.dumps(v, default=str).encode("utf-8"),
            key_serializer=lambda k: str(k).encode("utf-8") if k is not None else None,
        )
        await _PRODUCER.start()
    return _PRODUCER


async def emit_feedback(
    *,
    org_id: int,
    atom_id: str | None,
    change_id: str | None,
    actor: str,
    surface: Literal["slack", "ide", "pr_review", "frontend"],
    verdict: Literal[
        "correct", "false_positive", "stale", "useful", "useless", "approve", "reject"
    ],
    rationale: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    fid = f"fb_{org_id}_{ULID()}"
    p = await _producer()
    payload = {
        "id": fid,
        "org_id": org_id,
        "type": "feedback",
        "schema_version": "atom.v1",
        "source_system": f"learning_feedback:{surface}",
        "detection_method": "human",
        "confidence": 1.0,
        "change_id": change_id,
        "change_id_confidence": 1.0 if change_id else 0.0,
        "event_time": datetime.now(UTC).isoformat(),
        "evidence": rationale,
        "payload": {
            "target_atom_id": atom_id,
            "actor": actor,
            "surface": surface,
            "verdict": verdict,
            "rationale": rationale,
            **(extra or {}),
        },
    }
    await p.send_and_wait("atoms.feedback", value=payload, key=org_id)
    return fid
