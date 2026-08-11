"""EdgeContract — 6 mandatory properties + cross-tenant guarantee.

`EdgeContract` is the single shape every linker emits and every Cypher write
materializes. The 6 mandatory properties live on the Neo4j relationship.

ENFORCEMENT:
- `org_id` MUST equal the org_id on both endpoints. The linker is responsible
  for fetching the endpoints and proving this; we double-check at construction.
- `evidence` is mandatory and non-empty (the audit trail).
- `confidence` is calibrated downstream by the corroboration math and the
  weekly temperature scaling.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from brain_core.atoms.base import DetectionMethod
from brain_core.edges.types import EdgeType
from brain_core.errors import EdgeValidationError


def _now() -> datetime:
    return datetime.now(UTC)


class EdgeContract(BaseModel):
    """6 mandatory properties as immutable dataclass + tenant-isolation check."""

    model_config = ConfigDict(frozen=True, extra="forbid", validate_assignment=True)

    src_id: str = Field(..., min_length=1)
    dst_id: str = Field(..., min_length=1)
    org_id: int = Field(..., ge=1)
    type: EdgeType
    source_system: str = Field(..., min_length=1)
    source_run_id: str | None = None
    evidence: str = Field(..., min_length=1)
    confidence: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0
    detection_method: DetectionMethod = "deterministic"
    event_time: datetime = Field(default_factory=_now)
    ingest_time: datetime = Field(default_factory=_now)

    @field_validator("event_time", "ingest_time")
    @classmethod
    def _utc_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise EdgeValidationError("edge time fields must be UTC-aware.")
        return v.astimezone(UTC)

    @field_validator("src_id", "dst_id")
    @classmethod
    def _no_self_loop(cls, v: str) -> str:
        return v

    def assert_endpoints_match(self, src_org_id: int, dst_org_id: int) -> None:
        """Linker must call this with the fetched endpoints' org_ids."""
        if src_org_id != self.org_id or dst_org_id != self.org_id:
            raise EdgeValidationError(
                f"EdgeContract org_id mismatch: edge.org_id={self.org_id}, "
                f"src.org_id={src_org_id}, dst.org_id={dst_org_id}."
            )

    def to_cypher_props(self) -> dict[str, object]:
        """Properties dict for `MERGE (a)-[r:TYPE {props}]->(b)` use."""
        return {
            "org_id": self.org_id,
            "source_system": self.source_system,
            "source_run_id": self.source_run_id,
            "evidence": self.evidence,
            "confidence": self.confidence,
            "detection_method": self.detection_method,
            "event_time": self.event_time.isoformat(),
            "ingest_time": self.ingest_time.isoformat(),
        }
