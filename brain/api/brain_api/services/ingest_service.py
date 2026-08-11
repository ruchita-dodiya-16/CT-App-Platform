from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from brain_api.extractor_runtime import resolve_extractor
from brain_api.repositories.raw_events_repository import RawEventsRepository
from brain_api.schemas import BrainIngestAck, BrainIngestEnvelope
from brain_api.security import VerifiedProducer


def ingest_envelope(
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
    return BrainIngestAck(
        status="accepted",
        event_id=row.event_id,
        idempotency_key=row.idempotency_key,
        extractor_key=row.extractor_key,
        artifact_type=row.artifact_type,
        received_at=row.received_at,
    )
