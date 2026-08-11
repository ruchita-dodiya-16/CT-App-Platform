"""
Review recommendation engine — decides whether a PR needs human review.

Decision logic is deterministic, explainable, and tunable:
- ESCALATE: new critical/high findings or large risk increase
- REVIEW: new medium findings or moderate risk increase
- APPROVE: only mitigated findings or negligible risk change
"""

from __future__ import annotations

import logging

from phase3.schemas.alerts import (
    ACTION_APPROVE,
    ACTION_ESCALATE,
    ACTION_REVIEW,
    ReviewRecommendation,
)
from phase3.schemas.drift import DriftResult

logger = logging.getLogger(__name__)

ESCALATE_RISK_THRESHOLD = 8
REVIEW_RISK_THRESHOLD = 3


def _severity_counts(findings) -> dict[str, int]:
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for f in findings or []:
        sev = str(getattr(f, "severity", "")).lower()
        if sev in counts:
            counts[sev] += 1
    return counts


def _fmt_counts(counts: dict[str, int], *, include_zero: bool = False, signed: bool = False) -> str:
    parts: list[str] = []
    for sev in ("critical", "high", "medium", "low"):
        v = int(counts.get(sev, 0))
        if not include_zero and v == 0:
            continue
        if signed:
            rendered = f"{v:+d}"
        else:
            rendered = str(v)
        parts.append(f"{sev} {rendered}")
    return ", ".join(parts) if parts else "none"


def generate_recommendation(drift: DriftResult) -> ReviewRecommendation:
    """Produce a review recommendation from drift analysis.

    The decision is based on:
    1. Presence of critical/high severity new findings
    2. Net risk delta magnitude
    3. Whether any risk-increasing findings exist at all
    """
    reasons: list[str] = []

    if not drift.has_drift:
        return ReviewRecommendation(
            action=ACTION_APPROVE,
            reasons=["No security-relevant changes detected"],
            summary="No drift detected. PR can proceed.",
            confidence=1.0,
        )

    has_critical_added = any(f.severity == "critical" for f in drift.added_findings)
    has_high_added = any(f.severity == "high" for f in drift.added_findings)

    sev_delta = {
        "critical": int(drift.severity_delta.critical),
        "high": int(drift.severity_delta.high),
        "medium": int(drift.severity_delta.medium),
        "low": int(drift.severity_delta.low),
    }
    added_counts = _severity_counts(drift.added_findings)
    mitigated_counts = _severity_counts(drift.mitigated_findings)

    reasons.append("Introduced by severity: " + _fmt_counts(added_counts, include_zero=True))
    if drift.mitigated_count > 0:
        reasons.append("Mitigated by severity: " + _fmt_counts(mitigated_counts, include_zero=True))
    else:
        reasons.append("Mitigated by severity: none")

    reasons.append("Net change by severity: " + _fmt_counts(sev_delta, include_zero=True, signed=True))
    reasons.append(
        f"Net finding count: {drift.added_count - drift.mitigated_count:+d} "
        f"({drift.added_count} introduced, {drift.mitigated_count} mitigated)"
    )

    if drift.net_risk_delta > 0:
        reasons.append(f"Risk score increased by {drift.net_risk_delta:+d} (threshold: {ESCALATE_RISK_THRESHOLD})")
    elif drift.net_risk_delta < 0:
        reasons.append(f"Risk score decreased by {drift.net_risk_delta:+d} (threshold: {ESCALATE_RISK_THRESHOLD})")
    else:
        reasons.append(f"Risk score unchanged (threshold: {ESCALATE_RISK_THRESHOLD})")

    action = _decide_action(drift, has_critical_added, has_high_added)
    summary = _build_summary(action, drift, reasons)
    confidence = _compute_confidence(drift)

    return ReviewRecommendation(
        action=action,
        reasons=reasons,
        summary=summary,
        confidence=confidence,
    )


def _decide_action(
    drift: DriftResult,
    has_critical: bool,
    has_high: bool,
) -> str:
    if has_critical:
        return ACTION_ESCALATE

    if drift.net_risk_delta >= ESCALATE_RISK_THRESHOLD:
        return ACTION_ESCALATE

    if has_high:
        return ACTION_REVIEW

    if drift.net_risk_delta >= REVIEW_RISK_THRESHOLD:
        return ACTION_REVIEW

    if drift.added_count > 0:
        return ACTION_REVIEW

    if drift.mitigated_count > 0 and drift.added_count == 0:
        return ACTION_APPROVE

    if drift.net_risk_delta <= 0:
        return ACTION_APPROVE

    return ACTION_REVIEW


def _build_summary(action: str, drift: DriftResult, reasons: list[str]) -> str:
    if action == ACTION_ESCALATE:
        return f"Escalation required: {drift.added_count} new threat(s), risk delta {drift.net_risk_delta:+d}. " + (
            reasons[0] if reasons else ""
        )
    if action == ACTION_REVIEW:
        return f"Human review recommended: {drift.added_count} new threat(s), risk delta {drift.net_risk_delta:+d}."
    return f"PR can proceed: risk delta {drift.net_risk_delta:+d}, {drift.mitigated_count} threat(s) mitigated."


def _compute_confidence(drift: DriftResult) -> float:
    """Higher confidence when findings have high confidence scores themselves."""
    all_findings = drift.added_findings + drift.modified_findings + drift.mitigated_findings
    if not all_findings:
        return 1.0
    avg = sum(f.confidence for f in all_findings) / len(all_findings)
    return round(min(max(avg, 0.0), 1.0), 2)
