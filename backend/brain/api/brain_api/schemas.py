from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class BrainIngestEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    webhook_event_id: int | None = None
    source: str
    category: str
    event_type: str
    external_id: str
    occurred_at: datetime
    payload_hash: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] | None = None


class BrainIngestEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["ingest.v1"]
    producer: str
    event_id: str
    org_id: int
    emitted_at: datetime
    idempotency_key: str
    traceparent: str | None = None
    event: BrainIngestEvent


class BrainIngestAck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["accepted", "duplicate"]
    event_id: str
    idempotency_key: str
    extractor_key: str
    artifact_type: str
    received_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
