from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "ingest.v1"


class BrainIngestEvent(BaseModel):
    """Provider-normalized event body sent to Brain."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    webhook_event_id: Optional[int] = None
    source: str
    category: str
    event_type: str
    external_id: str
    occurred_at: datetime
    payload_hash: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    raw_payload: Optional[dict[str, Any]] = None


class BrainIngestEnvelope(BaseModel):
    """Versioned backend-to-brain transport envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = Field(default=SCHEMA_VERSION)
    producer: str
    event_id: str
    org_id: int
    emitted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    idempotency_key: str
    traceparent: Optional[str] = None
    event: BrainIngestEvent
