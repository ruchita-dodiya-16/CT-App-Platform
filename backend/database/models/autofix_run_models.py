"""AutoFix standalone run tracking, audit trail, and deferred merge queue."""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class AutoFixRunStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class MergeQueueStatus(str, enum.Enum):
    PENDING = "pending"
    MERGED = "merged"
    EXPIRED = "expired"
    FAILED = "failed"


class AutoFixRun(Base):
    """One row per UI/CLI-triggered standalone AutoFix execution."""

    __tablename__ = "autofix_runs"
    __table_args__ = (
        Index("idx_autofix_runs_project_status", "project_id", "status"),
        Index("idx_autofix_runs_job_id", "job_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        server_default=AutoFixRunStatus.PENDING.value,
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    result_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<AutoFixRun(id={self.id}, project={self.project_id}, status={self.status})>"


class AutoFixAudit(Base):
    """Audit log for merge and revert actions."""

    __tablename__ = "autofix_audit"
    __table_args__ = (Index("idx_autofix_audit_project_run", "project_id", "run_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    pr_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    revert_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    actor: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    detail_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    def __repr__(self) -> str:
        return f"<AutoFixAudit(project={self.project_id}, action={self.action})>"


class AutoFixMergeQueue(Base):
    """PRs waiting for branch protection conditions to be satisfied before merge."""

    __tablename__ = "autofix_merge_queue"
    __table_args__ = (
        Index("idx_mq_project_status", "project_id", "status"),
        Index("idx_mq_repo_pr", "repo_full_name", "pr_number", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    repo_full_name: Mapped[str] = mapped_column(String(512), nullable=False)
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    finding_id: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    merge_method: Mapped[str] = mapped_column(String(32), nullable=False, server_default="squash")
    commit_title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=MergeQueueStatus.PENDING.value,
    )
    merge_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    detail_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<AutoFixMergeQueue(repo={self.repo_full_name}, pr=#{self.pr_number}, status={self.status})>"
