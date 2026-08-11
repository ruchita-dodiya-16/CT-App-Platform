"""
Risk summarizer — generates human-readable summaries of security drift.

Produces text suitable for embedding in PR comments, Slack alerts,
and audit reports. Keeps language concise and accessible to both
developers and security leadership.
"""

from __future__ import annotations

from phase3.schemas.drift import DriftResult
from phase3.utils.severity_utils import SEVERITY_ORDER


def summarize_risk_direction(drift: DriftResult) -> str:
    """One-line risk direction statement."""
    if drift.risk_direction == "increased":
        return f"Risk increased (delta: +{drift.net_risk_delta})"
    if drift.risk_direction == "decreased":
        return f"Risk decreased (delta: {drift.net_risk_delta})"
    return "Risk unchanged"


def summarize_drift_findings(drift: DriftResult) -> str:
    """Multi-line summary of what changed."""
    lines: list[str] = []

    if drift.added_findings:
        lines.append(f"New threats: {len(drift.added_findings)}")
        for sev in SEVERITY_ORDER:
            count = sum(1 for f in drift.added_findings if f.severity == sev)
            if count > 0:
                lines.append(f"  {sev.capitalize()}: {count}")

    if drift.modified_findings:
        lines.append(f"Modified threats: {len(drift.modified_findings)}")

    if drift.mitigated_findings:
        lines.append(f"Mitigated threats: {len(drift.mitigated_findings)}")
        for sev in SEVERITY_ORDER:
            count = sum(1 for f in drift.mitigated_findings if f.severity == sev)
            if count > 0:
                lines.append(f"  {sev.capitalize()}: {count}")

    if not lines:
        lines.append("No security-relevant changes detected.")

    return "\n".join(lines)


def summarize_severity_delta(drift: DriftResult) -> str:
    """Show net severity changes as a compact string."""
    delta = drift.severity_delta
    parts: list[str] = []
    for sev, count in [
        ("critical", delta.critical),
        ("high", delta.high),
        ("medium", delta.medium),
        ("low", delta.low),
    ]:
        if count != 0:
            sign = "+" if count > 0 else ""
            parts.append(f"{sev}: {sign}{count}")
    return ", ".join(parts) if parts else "no severity changes"


def summarize_top_threats(drift: DriftResult, max_items: int = 5) -> list[str]:
    """List the most impactful new threats (title + severity)."""
    items: list[str] = []
    for f in drift.added_findings[:max_items]:
        items.append(f"[{f.severity.upper()}] {f.title}")
    return items


def summarize_mitigations(drift: DriftResult, max_items: int = 5) -> list[str]:
    """List mitigated threats (title + severity)."""
    items: list[str] = []
    for f in drift.mitigated_findings[:max_items]:
        items.append(f"[{f.severity.upper()}] {f.title}")
    return items


def summarize_baseline_context(drift: DriftResult) -> str:
    """Brief context about the baseline being compared against."""
    return f"Baseline: {drift.baseline_finding_count} finding(s), risk score {drift.risk_score_before}"


def build_executive_summary(drift: DriftResult) -> str:
    """CISO-readable one-paragraph summary."""
    direction = summarize_risk_direction(drift)
    parts = [direction + "."]

    if drift.added_count > 0:
        sev_counts = _severity_counts(drift.added_findings)
        parts.append(f"{drift.added_count} new threat(s) identified ({sev_counts}).")

    if drift.mitigated_count > 0:
        parts.append(f"{drift.mitigated_count} threat(s) mitigated.")

    parts.append(f"Risk score moved from {drift.risk_score_before} to {drift.risk_score_after}.")

    return " ".join(parts)


def _severity_counts(findings: list) -> str:
    counts: dict[str, int] = {}
    for f in findings:
        sev = f.severity.lower()
        counts[sev] = counts.get(sev, 0) + 1
    parts = []
    for sev in SEVERITY_ORDER:
        if sev in counts:
            parts.append(f"{counts[sev]} {sev}")
    return ", ".join(parts) if parts else "none"
