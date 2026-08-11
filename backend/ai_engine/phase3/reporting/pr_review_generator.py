"""
PR review generator — converts PR analysis findings into inline review
comments positioned on the files changed in the PR diff.

Produces a ``PRReviewPayload`` containing:
- An overall verdict (approve / comment / request_changes) derived from
  the recommendation action.
- A markdown summary body with the merge decision and reasoning.
- Individual ``PRReviewComment`` objects anchored to specific file/line
  locations extracted from the PR analysis findings.

Only risk-increasing findings (introduced, new, modified) produce inline
comments. Mitigated findings are mentioned only in the summary body.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from phase3.reporting.report_formatter import (
    action_indicator,
    format_risk_delta_line,
    severity_indicator,
)


def _format_computed_at(computed_at) -> str:
    """Format a computed_at timestamp as human-readable (e.g. 'April 29, 2026 at 2:05 PM UTC').

    Accepts ISO-8601 strings or datetime objects. Falls back to the raw value on parse error.

    Uses explicit components instead of ``%-d`` / ``%-I`` in strftime — those modifiers are
    not supported on Windows and raise ``ValueError: Invalid format string``.
    """
    if computed_at is None:
        return "unknown"
    try:
        if isinstance(computed_at, str):
            dt = datetime.fromisoformat(computed_at.replace("Z", "+00:00"))
        elif isinstance(computed_at, datetime):
            dt = computed_at
        else:
            return str(computed_at)
        dt_utc = dt.astimezone(timezone.utc)
        month = dt_utc.strftime("%B")
        day = dt_utc.day
        year = dt_utc.year
        hour24 = dt_utc.hour
        minute = dt_utc.minute
        h12 = hour24 % 12
        if h12 == 0:
            h12 = 12
        am_pm = "AM" if hour24 < 12 else "PM"
        return f"{month} {day}, {year} at {h12}:{minute:02d} {am_pm} UTC"
    except Exception:
        return str(computed_at)


from phase3.schemas.alerts import (
    ACTION_APPROVE,
    ACTION_ESCALATE,
    REVIEW_APPROVE,
    REVIEW_COMMENT,
    REVIEW_REQUEST_CHANGES,
    PRReviewComment,
    PRReviewPayload,
    ReviewRecommendation,
)
from phase3.schemas.drift import DriftResult
from phase3.schemas.pr_analysis import NormalizedPRAnalysis, PRFinding

logger = logging.getLogger(__name__)

MAX_INLINE_COMMENTS = 25


def generate_pr_review(
    drift: DriftResult,
    recommendation: ReviewRecommendation,
    pr_analysis: NormalizedPRAnalysis,
    *,
    repo_name: str = "",
    pr_number: int = 0,
) -> PRReviewPayload:
    """Build a structured PR review from drift, recommendation, and findings.

    The review includes inline comments on files where security-relevant
    findings were detected, plus an overall verdict and summary.
    """
    verdict = _map_verdict(recommendation)
    inline_comments = _build_inline_comments(pr_analysis, drift)
    body = _build_review_body(drift, recommendation, inline_comments)
    summary = _build_summary_line(recommendation, drift)

    return PRReviewPayload(
        verdict=verdict,
        summary=summary,
        body=body,
        comments=inline_comments,
    )


def _map_verdict(recommendation: ReviewRecommendation) -> str:
    if recommendation.action == ACTION_APPROVE:
        return REVIEW_APPROVE
    if recommendation.action == ACTION_ESCALATE:
        return REVIEW_REQUEST_CHANGES
    return REVIEW_COMMENT


def _build_inline_comments(
    pr_analysis: NormalizedPRAnalysis,
    drift: DriftResult,
) -> list[PRReviewComment]:
    """Create inline comments from risk-increasing findings that have locations."""
    risk_findings = pr_analysis.risk_increasing_findings
    if not risk_findings:
        return []

    comments: list[PRReviewComment] = []
    for finding in risk_findings[:MAX_INLINE_COMMENTS]:
        for location in finding.locations:
            comment = _finding_to_comment(finding, location)
            if comment is not None:
                comments.append(comment)

    return comments


def _finding_to_comment(
    finding: PRFinding,
    location: dict[str, Any],
) -> PRReviewComment | None:
    """Convert a single finding + location into an inline review comment."""
    raw_path = location.get("file", "")
    lines_str = location.get("lines", "")
    if not raw_path or not lines_str:
        return None

    repo = location.get("repo", "")
    path = normalize_diff_path(raw_path, repo)

    line, start_line = _parse_lines(lines_str)
    if line is None:
        return None

    body = _format_comment_body(finding, location)

    return PRReviewComment(
        path=path,
        line=line,
        body=body,
        severity=finding.severity,
        start_line=start_line,
    )


def normalize_diff_path(raw_path: str, repo: str = "") -> str:
    """Normalize an agent-emitted file path to a VCS-diff-relative path.

    Agents are instructed (see ``project_analysis.constants.FILE_PATH_INSTRUCTION``)
    to emit paths as ``<repo_name>/codebase/<path_inside_repo>``. The workspace
    layout itself can also produce longer prefixes like
    ``user_codebase/<owner>/<repo>/codebase/<path>``. GitHub (and every other
    VCS's diff API) uses **bare repo-relative** paths — so if we post
    ``codebase/routes.py`` against a repo whose actual file is ``routes.py``,
    the inline comment gets rejected (422) and the whole review falls back to
    a single PR-level body comment.

    This normalization runs **once, centrally**, for every VCS plugin. Rules
    (applied in order, first match wins):

    1. If the path contains ``/codebase/`` anywhere, take everything *after*
       the first ``/codebase/``. This cleanly handles every agent-emitted
       shape: ``repo/codebase/x``, ``org_repo/codebase/x``,
       ``org/repo/codebase/x``, ``user_codebase/org/repo/codebase/x``.
    2. If the path starts with ``codebase/`` (no repo segment), strip it.
    3. Else, try stripping the ``{repo}/`` or ``{org}_{repo}/`` prefix if
       a repo hint is provided (covers agents that drop the ``codebase/``
       marker).
    4. Otherwise leave the path as-is.

    Args:
        raw_path: The ``file`` field from a finding's ``locations`` entry.
        repo: Optional repo hint in ``owner/repo`` form from the same entry.

    Returns:
        A VCS-diff-relative path suitable for posting as an inline comment.
    """
    path = raw_path.strip().lstrip("/")
    if not path:
        return path

    marker = "/codebase/"
    marker_idx = path.find(marker)
    if marker_idx != -1:
        return path[marker_idx + len(marker) :]

    if path.startswith("codebase/"):
        return path[len("codebase/") :]

    if repo:
        for prefix in (repo.replace("/", "_") + "/", repo + "/"):
            if path.startswith(prefix):
                return path[len(prefix) :]

    return path


def _parse_lines(lines_str: str) -> tuple[int | None, int | None]:
    """Parse a lines range string like '10-25' into (end_line, start_line).

    GitHub's review comment API uses ``line`` for the end of the range and
    ``start_line`` for multi-line spans.  For single-line references the
    start_line is None.
    """
    parts = lines_str.split("-")
    try:
        if len(parts) == 2:
            start = int(parts[0])
            end = int(parts[1])
            if start == end:
                return (start, None)
            return (end, start)
        if len(parts) == 1:
            return (int(parts[0]), None)
    except (ValueError, IndexError):
        pass
    return (None, None)


def _format_comment_body(finding: PRFinding, location: dict[str, Any]) -> str:
    """Build the markdown body for a single inline comment."""
    badge = severity_indicator(finding.severity)
    role = location.get("role", "")
    lines: list[str] = [
        f"**{badge} — {finding.title}**",
        "",
        finding.threat_description,
    ]

    if role:
        lines.append(f"\n**Role in attack:** {role}")

    if finding.exploit:
        lines.append(f"\n**How it can be exploited:** {finding.exploit}")

    if finding.impact:
        lines.append(f"\n**Impact:** {finding.impact}")

    if finding.fix:
        lines.append(f"\n**Suggested fix:** {finding.fix}")

    status_label = {
        "introduced": "🆕 Introduced by this PR",
        "new": "🆕 New finding",
        "modified": "✏️ Modified by this PR",
    }.get(finding.pr_status, "")
    if status_label:
        lines.append(f"\n_{status_label}_")

    return "\n".join(lines)


def _build_review_body(
    drift: DriftResult,
    recommendation: ReviewRecommendation,
    comments: list[PRReviewComment],
) -> str:
    """Build the overall review body markdown."""
    indicator = action_indicator(recommendation.action)
    parts: list[str] = [
        "## CognitivTrust Security Review",
        "",
        f"**{indicator}**",
        "",
        recommendation.summary,
        "",
        "---",
        "",
        "### Risk Assessment",
        "",
        format_risk_delta_line(drift),
    ]

    if recommendation.reasons:
        parts.append("")
        parts.append("**Key reasons:**")
        for reason in recommendation.reasons:
            parts.append(f"- {reason}")

    if drift.added_count > 0:
        parts.extend(
            [
                "",
                f"### Security Findings ({drift.added_count} new)",
            ]
        )
        for f in drift.added_findings[:5]:
            parts.append(f"- {severity_indicator(f.severity)} **{f.title}**: {f.threat_description}")
        remaining = drift.added_count - 5
        if remaining > 0:
            parts.append(f"\n*...and {remaining} more*")

    if drift.mitigated_count > 0:
        mitigated_counts = _severity_counts(drift.mitigated_findings)
        parts.extend(
            [
                "",
                f"### Mitigated ({drift.mitigated_count})",
            ]
        )
        sev_line = _format_severity_counts_line(mitigated_counts)
        if sev_line:
            parts.append(f"- By severity: {sev_line}")
        for f in drift.mitigated_findings[:3]:
            parts.append(f"- ✅ **{f.title}** ({f.severity})")

    if comments:
        parts.extend(
            [
                "",
                "---",
                f"*{len(comments)} inline comment(s) placed on specific files above.*",
            ]
        )

    parts.extend(
        [
            "",
            "---",
            f"*Analyzed against {drift.baseline_finding_count} baseline finding(s). Computed at {_format_computed_at(drift.computed_at)}.*",
        ]
    )

    return "\n".join(parts)


def _build_summary_line(
    recommendation: ReviewRecommendation,
    drift: DriftResult,
) -> str:
    """One-line summary for the review."""
    indicator = action_indicator(recommendation.action)
    return f"{indicator} — {recommendation.summary}"


def _severity_counts(findings: list[Any]) -> dict[str, int]:
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for finding in findings or []:
        sev = str(getattr(finding, "severity", "")).lower()
        if sev in counts:
            counts[sev] += 1
    return counts


def _format_severity_counts_line(counts: dict[str, int]) -> str:
    order = ("critical", "high", "medium", "low")
    parts = [f"{sev} {counts.get(sev, 0)}" for sev in order if counts.get(sev, 0) > 0]
    return ", ".join(parts)
