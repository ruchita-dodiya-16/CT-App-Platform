"""Confidence scoring for AutoFix fix candidates.

Public API
----------
score_confidence(pattern, validation, diff, ai_assisted, …) -> float
    Backward-compatible wrapper.  Returns a float score in [0.0, 1.0].

score_confidence_detailed(pattern, validation, diff, ai_assisted, …)
    -> ConfidenceDecision
    Returns the full decision with adjustment audit trail.

Both functions delegate to the policy evaluator (policy/evaluator.py), which
reads thresholds from confidence_policy.yaml.  Passing the optional
``evidence``, ``candidate_summary``, or ``validation_summary`` arguments
activates evidence-based adjustments (only when evidence.source != "stub").

Existing callers that omit these arguments observe identical behavior to the
pre-v2 code because:
  * stub EvidenceSummary (source="stub") is used by default.
  * Adjustments for stub evidence are skipped in the evaluator.
  * The YAML policy defaults mirror the original hardcoded numbers.
"""

from __future__ import annotations

from .models import FixPattern, ValidationResults
from .v2_models import ExploitType, ExploitValidation


def score_confidence(
    pattern: FixPattern,
    validation: ValidationResults,
    diff: str,
    ai_assisted: bool,
    exploit_validation: ExploitValidation | None = None,
    exploit_type: ExploitType | None = None,
    *,
    evidence: object | None = None,
    candidate_summary: object | None = None,
    validation_summary: object | None = None,
) -> float:
    """Return a confidence float in [0.0, 1.0].

    Numeric confidence for ranking and refinement only.
    Tier assignment is outcome-driven (see tiering.assign_tier); confidence
    may demote Tier-1 when below the configured floor.

    New optional keyword-only arguments
    ------------------------------------
    evidence : EvidenceSummary | None
        Real evidence from a Context Graph.  When None, a stub is used.
    candidate_summary : FixCandidateSummary | None
        Pre-built candidate summary.  When None, it is derived from the
        other arguments.
    validation_summary : ValidationSummary | None
        Pre-built validation summary.  When None, it is derived from
        ``validation`` and ``exploit_validation``.
    """
    return score_confidence_detailed(
        pattern=pattern,
        validation=validation,
        diff=diff,
        ai_assisted=ai_assisted,
        exploit_validation=exploit_validation,
        exploit_type=exploit_type,
        evidence=evidence,
        candidate_summary=candidate_summary,
        validation_summary=validation_summary,
    ).score


def score_confidence_detailed(
    pattern: FixPattern,
    validation: ValidationResults,
    diff: str,
    ai_assisted: bool,
    exploit_validation: ExploitValidation | None = None,
    exploit_type: ExploitType | None = None,
    *,
    evidence: object | None = None,
    candidate_summary: object | None = None,
    validation_summary: object | None = None,
) -> object:
    """Return a ConfidenceDecision with a full adjustment audit trail.

    This is the v2 entry point.  ``score_confidence`` calls this and
    extracts ``.score`` for backward compatibility.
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
    from project_analysis.Auto.policy.evaluator import score_confidence_v2

    # Build ValidationSummary (if not provided).
    vs = validation_summary
    if vs is None:
        vs = _VS.from_validation_results(validation, exploit_validation=exploit_validation)

    # Build EvidenceSummary — default is stub (no KG data).
    ev: _ES = evidence if isinstance(evidence, _ES) else _ES()

    # Build FixCandidateSummary (if not provided).
    cs = candidate_summary
    if cs is None:
        exploit_status = getattr(exploit_validation, "status", None)
        cs = _FCS.from_existing_inputs(
            pattern=pattern,
            diff=diff,
            ai_assisted=ai_assisted,
            exploit_type=exploit_type,
            exploit_status=exploit_status,
            severity=None,
            has_patch=True,
        )

    return score_confidence_v2(candidate=cs, validation=vs, evidence=ev)
