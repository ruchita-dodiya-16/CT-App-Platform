"""
PR Analysis Run tracking models.

Tracks the full lifecycle of each PR analysis run: from NOT_RUN through
PENDING_BASELINE, IN_PROGRESS, COMPLETED, OUTDATED, FAILED, MERGED, DISCARDED.

Multiple rows per (project_id, repo_full_name, pr_number) are keyed by
``run_sequence`` so re-runs appear as separate history entries.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class PRAnalysisRunStatus(str, enum.Enum):
    NOT_RUN = "not_run"
    PENDING_BASELINE = "pending_baseline"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    OUTDATED = "outdated"
    MERGED = "merged"
    DISCARDED = "discarded"


# Terminal success-like statuses (not active; block re-trigger unless SHA stale)
TERMINAL_ANALYZED_STATUSES = frozenset(
    {
        PRAnalysisRunStatus.COMPLETED,
        PRAnalysisRunStatus.COMPLETED_WITH_WARNINGS,
        PRAnalysisRunStatus.MERGED,
    }
)


# Statuses that mean analysis is actively running (block new triggers)
ACTIVE_STATUSES = frozenset(
    {
        PRAnalysisRunStatus.PENDING_BASELINE,
        PRAnalysisRunStatus.IN_PROGRESS,
    }
)

# Statuses that allow a new trigger
TRIGGERABLE_STATUSES = frozenset(
    {
        PRAnalysisRunStatus.NOT_RUN,
        PRAnalysisRunStatus.FAILED,
        PRAnalysisRunStatus.OUTDATED,
    }
)


class PRAnalysisRun(Base):
    """Per-PR analysis run tracking row.

    Multiple rows per (project_id, repo_full_name, pr_number) are allowed —
    ``run_sequence`` distinguishes re-runs. The latest sequence is the
    authoritative state for the frontend to poll. Celery task IDs are stored
    so the webhook handler can revoke in-flight tasks on new commits.
    """

    __tablename__ = "pr_analysis_runs"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "repo_full_name",
            "pr_number",
            "run_sequence",
            name="uq_pr_analysis_runs_project_pr_seq",
        ),
        Index("idx_pr_analysis_runs_project_status", "project_id", "status"),
        Index("idx_pr_analysis_runs_celery_task", "celery_task_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    run_sequence: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    pr_url: Mapped[str] = mapped_column(String(1000), nullable=False, server_default="")
    pr_title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    pr_author: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    repo_full_name: Mapped[str] = mapped_column(String(500), nullable=False, server_default="")
    base_branch: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # source_branch is the feature/fix branch the PR was opened FROM.
    # This is the correlation key used by the Metrics Engine to join
    # agent_traces.branch_name -> pr_analysis_runs.source_branch for
    # Pre-PR / Post-PR split (Phase 2 engineering_metrics.py).
    source_branch: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Deployment tracking — set by webhook when the PR's commit is deployed.
    deployed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    deployment_environment: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # Revert tracking — set when a revert commit references this PR's title.
    was_reverted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    reverted_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    # Commit tracking — head_sha is the SHA we analyzed (or are analyzing),
    # latest_head_sha is the most recent SHA GitHub reported via webhook.
    # When they differ and status == COMPLETED, the row is OUTDATED.
    head_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    latest_head_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    # Current lifecycle state (see PRAnalysisRunStatus)
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        server_default=PRAnalysisRunStatus.NOT_RUN.value,
    )
    trigger: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, server_default="manual")

    # Celery task IDs for revocation
    celery_task_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    baseline_task_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Error details when status == FAILED
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Link to the completed assessment (set when status == COMPLETED)
    assessment_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("pr_threat_assessments.id", ondelete="SET NULL"),
        nullable=True,
    )

    started_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<PRAnalysisRun(project={self.project_id}, pr={self.pr_number}, status={self.status})>"

    @property
    def is_active(self) -> bool:
        return self.status in (s.value for s in ACTIVE_STATUSES)

    @property
    def is_outdated(self) -> bool:
        return self.status == PRAnalysisRunStatus.OUTDATED.value

    @property
    def commit_mismatch(self) -> bool:
        """True when a new commit exists that hasn't been analyzed yet."""
        if not self.head_sha or not self.latest_head_sha:
            return False
        return self.head_sha != self.latest_head_sha
