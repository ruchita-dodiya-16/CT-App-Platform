"""`BaseAtom` — the single most important class in the Brain.

Every atom is immutable; updates create a *new* atom that points back via
`superseded_by`. RBAC is enforced by `org_id`. Bi-temporal time semantics:
- `event_time`  = when the world event actually happened
- `ingest_time` = when the bus received the event
- `valid_from`  = start of validity window for this version
- `valid_to`    = None for current version; set when superseded
- `superseded_by` = id of the new atom that replaces this one

`change_id` is V1's umbrella primitive (ADR-013). Set by `change_correlator`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from ulid import ULID

from brain_core.atoms.types import AtomType
from brain_core.errors import AtomValidationError

DetectionMethod = Literal[
    "ast",
    "regex",
    "embedding",
    "llm",
    "human",
    "external_feed",
    "rule",
    "deterministic",
]


def _now() -> datetime:
    """UTC now to second-precision; keeps event_time / ingest_time comparable."""
    return datetime.now(UTC)


def _new_ulid() -> str:
    """ULID — sortable by time, globally unique. ADR-006."""
    return str(ULID())


class BaseAtom(BaseModel):
    """The contract enforced everywhere — extractor → bus → graph → API."""

    model_config = ConfigDict(
        # Atoms are immutable. Validation runs on construction; callers must
        # not mutate fields after the fact (use supersession instead).
        frozen=True,
        # We persist UTC-aware datetimes only.
        ser_json_timedelta="iso8601",
        # Strict enums avoid silent acceptance of unknown atom types.
        use_enum_values=False,
        validate_assignment=True,
    )

    id: str = Field(default_factory=_new_ulid, description="ULID; globally unique.")
    org_id: int = Field(..., ge=1, description="Multi-tenant scope. ENFORCED on every read.")

    # Change umbrella — addendum + ADR-013.
    change_id: str | None = Field(
        default=None,
        description=(
            "ULID of the parent ChangeAtom. NULL is allowed for atoms that "
            "have no Change yet (external feeds, runtime atoms before back-link). "
            "Stamped by change_correlator."
        ),
    )
    change_id_confidence: Annotated[float, Field(ge=0.0, le=1.0)] = Field(
        default=0.0,
        description=(
            "1.0 = exact match (trailer / branch / PR marker / secure_intent); "
            "<0.8 = soft match (path+author+time fallback); 0.0 = no Change yet."
        ),
    )

    type: AtomType
    schema_version: str = "atom.v1"

    event_time: datetime = Field(default_factory=_now)
    ingest_time: datetime = Field(default_factory=_now)
    valid_from: datetime = Field(default_factory=_now)
    valid_to: datetime | None = None
    superseded_by: str | None = None

    source_system: str = Field(..., min_length=1, description="Producer identity.")
    source_run_id: str | None = None
    detection_method: DetectionMethod
    confidence: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0
    evidence: str | None = None

    payload: dict[str, Any] = Field(default_factory=dict)

    # ------------------------------------------------------------------
    # Invariants
    # ------------------------------------------------------------------
    @field_validator("event_time", "ingest_time", "valid_from", "valid_to")
    @classmethod
    def _utc_aware(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return v
        if v.tzinfo is None:
            raise AtomValidationError("datetime fields must be timezone-aware (UTC).")
        return v.astimezone(UTC)

    @model_validator(mode="after")
    def _temporal_consistency(self) -> BaseAtom:
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise AtomValidationError("valid_to cannot precede valid_from.")
        if self.change_id is None and self.change_id_confidence > 0:
            raise AtomValidationError("change_id_confidence > 0 requires a change_id.")
        # change_id_confidence must be 1.0 only for exact propagation;
        # the correlator is responsible for setting that. We don't gate it here.
        return self

    @model_validator(mode="after")
    def _payload_typed(self) -> BaseAtom:
        # Subclasses that override `payload` to a Pydantic model are responsible
        # for their own validation. We just ensure `payload` is a mapping.
        if isinstance(self.payload, BaseModel):
            return self
        if not isinstance(self.payload, dict):
            raise AtomValidationError("payload must be a dict at the BaseAtom layer.")
        return self
