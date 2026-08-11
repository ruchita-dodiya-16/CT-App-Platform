"""
Shared formatting utilities for Phase 3 reporting.

Provides building blocks used by both the PR comment generator and
Slack alert generator to maintain consistent language and structure.
"""

from __future__ import annotations

from phase3.schemas.alerts import ReviewRecommendation
from phase3.schemas.drift import DriftResult


def risk_direction_indicator(direction: str) -> str:
    """Return a human-friendly emoji indicator for risk direction."""
    return {
        "increased": "🔴 Risk increased",
        "decreased": "🟢 Risk decreased",
        "stable": "🟡 Risk unchanged",
    }.get(direction, "⚪ Unknown")


def action_indicator(action: str) -> str:
    """Return a human-friendly action label."""
    return {
        "approve": "✅ Safe to merge",
        "review": "⚠️ Review before merging",
        "escalate": "🚨 Block merge — immediate attention required",
    }.get(action, "❓ Unknown")


def severity_indicator(severity: str) -> str:
    """Return a human-friendly severity badge."""
    return {
        "critical": "🚨 Critical",
        "high": "🔴 High",
        "medium": "🟠 Medium",
        "low": "🟡 Low",
    }.get(severity.lower(), "⚪ Unknown")


def format_finding_line(title: str, severity: str, description: str = "") -> str:
    """Format a single finding as a concise line."""
    badge = severity_indicator(severity)
    line = f"- {badge} **{title}**"
    if description:
        short = description[:120]
        if len(description) > 120:
            short += "..."
        line += f": {short}"
    return line


_RISK_THRESHOLDS = [
    (0, 25, "Low"),
    (25, 50, "Medium"),
    (50, 75, "High"),
    (75, 101, "Critical"),
]


def _risk_label(score: float | int) -> str:
    """Return qualitative label for a numeric risk score."""
    for lo, hi, label in _RISK_THRESHOLDS:
        if lo <= score < hi:
            return label
    return "Critical"


def format_risk_delta_line(drift: DriftResult) -> str:
    """One-line risk score change with qualitative labels and direction indicator."""
    before_label = _risk_label(drift.risk_score_before)
    after_label = _risk_label(drift.risk_score_after)
    delta = drift.net_risk_delta
    if delta > 0:
        direction = "↑ increase"
    elif delta < 0:
        direction = "↓ decrease"
    else:
        direction = "→ stable"
    sign = "+" if delta > 0 else ""
    return (
        f"Risk: {before_label} ({drift.risk_score_before}) → {after_label} ({drift.risk_score_after})"
        f" | {sign}{delta} {direction}"
    )


def format_stats_line(drift: DriftResult) -> str:
    """Compact stats for inline display."""
    parts = []
    if drift.added_count > 0:
        parts.append(f"{drift.added_count} new")
    if drift.modified_findings:
        parts.append(f"{len(drift.modified_findings)} modified")
    if drift.mitigated_count > 0:
        parts.append(f"{drift.mitigated_count} mitigated")
    return ", ".join(parts) if parts else "no changes"


def format_recommendation_line(rec: ReviewRecommendation) -> str:
    """One-line recommendation statement."""
    indicator = action_indicator(rec.action)
    return f"{indicator} {rec.summary}"
