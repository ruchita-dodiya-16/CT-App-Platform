"""
Alert and reporting data structures.

Defines the output contracts for review recommendations, PR comments,
and Slack alerts — the consumer-facing artifacts of Phase 3.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

ACTION_APPROVE = "approve"
ACTION_REVIEW = "review"
ACTION_ESCALATE = "escalate"


@dataclass
class ReviewRecommendation:
    """Decision on whether a PR needs human review."""

    action: str
    reasons: list[str]
    summary: str
    confidence: float = 1.0

    @property
    def needs_human_review(self) -> bool:
        return self.action in (ACTION_REVIEW, ACTION_ESCALATE)

    @property
    def is_escalation(self) -> bool:
        return self.action == ACTION_ESCALATE

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "needs_human_review": self.needs_human_review,
            "is_escalation": self.is_escalation,
        }


@dataclass
class PRCommentData:
    """Structured PR comment ready for posting to GitHub."""

    title: str
    risk_summary: str
    added_section: str
    mitigated_section: str
    recommendation_section: str
    full_comment: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SlackAlertData:
    """Structured Slack alert for security / leadership channels."""

    headline: str
    risk_indicator: str
    findings_summary: str
    action_required: str
    full_message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PRReviewComment:
    """Single inline review comment positioned on a file in the PR diff."""

    path: str
    line: int
    body: str
    severity: str = ""
    start_line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if d["start_line"] is None:
            del d["start_line"]
        return d


@dataclass
class PRReviewPayload:
    """Complete PR review: overall verdict, summary body, and inline comments.

    ``verdict`` maps to the GitHub review event:
      - ``approve``  → APPROVE
      - ``comment``  → COMMENT
      - ``request_changes`` → REQUEST_CHANGES
    """

    verdict: str
    summary: str
    body: str
    comments: list[PRReviewComment] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "summary": self.summary,
            "body": self.body,
            "comments": [c.to_dict() for c in self.comments],
        }


REVIEW_APPROVE = "approve"
REVIEW_COMMENT = "comment"
REVIEW_REQUEST_CHANGES = "request_changes"


@dataclass
class Phase3Result:
    """Complete Phase 3 pipeline output for a single PR."""

    project_id: int
    drift: dict[str, Any]
    recommendation: dict[str, Any]
    pr_comment: dict[str, Any]
    slack_alert: dict[str, Any]
    review_payload: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
