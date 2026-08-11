"""
Slack alert generator — converts drift and recommendation into human-friendly Slack messages.

Designed for security and leadership channels: high-signal, concise,
human-readable, with clear action guidance and contextual messaging.
"""

from __future__ import annotations

from phase3.reporting.report_formatter import (
    action_indicator,
    risk_direction_indicator,
)
from phase3.schemas.alerts import ReviewRecommendation, SlackAlertData
from phase3.schemas.drift import DriftResult
from phase3.utils.severity_utils import SEVERITY_ORDER

_SEVERITY_EMOJI = {
    "critical": "🚨",
    "high": "🔴",
    "medium": "🟠",
    "low": "🟡",
}


def generate_slack_alert(
    drift: DriftResult,
    recommendation: ReviewRecommendation,
    *,
    repo_name: str = "",
    pr_number: int = 0,
    pr_url: str = "",
    max_threat_lines: int = 3,
) -> SlackAlertData:
    """Build a human-friendly Slack alert from drift analysis and recommendation."""
    headline = _build_headline(repo_name, pr_number, recommendation)
    risk_indicator = _build_risk_indicator(drift)
    findings_summary = _build_findings_summary(drift, max_threat_lines)
    action_required = _build_action(recommendation, pr_url)

    full_message = _assemble_message(
        headline=headline,
        risk_indicator=risk_indicator,
        findings_summary=findings_summary,
        action_required=action_required,
    )

    return SlackAlertData(
        headline=headline,
        risk_indicator=risk_indicator,
        findings_summary=findings_summary,
        action_required=action_required,
        full_message=full_message,
    )


def _build_headline(repo_name: str, pr_number: int, recommendation: ReviewRecommendation) -> str:
    """Build a status-aware, human-readable headline."""
    action_headlines = {
        "approve": "No new security risks detected",
        "review": "Security review needed before merging",
        "escalate": "Critical security risk — merge blocked",
    }
    base = action_headlines.get(recommendation.action, "Security analysis complete")
    parts = [base]
    if repo_name and pr_number:
        parts.append(f"— {repo_name} PR #{pr_number}")
    elif repo_name:
        parts.append(f"— {repo_name}")
    elif pr_number:
        parts.append(f"— PR #{pr_number}")
    return " ".join(parts)


def _build_risk_indicator(drift: DriftResult) -> str:
    direction = risk_direction_indicator(drift.risk_direction)
    sign = "+" if drift.net_risk_delta > 0 else ""
    delta_str = f"{sign}{drift.net_risk_delta}" if drift.net_risk_delta != 0 else "no change"
    return f"{direction} (risk score: {delta_str})"


def _build_findings_summary(drift: DriftResult, max_lines: int) -> str:
    """Build a compact 1–3 line summary of what changed security-wise."""
    lines: list[str] = []

    if drift.added_findings:
        severity_parts = _compact_severity_counts(drift.added_findings)
        # First line: count + severity breakdown
        lines.append(f"{len(drift.added_findings)} new issue(s) · {severity_parts}")
        # Up to 2 bullet points (keep it scannable)
        for f in drift.added_findings[:2]:
            emoji = _SEVERITY_EMOJI.get(f.severity.lower(), "•")
            lines.append(f"  {emoji} {f.title}")
        if len(drift.added_findings) > 2:
            lines.append(f"  _+{len(drift.added_findings) - 2} more_")

    elif drift.mitigated_findings and not drift.added_findings:
        lines.append(f"{len(drift.mitigated_findings)} existing issue(s) resolved — no new risks.")

    if not lines:
        lines.append("No security-relevant changes in this PR.")

    return "\n".join(lines)


def _build_action(rec: ReviewRecommendation, pr_url: str) -> str:
    indicator = action_indicator(rec.action)
    # Keep it to a single actionable line
    return indicator


def _assemble_message(
    *,
    headline: str,
    risk_indicator: str,
    findings_summary: str,
    action_required: str,
) -> str:
    """Build a compact Slack message (mrkdwn fallback for send_notification)."""
    parts = [f"*{headline}*"]
    if findings_summary:
        parts.append(findings_summary)
    parts.append(action_required)
    return "\n".join(parts)


def _compact_severity_counts(findings: list) -> str:
    counts: dict[str, int] = {}
    for f in findings:
        sev = f.severity.lower()
        counts[sev] = counts.get(sev, 0) + 1
    parts = []
    for sev in SEVERITY_ORDER:
        if sev in counts:
            emoji = _SEVERITY_EMOJI.get(sev, "")
            parts.append(f"{emoji} {counts[sev]} {sev}" if emoji else f"{counts[sev]} {sev}")
    return ", ".join(parts) if parts else "none"
