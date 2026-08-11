"""
Threat model versioning models — baselines, per-PR assessments, and dismissed findings.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class ThreatModelBaseline(Base):
    """Versioned baseline threat model snapshot for a project."""

    __tablename__ = "threat_model_baselines"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "version",
            name="uq_baseline_project_version",
        ),
        Index("idx_baseline_project", "project_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    architecture_mermaid: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    threat_model_json: Mapped[dict] = mapped_column(JSON, nullable=False, server_default="{}")
    sca_result_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    base_branch: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    created_by: Mapped[str] = mapped_column(String(255), nullable=False, server_default="system")

    def __repr__(self) -> str:
        return f"<ThreatModelBaseline(project={self.project_id}, v={self.version})>"


class PRThreatAssessment(Base):
    """Per-PR threat analysis result linked to a baseline version."""

    __tablename__ = "pr_threat_assessments"
    __table_args__ = (
        Index(
            "idx_pr_assessment_project_pr",
            "project_id",
            "repo_full_name",
            "pr_number",
        ),
        Index(
            "uq_pr_threat_assessments_pending",
            "project_id",
            "repo_full_name",
            "pr_number",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    pr_url: Mapped[str] = mapped_column(String(1000), nullable=False, server_default="")
    repo_full_name: Mapped[str] = mapped_column(String(500), nullable=False, server_default="")
    base_branch: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    baseline_version: Mapped[int] = mapped_column(Integer, nullable=False)
    pr_threat_model_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    sca_result_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    drift_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    recommendation_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    recommendation_action: Mapped[str] = mapped_column(String(50), nullable=False, server_default="review")
    status: Mapped[str] = mapped_column(String(50), nullable=False, server_default="pending")
    # Commit SHA that was analyzed — populated by the PR analysis pipeline.
    head_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    resolved_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    def __repr__(self) -> str:
        return f"<PRThreatAssessment(project={self.project_id}, pr={self.pr_number}, status={self.status})>"


class DismissedFinding(Base):
    """Persistent false-positive / dismissed-finding memory for project analysis.

    When the Verification Engine rejects a finding, or a user explicitly dismisses
    one from the frontend, the finding's canonical_id and a content fingerprint are
    stored here. On subsequent analysis runs, findings whose canonical_id or
    fingerprint matches a stored record are filtered out before the Verification
    Engine sees them, preventing the same noise from surfacing on every scan.

    Reason values:
        "verification_rejected" — Verification Engine classified as FP/low-confidence.
        "user_dismissed"        — User explicitly dismissed from the findings UI.
        "false_positive"        — Generic FP label (e.g. imported from another system).
    """

    __tablename__ = "dismissed_findings"
    __table_args__ = (
        Index("idx_dismissed_project", "project_id"),
        Index("idx_dismissed_canonical", "project_id", "canonical_id"),
        Index("idx_dismissed_fingerprint", "project_id", "fingerprint"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Canonical ID from deterministic_postprocess.canonical_finding_id()
    canonical_id: Mapped[str] = mapped_column(String(128), nullable=False)
    # Stable hash of (file_path, category, description_prefix) — survives line
    # number drift so the same logical issue is suppressed even if the code
    # moves a few lines between scans.
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(50), nullable=False, server_default="verification_rejected")
    # Human-readable note explaining why this was dismissed (optional).
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    dismissed_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    # "system" for pipeline-driven dismissals; user_id string for manual.
    dismissed_by: Mapped[str] = mapped_column(String(255), nullable=False, server_default="system")

    def __repr__(self) -> str:
        return (
            f"<DismissedFinding(project={self.project_id}, canonical_id={self.canonical_id!r}, reason={self.reason!r})>"
        )
