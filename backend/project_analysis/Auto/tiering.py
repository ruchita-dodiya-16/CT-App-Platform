"""Tier assignment for AutoFix fix candidates.

Public API
----------
assign_tier(pattern, validation, confidence, has_patch, …) -> TierAssignment
    Backward-compatible wrapper.  Returns a TierAssignment(tier, tier_reason).

assign_tier_detailed(pattern, validation, confidence, has_patch, …)
    -> TierDecision
    Returns the full decision with stable reason strings.

Both functions delegate to the policy evaluator (policy/evaluator.py), which
reads thresholds from tiering_policy.yaml.

Tiering rules (policy defaults mirror the original hardcoded logic)
-------------------------------------------------------------------
TIER_1: deterministic + exploit BLOCKED + validation.passed + minimal diff
        + no AI + confidence >= 0.82.  Stricter floors for RCE / critical.
TIER_2: has patch but one or more Tier-1 gates failed.
TIER_3: no patch, unsafe, or hard-invalid validation (syntax/static fail).

Evidence-based gates (AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1, etc.) are
only evaluated when evidence.source != "stub" to preserve backward
compatibility with callers that have no Context Graph.
"""

from __future__ import annotations

from dataclasses import dataclass

from project_analysis.Auto.models import FixPattern, Tier, ValidationResults
from project_analysis.Auto.v2_models import ExploitReplayStatus, ExploitType

# Kept for backward compatibility — policy YAML and policy/defaults.py are
# the authoritative sources.  This constant is only used by is_minimal_diff()
# which is itself a legacy helper.  Engine and evaluator read from policy.
_MAX_TIER1_DIFF_CHANGED_LINES = 100
_TIER1_CONFIDENCE_FLOOR = 0.82


def count_diff_changed_lines(diff: str) -> int:
    """Count changed lines, excluding diff headers (---/+++/@@)."""
    n = 0
    for line in diff.splitlines():
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("+") or line.startswith("-"):
            n += 1
    return n


def is_minimal_diff(diff: str) -> bool:
    return count_diff_changed_lines(diff) <= _MAX_TIER1_DIFF_CHANGED_LINES


@dataclass(frozen=True)
class TierAssignment:
    tier: Tier
    tier_reason: tuple[str, ...]


def assign_tier(
    pattern: FixPattern,
    validation: ValidationResults,
    confidence: float,
    has_patch: bool,
    ai_assisted: bool = False,
    exploit_status: ExploitReplayStatus | None = None,
    exploit_type: ExploitType | None = None,
    severity: str | None = None,
    diff: str = "",
    *,
    evidence: object | None = None,
    candidate_summary: object | None = None,
    validation_summary: object | None = None,
    simulation_passed: bool | None = None,
    simulation_confidence: float | None = None,
    exploit_validation: object | None = None,
) -> TierAssignment:
    """Outcome-driven tiering.  Returns TierAssignment (backward-compatible).

    Confidence only refines (demotes Tier-1 when below floor); it never
    promotes Tier-3 to Tier-1.

    New optional keyword-only arguments
    ------------------------------------
    evidence : EvidenceSummary | None
        Real evidence from a Context Graph.  When None, a stub is used.
    candidate_summary : FixCandidateSummary | None
        Pre-built candidate summary.
    validation_summary : ValidationSummary | None
        Pre-built validation summary.
    simulation_passed : bool | None
        Whether the simulation agent confirmed the patch is safe.
    simulation_confidence : float | None
        Simulation confidence score (0.0–1.0).
    """
    decision = assign_tier_detailed(
        pattern=pattern,
        validation=validation,
        confidence=confidence,
        has_patch=has_patch,
        ai_assisted=ai_assisted,
        exploit_status=exploit_status,
        exploit_type=exploit_type,
        severity=severity,
        diff=diff,
        evidence=evidence,
        candidate_summary=candidate_summary,
        validation_summary=validation_summary,
        simulation_passed=simulation_passed,
        simulation_confidence=simulation_confidence,
        exploit_validation=exploit_validation,
    )
    return TierAssignment(
        tier=Tier(decision.tier),
        tier_reason=decision.reasons,
    )


def assign_tier_detailed(
    pattern: FixPattern,
    validation: ValidationResults,
    confidence: float | object,
    has_patch: bool,
    ai_assisted: bool = False,
    exploit_status: ExploitReplayStatus | None = None,
    exploit_type: ExploitType | None = None,
    severity: str | None = None,
    diff: str = "",
    *,
    evidence: object | None = None,
    candidate_summary: object | None = None,
    validation_summary: object | None = None,
    simulation_passed: bool | None = None,
    simulation_confidence: float | None = None,
    exploit_validation: object | None = None,
) -> object:
    """Return a TierDecision with full stable reason strings.

    This is the v2 entry point.  ``assign_tier`` calls this and converts to
    TierAssignment for backward compatibility.

    ``confidence`` may be either a float or a ConfidenceDecision object;
    both are accepted by the policy evaluator.

    ``simulation_passed`` and ``simulation_confidence`` are forwarded to the
    FixCandidateSummary when no pre-built candidate_summary is provided.
    """
    from project_analysis.Auto.policy.contracts import (
        EvidenceSummary as _ES,
    )
    from project_analysis.Auto.policy.contracts import (
        FixCandidateSummary as _FCS,
    )
    from project_analysis.Auto.policy.contracts import (
        ValidationSummary as _VS,
    )
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    # Build ValidationSummary (if not provided).
    vs = validation_summary
    if vs is None:
        vs = _VS.from_validation_results(validation, exploit_validation=exploit_validation)

    # Build EvidenceSummary — default is stub (no KG data).
    ev: _ES = evidence if isinstance(evidence, _ES) else _ES()

    # Build FixCandidateSummary (if not provided).
    cs = candidate_summary
    if cs is None:
        # Build metadata with simulation data when provided.
        extra_meta: dict = {}
        if simulation_passed is not None:
            extra_meta["simulation_passed"] = simulation_passed
        if simulation_confidence is not None:
            extra_meta["simulation_confidence"] = simulation_confidence
        cs = _FCS.from_existing_inputs(
            pattern=pattern,
            diff=diff,
            ai_assisted=ai_assisted,
            exploit_type=exploit_type,
            exploit_status=exploit_status,
            severity=severity,
            has_patch=has_patch,
        )
        # Inject simulation data into the candidate summary metadata.
        # simulation_passed is a computed property on FixCandidateSummary — inject
        # it through metadata (which is what the property reads from).
        if extra_meta:
            import dataclasses
            cs = dataclasses.replace(cs, metadata={**cs.metadata, **extra_meta})

    return assign_tier_v2(candidate=cs, validation=vs, evidence=ev, confidence=confidence)
