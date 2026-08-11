"""Postgres access for ``brain_raw_events`` (ingest staging)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from brain_api.models import BrainRawEvent
from brain_api.schemas import BrainIngestEnvelope


class RawEventsRepository:
    def __init__(self, session: Session):
        self._session = session

    def find_by_idempotency(self, org_id: int, idempotency_key: str) -> BrainRawEvent | None:
        return (
            self._session.query(BrainRawEvent)
            .filter(
                BrainRawEvent.org_id == org_id,
                BrainRawEvent.idempotency_key == idempotency_key,
            )
            .first()
        )

    def create_from_envelope(
        self,
        *,
        envelope: BrainIngestEnvelope,
        auth_subject: str,
        extractor_key: str,
        artifact_type: str,
        normalized_artifact: dict,
    ) -> BrainRawEvent:
        row = BrainRawEvent(
            schema_version=envelope.schema_version,
            producer=envelope.producer,
            auth_subject=auth_subject,
            org_id=envelope.org_id,
            event_id=envelope.event_id,
            idempotency_key=envelope.idempotency_key,
            source=envelope.event.source,
            category=envelope.event.category,
            event_type=envelope.event.event_type,
            external_id=envelope.event.external_id,
            payload_hash=envelope.event.payload_hash,
            extractor_key=extractor_key,
            artifact_type=artifact_type,
            occurred_at=envelope.event.occurred_at,
            traceparent=envelope.traceparent,
            envelope=envelope.model_dump(mode="json"),
            normalized_artifact=normalized_artifact,
        )
        self._session.add(row)
        self._session.flush()
        return row
