"""
PR comment generator — converts drift and recommendation into GitHub-ready markdown.

Designed to be consumed in a few seconds by a developer reviewing a PR.
Highlights what changed, whether review is needed, and key threat details.
"""

from __future__ import annotations

from phase3.reporting.report_formatter import (
    action_indicator,
    format_finding_line,
    format_risk_delta_line,
    format_stats_line,
    risk_direction_indicator,
)
from phase3.schemas.alerts import PRCommentData, ReviewRecommendation
from phase3.schemas.drift import DriftResult


def generate_pr_comment(
    drift: DriftResult,
    recommendation: ReviewRecommendation,
    *,
    repo_name: str = "",
    pr_number: int = 0,
    max_findings_shown: int = 10,
) -> PRCommentData:
    """Build a structured PR comment from drift analysis and recommendation."""
    title = _build_title(drift, recommendation)
    risk_summary = _build_risk_summary(drift)
    added_section = _build_added_section(drift, max_findings_shown)
    mitigated_section = _build_mitigated_section(drift, max_findings_shown)
    recommendation_section = _build_recommendation_section(recommendation)

    full = _assemble_comment(
        title=title,
        risk_summary=risk_summary,
        added_section=added_section,
        mitigated_section=mitigated_section,
        recommendation_section=recommendation_section,
        drift=drift,
    )

    return PRCommentData(
        title=title,
        risk_summary=risk_summary,
        added_section=added_section,
        mitigated_section=mitigated_section,
        recommendation_section=recommendation_section,
        full_comment=full,
    )


def _build_title(drift: DriftResult, rec: ReviewRecommendation) -> str:
    indicator = risk_direction_indicator(drift.risk_direction)
    return f"Security Drift Analysis {indicator}"


def _build_risk_summary(drift: DriftResult) -> str:
    lines = [
        format_risk_delta_line(drift),
        f"Findings: {format_stats_line(drift)}",
        f"Baseline: {drift.baseline_finding_count} existing finding(s)",
    ]
    return "\n".join(lines)


def _build_added_section(drift: DriftResult, max_shown: int) -> str:
    if not drift.added_findings:
        return ""

    lines = [f"### New Threats ({len(drift.added_findings)})"]
    for f in drift.added_findings[:max_shown]:
        lines.append(format_finding_line(f.title, f.severity, f.threat_description))

    remaining = len(drift.added_findings) - max_shown
    if remaining > 0:
        lines.append(f"\n*...and {remaining} more*")

    return "\n".join(lines)


def _build_mitigated_section(drift: DriftResult, max_shown: int) -> str:
    if not drift.mitigated_findings:
        return ""

    lines = [f"### Mitigated ({len(drift.mitigated_findings)})"]
    for f in drift.mitigated_findings[:max_shown]:
        lines.append(f"- [RESOLVED] **{f.title}** ({f.severity})")

    remaining = len(drift.mitigated_findings) - max_shown
    if remaining > 0:
        lines.append(f"\n*...and {remaining} more*")

    return "\n".join(lines)


def _build_recommendation_section(rec: ReviewRecommendation) -> str:
    indicator = action_indicator(rec.action)
    lines = [
        "### Recommendation",
        f"**{indicator}** {rec.summary}",
    ]
    if rec.reasons:
        lines.append("")
        for reason in rec.reasons:
            lines.append(f"- {reason}")
    return "\n".join(lines)


def _assemble_comment(
    *,
    title: str,
    risk_summary: str,
    added_section: str,
    mitigated_section: str,
    recommendation_section: str,
    drift: DriftResult,
) -> str:
    """Assemble the full markdown comment."""
    parts = [
        f"## {title}",
        "",
        risk_summary,
    ]

    if added_section:
        parts.extend(["", added_section])

    if drift.modified_findings:
        parts.extend(
            [
                "",
                f"### Modified ({len(drift.modified_findings)})",
            ]
        )
        for f in drift.modified_findings[:5]:
            parts.append(format_finding_line(f.title, f.severity, f.threat_description))

    if mitigated_section:
        parts.extend(["", mitigated_section])

    parts.extend(["", recommendation_section])

    parts.extend(
        [
            "",
            "---",
            f"*Analyzed against {drift.baseline_finding_count} baseline finding(s). Computed at {drift.computed_at}.*",
        ]
    )

    return "\n".join(parts)
