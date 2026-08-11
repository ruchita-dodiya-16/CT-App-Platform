"""Edge type vocabulary. Adding a new type requires PR-template review."""

from __future__ import annotations

from enum import StrEnum


class EdgeType(StrEnum):
    """All edge types in V1. Centralized so the graph remains queryable."""

    # ------------------------------------------------------------------
    # Code structure (real-time, ast_linker)
    # ------------------------------------------------------------------
    CALLS = "CALLS"
    IMPORTS = "IMPORTS"
    DEFINES = "DEFINES"

    # ------------------------------------------------------------------
    # Threat / policy
    # ------------------------------------------------------------------
    DETECTED_IN = "DETECTED_IN"  # Threat -> Code
    MAPS_TO = "MAPS_TO"  # Threat -> CWE / MitreTechnique
    APPLIES_TO = "APPLIES_TO"  # Policy -> Code
    OWNED_BY = "OWNED_BY"  # Code/Service -> Person/Team
    RATES = "RATES"  # Person/Agent -> Atom (back-pointer of FeedbackAtom)

    # ------------------------------------------------------------------
    # Change umbrella (ADR-013)
    # ------------------------------------------------------------------
    HAS_INTENT = "HAS_INTENT"  # Change -> Intent
    HAS_DECISION = "HAS_DECISION"  # Change -> Decision
    HAS_PLAN_CHECK = "HAS_PLAN_CHECK"  # Change -> GovernanceTrace
    HAS_REVIEW = "HAS_REVIEW"  # Change -> Review
    ADDRESSES = "ADDRESSES"  # PR/Decision -> Code (file diff scope)
    INTRODUCES_RISK = "INTRODUCES_RISK"  # Change -> Threat / ExternalIntel
    VERIFIES_AGAINST = "VERIFIES_AGAINST"  # Change -> Policy
    PRODUCED_BY_AGENT = "PRODUCED_BY_AGENT"  # Atom -> Agent
    CAUSED_INCIDENT = "CAUSED_INCIDENT"  # Change -> Incident
    RATED_BY = "RATED_BY"  # Change -> Feedback
    HAS_DISCUSSION = "HAS_DISCUSSION"  # Change -> Discussion (Slack/chat)
    INCLUDES_CODE = "INCLUDES_CODE"  # Change -> Code
    INCLUDES_DEPENDENCY = "INCLUDES_DEPENDENCY"  # Change -> Dependency
    HAS_READINESS = "HAS_READINESS"  # Change -> ReadinessSnapshot
    ROLLBACK_OF = "ROLLBACK_OF"  # Change -> Change
    SIMILAR_CHANGE = "SIMILAR_CHANGE"  # Change -> Change
    BELONGS_TO = "BELONGS_TO"  # Change -> Repo
    CONTAINS_FILE = "CONTAINS_FILE"  # Repo -> Code
    FROM_REPO = "FROM_REPO"  # Atom -> Repo
    REFERENCED_BY = "REFERENCED_BY"  # Atom -> Atom (cross-reference)

    # ------------------------------------------------------------------
    # Verification (addendum §1.3)
    # ------------------------------------------------------------------
    HAS_VERIFICATION = "HAS_VERIFICATION"  # Change -> Verification
    CITES_POLICY = "CITES_POLICY"  # Verification -> Policy
    CITES_RISK = "CITES_RISK"  # Verification -> Threat / ExternalIntel

    # ------------------------------------------------------------------
    # Architecture rules
    # ------------------------------------------------------------------
    CONFORMS_TO = "CONFORMS_TO"  # Code/Service -> ArchitectureRule
    VIOLATES_RULE = "VIOLATES_RULE"  # Code/Change -> ArchitectureRule

    # ------------------------------------------------------------------
    # Provenance lineage
    # ------------------------------------------------------------------
    CONSUMED_CONTEXT = "CONSUMED_CONTEXT"  # ProvenanceAtom -> Atom (context used)
    APPLIED_POLICY = "APPLIED_POLICY"  # ProvenanceAtom -> PolicyAtom
    PRODUCED_OUTPUT = "PRODUCED_OUTPUT"  # ProvenanceAtom -> Atom (output artifact)
    REVIEWED_BY_HUMAN = "REVIEWED_BY_HUMAN"  # ProvenanceAtom -> PersonAtom
    TRIGGERED_BY = "TRIGGERED_BY"  # ProvenanceAtom -> ProvenanceAtom (chaining)
    ATTESTED_BY = "ATTESTED_BY"  # ComplianceEvidenceAtom -> ProvenanceAtom

    # ------------------------------------------------------------------
    # Bi-temporal supersession (ADR-001 / ADR-002)
    # ------------------------------------------------------------------
    REPLACED_BY = "REPLACED_BY"  # Old atom -> new atom
