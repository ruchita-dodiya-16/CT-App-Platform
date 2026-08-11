"""
Drift computation engine — compares baseline context against PR deltas.

Deterministic: every output field is derived from straightforward comparison
of baseline findings and PR-level threat changes. No ML or statistical layers.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from phase3.schemas.baseline import NormalizedBaseline
from phase3.schemas.drift import DriftFinding, DriftResult, SeverityDelta
from phase3.schemas.pr_analysis import NormalizedPRAnalysis, PRFinding
from phase3.utils.severity_utils import (
    SEVERITY_ORDER,
    compute_risk_score,
    severity_score,
)

logger = logging.getLogger(__name__)


def compute_drift(
    baseline: NormalizedBaseline,
    pr_analysis: NormalizedPRAnalysis,
) -> DriftResult:
    """Compute security drift between a project baseline and a PR's threat deltas.

    The drift measures how the security posture changed:
    - Added findings (new + introduced) increase risk
    - Mitigated findings decrease risk
    - Modified findings may shift severity
    """
    errors: list[str] = []
    errors.extend(baseline.errors)
    errors.extend(pr_analysis.errors)

    added = _to_drift_findings(pr_analysis.introduced + pr_analysis.new_findings)
    modified = _to_drift_findings(pr_analysis.modified)
    mitigated = _to_drift_findings(pr_analysis.mitigated)

    severity_delta = _compute_severity_delta(pr_analysis)
    risk_before = compute_risk_score(baseline.findings)
    added_risk = _sum_risk(pr_analysis.introduced + pr_analysis.new_findings)
    modified_risk = _sum_risk(pr_analysis.modified)
    mitigated_risk = _sum_risk(pr_analysis.mitigated)
    net_delta = added_risk + modified_risk - mitigated_risk

    risk_after = max(risk_before + net_delta, 0)

    if net_delta > 0:
        direction = "increased"
    elif net_delta < 0:
        direction = "decreased"
    else:
        direction = "stable"

    return DriftResult(
        project_id=baseline.project_id,
        baseline_finding_count=baseline.total_findings,
        pr_finding_count=pr_analysis.total_findings,
        added_findings=added,
        modified_findings=modified,
        mitigated_findings=mitigated,
        severity_delta=severity_delta,
        risk_score_before=risk_before,
        risk_score_after=risk_after,
        net_risk_delta=net_delta,
        risk_direction=direction,
        computed_at=datetime.now(timezone.utc).isoformat(),
        errors=errors,
    )


def _to_drift_findings(pr_findings: list[PRFinding]) -> list[DriftFinding]:
    """Convert PR findings to drift findings, sorted by severity (highest first)."""
    drift = [
        DriftFinding(
            title=f.title,
            severity=f.severity,
            pr_status=f.pr_status,
            threat_description=f.threat_description,
            categories=f.categories,
            confidence=f.confidence,
            impact=f.impact,
            fix=f.fix,
        )
        for f in pr_findings
    ]
    drift.sort(key=lambda d: -severity_score(d.severity))
    return drift


def _compute_severity_delta(pr: NormalizedPRAnalysis) -> SeverityDelta:
    """Net change in finding counts per severity level.

    Positive = more findings at that severity; negative = fewer.
    """
    counts: dict[str, int] = {s: 0 for s in SEVERITY_ORDER}

    for f in pr.introduced + pr.new_findings + pr.modified:
        sev = f.severity.lower()
        if sev in counts:
            counts[sev] += 1

    for f in pr.mitigated:
        sev = f.severity.lower()
        if sev in counts:
            counts[sev] -= 1

    return SeverityDelta(
        critical=counts.get("critical", 0),
        high=counts.get("high", 0),
        medium=counts.get("medium", 0),
        low=counts.get("low", 0),
    )


def _sum_risk(findings: list[PRFinding]) -> int:
    return sum(severity_score(f.severity) for f in findings)
