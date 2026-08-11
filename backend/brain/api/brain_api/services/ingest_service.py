from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from brain_api.config import get_settings
from brain_api.extractor_runtime import resolve_extractor
from brain_api.repositories.raw_events_repository import RawEventsRepository
from brain_api.repositories.redpanda_repository import redpanda_producer
from brain_api.schemas import BrainIngestAck, BrainIngestEnvelope
from brain_api.security import VerifiedProducer


def _relay_topic_for(envelope: BrainIngestEnvelope) -> str | None:
    source = envelope.event.source
    if source == "github":
        return "raw.git"
    if source == "azure_devops":
        return "raw.ado"
    if source == "slack":
        return "raw.chat"
    if source in {"cursor", "claude"}:
        return "raw.ide"
    return None


def _relay_kind_for(envelope: BrainIngestEnvelope) -> str | None:
    if envelope.event.source == "github" and envelope.event.category == "commit":
        return "push"
    if envelope.event.source == "azure_devops" and envelope.event.category == "commit":
        return "push"
    return envelope.event.event_type or envelope.event.category or None


def _relay_payload_for(envelope: BrainIngestEnvelope) -> dict[str, Any]:
    metadata = dict(envelope.event.metadata or {})
    raw_payload = envelope.event.raw_payload
    payload = dict(raw_payload) if isinstance(raw_payload, Mapping) else {}
    kind = _relay_kind_for(envelope)
    repo = metadata.get("repo_full_name") or metadata.get("repository") or metadata.get("repo")

    payload.setdefault("org_id", envelope.org_id)
    payload.setdefault("source", envelope.event.source)
    payload.setdefault("provider", envelope.event.source)
    payload.setdefault("event_type", envelope.event.event_type)
    payload.setdefault("event_kind", envelope.event.event_type)
    payload.setdefault("event_time", envelope.event.occurred_at.isoformat())
    if kind:
        payload.setdefault("kind", kind)
    if repo:
        payload.setdefault("repo_full_name", repo)
        payload.setdefault("repo", repo)
    for key in ("project_id", "pr_number", "branch", "head_sha", "change_status", "change_id", "traceparent"):
        value = metadata.get(key)
        if value is not None and value != "":
            payload.setdefault(key, value)
    if envelope.traceparent:
        payload.setdefault("traceparent", envelope.traceparent)
    return payload


async def ingest_envelope(
    session: Session,
    *,
    envelope: BrainIngestEnvelope,
    verified_producer: VerifiedProducer,
) -> BrainIngestAck:
    """Accept a backend ingest envelope, route to an extractor, persist staging row."""
    extractor = resolve_extractor(envelope)
    repo = RawEventsRepository(session)
    existing = repo.find_by_idempotency(envelope.org_id, envelope.idempotency_key)
    if existing:
        return BrainIngestAck(
            status="duplicate",
            event_id=existing.event_id,
            idempotency_key=existing.idempotency_key,
            extractor_key=existing.extractor_key,
            artifact_type=existing.artifact_type,
            received_at=existing.received_at,
        )

    artifact = extractor.extract(envelope)
    row = repo.create_from_envelope(
        envelope=envelope,
        auth_subject=verified_producer.producer,
        extractor_key=artifact.extractor_key,
        artifact_type=artifact.artifact_type,
        normalized_artifact=artifact.to_dict(envelope),
    )
    if row.received_at is None:
        row.received_at = datetime.now(timezone.utc)
    settings = get_settings()
    relay_topic = _relay_topic_for(envelope)
    if settings.BRAIN_INGEST_TOPIC_RELAY_ENABLED and relay_topic:
        producer = await redpanda_producer()
        await producer.emit(
            topic=relay_topic,
            key=envelope.org_id,
            payload=_relay_payload_for(envelope),
        )
    return BrainIngestAck(
        status="accepted",
        event_id=row.event_id,
        idempotency_key=row.idempotency_key,
        extractor_key=row.extractor_key,
        artifact_type=row.artifact_type,
        received_at=row.received_at,
    )
