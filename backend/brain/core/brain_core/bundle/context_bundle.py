"""BrainContextBundle — the single typed envelope every Brain-fed surface returns.

Why this exists (plan §2.1):

Every Brain-fed feature today (IDE guidance, PR comment, Slack ask,
Compliance dashboard, Release Readiness, Ask the Brain) used to invent
its own ``extras`` shape. That made wiring brittle:

* adding a new feature required reading 7 different strategy contracts;
* adding a new plugin required editing every feature that touched its
  atom types — even though the plugin itself only produced atoms.

The bundle fixes both problems by being **the** assembler output shape.
Each strategy fills one or more typed blocks; each consumer subscribes to
the blocks it actually needs via :class:`BundleSlice`. New atom types
that fit an existing block (e.g. a new ticket source under ``work``) are
automatically picked up by every feature that subscribes to that block.

Backwards compatibility:
~~~~~~~~~~~~~~~~~~~~~~~

The bundle is **opt-in**. Existing strategies that return ``dict``
``extras`` continue to work — callers wrap their result with
:meth:`BrainContextBundle.empty` (or omit the wrap entirely) and add
typed blocks incrementally. The Pydantic models accept all fields
optional / default-empty so partial bundles are valid.

Slot ordering:
~~~~~~~~~~~~~~

When a caller requests ``slices=[WORK, SECURITY]``, the assembler
populates only those blocks; the rest stay at their defaults (empty
lists). Token budgets are enforced *per block* by the strategy, not
inside this model.

See `plan §2.1 <../../../../.cursor/plans/brain-context-contract_bb13c453.plan.md>`__
for the full block-to-feature map.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BundleSlice(StrEnum):
    """The seven typed blocks of a :class:`BrainContextBundle`.

    Callers pass an iterable of these (e.g.
    ``slices=[BundleSlice.WORK, BundleSlice.SECURITY]``) so the
    assembler can skip populating the blocks they don't need. The
    enum values are the matching attribute names on the bundle.
    """

    WORK = "work"
    SECURITY = "security"
    HISTORY = "history"
    OWNERSHIP = "ownership"
    OPERATING = "operating"
    BUSINESS = "business"
    COMPLIANCE = "compliance"

    @classmethod
    def all(cls) -> tuple[BundleSlice, ...]:
        """Return every slice in display order."""
        return (
            cls.WORK,
            cls.SECURITY,
            cls.HISTORY,
            cls.OWNERSHIP,
            cls.OPERATING,
            cls.BUSINESS,
            cls.COMPLIANCE,
        )


# ---------------------------------------------------------------------------
# Block models.
#
# Each block is a thin Pydantic v2 ``BaseModel`` whose fields are lists of
# dicts ("atom envelopes"). We intentionally keep the field type as
# ``list[dict[str, Any]]`` rather than a discriminated union of the typed
# atom classes for three reasons:
#
#   1. Strategies often pass *partial* atom views (id + payload subset)
#      that fail strict atom validation; we don't want to force every
#      strategy to materialise a full atom round-trip.
#   2. Forward compat: a new atom type that fits an existing block does
#      not require a model change here.
#   3. Serialisation across the wire (Brain → Platform → IDE / Slack /
#      PR comment) is plain JSON; opaque dicts round-trip without any
#      schema-version handshake.
#
# Where helpful we add semantic field names that match the strategy doc
# (e.g. ``adrs`` vs ``rfcs``) so consumers can pick the right list
# without sniffing ``atom.type`` strings.
# ---------------------------------------------------------------------------


class _BlockBase(BaseModel):
    """Common config for all bundle blocks."""

    model_config = ConfigDict(extra="forbid")

    def is_empty(self) -> bool:
        """True when no field on the block carries content."""
        for value in self.model_dump(exclude_none=True).values():
            if isinstance(value, list) and value:
                return False
            if isinstance(value, dict) and value:
                return False
        return True


class WorkBlock(_BlockBase):
    """The change-tracker view: what is the team working on, planned, committed."""

    changes: list[dict[str, Any]] = Field(default_factory=list)
    tickets: list[dict[str, Any]] = Field(default_factory=list)
    epics: list[dict[str, Any]] = Field(default_factory=list)
    sprints: list[dict[str, Any]] = Field(default_factory=list)
    okrs: list[dict[str, Any]] = Field(default_factory=list)
    roadmap_items: list[dict[str, Any]] = Field(default_factory=list)


class SecurityBlock(_BlockBase):
    """The threat-universe view: vulns, external intel, secrets, licenses, arch."""

    threats: list[dict[str, Any]] = Field(default_factory=list)
    external_intel: list[dict[str, Any]] = Field(default_factory=list)
    known_exploited: list[dict[str, Any]] = Field(default_factory=list)
    exploitability: list[dict[str, Any]] = Field(default_factory=list)
    cwes: list[dict[str, Any]] = Field(default_factory=list)
    mitre_techniques: list[dict[str, Any]] = Field(default_factory=list)
    secret_leaks: list[dict[str, Any]] = Field(default_factory=list)
    licenses: list[dict[str, Any]] = Field(default_factory=list)
    sboms: list[dict[str, Any]] = Field(default_factory=list)
    architecture_rules: list[dict[str, Any]] = Field(default_factory=list)


class HistoryBlock(_BlockBase):
    """The institutional-memory view: decisions, ADRs, docs, patterns."""

    decisions: list[dict[str, Any]] = Field(default_factory=list)
    meeting_decisions: list[dict[str, Any]] = Field(default_factory=list)
    rfcs: list[dict[str, Any]] = Field(default_factory=list)
    adrs: list[dict[str, Any]] = Field(default_factory=list)
    documents: list[dict[str, Any]] = Field(default_factory=list)
    postmortems: list[dict[str, Any]] = Field(default_factory=list)
    runbooks: list[dict[str, Any]] = Field(default_factory=list)
    patterns: list[dict[str, Any]] = Field(default_factory=list)
    antipatterns: list[dict[str, Any]] = Field(default_factory=list)
    library_recommendations: list[dict[str, Any]] = Field(default_factory=list)
    governance_trace_recurrence: list[dict[str, Any]] = Field(default_factory=list)


class OwnershipBlock(_BlockBase):
    """The people view: owners, teams, expertise, oncall, presence, ACL state."""

    people: list[dict[str, Any]] = Field(default_factory=list)
    teams: list[dict[str, Any]] = Field(default_factory=list)
    expertise: list[dict[str, Any]] = Field(default_factory=list)
    on_call: list[dict[str, Any]] = Field(default_factory=list)
    presence: list[dict[str, Any]] = Field(default_factory=list)
    live_activity: list[dict[str, Any]] = Field(default_factory=list)
    access_grants: list[dict[str, Any]] = Field(default_factory=list)
    jit_access: list[dict[str, Any]] = Field(default_factory=list)
    permission_requests: list[dict[str, Any]] = Field(default_factory=list)


class OperatingBlock(_BlockBase):
    """The runtime view: deploys, releases, CI, SLOs, incidents, flags, cost."""

    time_windows: list[dict[str, Any]] = Field(default_factory=list)
    capacity: list[dict[str, Any]] = Field(default_factory=list)
    slo_budgets: list[dict[str, Any]] = Field(default_factory=list)
    incidents: list[dict[str, Any]] = Field(default_factory=list)
    runtime_errors: list[dict[str, Any]] = Field(default_factory=list)
    alerts: list[dict[str, Any]] = Field(default_factory=list)
    performance: list[dict[str, Any]] = Field(default_factory=list)
    feature_flags: list[dict[str, Any]] = Field(default_factory=list)
    deploys: list[dict[str, Any]] = Field(default_factory=list)
    releases: list[dict[str, Any]] = Field(default_factory=list)
    rollbacks: list[dict[str, Any]] = Field(default_factory=list)
    canaries: list[dict[str, Any]] = Field(default_factory=list)
    build_artifacts: list[dict[str, Any]] = Field(default_factory=list)
    ci_runs: list[dict[str, Any]] = Field(default_factory=list)
    cost: list[dict[str, Any]] = Field(default_factory=list)


class BusinessBlock(_BlockBase):
    """The customer view: who is impacted, what we promised, key metrics."""

    customers: list[dict[str, Any]] = Field(default_factory=list)
    customer_impacts: list[dict[str, Any]] = Field(default_factory=list)
    commitments: list[dict[str, Any]] = Field(default_factory=list)
    business_metrics: list[dict[str, Any]] = Field(default_factory=list)


class ComplianceBlock(_BlockBase):
    """The audit view: evidence, provenance, frameworks, classifications."""

    evidence: list[dict[str, Any]] = Field(default_factory=list)
    provenance: list[dict[str, Any]] = Field(default_factory=list)
    policy_exceptions: list[dict[str, Any]] = Field(default_factory=list)
    data_classifications: list[dict[str, Any]] = Field(default_factory=list)
    reviews: list[dict[str, Any]] = Field(default_factory=list)
    agents: list[dict[str, Any]] = Field(default_factory=list)
    verifications: list[dict[str, Any]] = Field(default_factory=list)
    compliance_frameworks: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# The bundle envelope.
# ---------------------------------------------------------------------------


class BrainContextBundle(BaseModel):
    """A typed, slice-addressable Brain context envelope.

    Every Brain-fed surface (IDE, PR comment, Slack, Compliance
    dashboard, Release Readiness, Ask the Brain) consumes a bundle of
    this shape. Strategies populate the blocks they own; callers ignore
    blocks they don't subscribe to.

    The envelope also carries:

    * ``strategy`` — which assembler strategy produced this bundle.
    * ``slices`` — which blocks were requested (so consumers know
      whether an empty block means "no data" or "not requested").
    * ``chain_hash`` — the Brain audit-chain hash at generation time,
      stamped onto every answer (plan §4.7 / §8 acceptance criterion).
    * ``extras`` — soft escape hatch for strategy-specific extras that
      have not been promoted to a typed block yet. Existing callers
      that still pass ``dict`` extras can keep using this field while
      the typed blocks grow.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "bundle.v1"
    strategy: str = "unknown"
    org_id: int | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    chain_hash: str | None = None

    slices: list[BundleSlice] = Field(default_factory=list)

    work: WorkBlock = Field(default_factory=WorkBlock)
    security: SecurityBlock = Field(default_factory=SecurityBlock)
    history: HistoryBlock = Field(default_factory=HistoryBlock)
    ownership: OwnershipBlock = Field(default_factory=OwnershipBlock)
    operating: OperatingBlock = Field(default_factory=OperatingBlock)
    business: BusinessBlock = Field(default_factory=BusinessBlock)
    compliance: ComplianceBlock = Field(default_factory=ComplianceBlock)

    extras: dict[str, Any] = Field(default_factory=dict)

    # ------------------------------------------------------------------
    # Constructors / helpers
    # ------------------------------------------------------------------

    @classmethod
    def empty(
        cls,
        *,
        strategy: str = "unknown",
        org_id: int | None = None,
        slices: Iterable[BundleSlice] | None = None,
    ) -> BrainContextBundle:
        """Build an empty bundle. Useful for fallback when Brain is offline.

        ``slices`` defaults to ``[]`` — consumers interpret an empty
        ``slices`` list as "the producer didn't declare which slices
        are populated" and treat every block opportunistically.
        """
        return cls(
            strategy=strategy,
            org_id=org_id,
            slices=list(slices or []),
        )

    def block(self, slice_: BundleSlice) -> _BlockBase:
        """Return the typed block for ``slice_``.

        Useful for generic consumers that want to iterate over the
        requested slices without enumerating attributes.
        """
        mapping: dict[BundleSlice, _BlockBase] = {
            BundleSlice.WORK: self.work,
            BundleSlice.SECURITY: self.security,
            BundleSlice.HISTORY: self.history,
            BundleSlice.OWNERSHIP: self.ownership,
            BundleSlice.OPERATING: self.operating,
            BundleSlice.BUSINESS: self.business,
            BundleSlice.COMPLIANCE: self.compliance,
        }
        return mapping[slice_]

    def to_envelope(self) -> dict[str, Any]:
        """Serialise to the wire envelope.

        We use ``model_dump(mode='json')`` so datetime / enum values are
        primitive-encoded, matching the existing strategy bundle shape.
        """
        return self.model_dump(mode="json", exclude_none=False)

    @classmethod
    def from_envelope(cls, envelope: dict[str, Any] | None) -> BrainContextBundle:
        """Parse a wire envelope. Accepts None / partial dicts for back-compat."""
        if not envelope:
            return cls.empty()
        return cls.model_validate(envelope)

    def is_empty(self) -> bool:
        """True when every block is empty and no extras were set."""
        return (
            self.work.is_empty()
            and self.security.is_empty()
            and self.history.is_empty()
            and self.ownership.is_empty()
            and self.operating.is_empty()
            and self.business.is_empty()
            and self.compliance.is_empty()
            and not self.extras
        )
