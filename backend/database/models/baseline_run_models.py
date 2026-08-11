"""Baseline Analysis Run tracking model.

One row per baseline analysis execution, giving the Runs tab
the same time/status/severity visibility that PRAnalysisRun
provides for PR analyses.

Unlike PRAnalysisRun (upserted: one row per PR), baseline runs
are append-only so the full execution history is preserved.
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class BaselineRunStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    OUTDATED = "outdated"


class BaselineAnalysisRun(Base):
    """One row per baseline analysis execution for a project.

    ``summary_json`` stores a compact severity snapshot set on
    completion::

        {
            "severity_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0},
            "total_findings": 0,
            "risk_direction": "stable"   # "increasing" | "decreasing" | "stable"
        }
    """

    __tablename__ = "baseline_analysis_runs"
    __table_args__ = (
        Index("idx_baseline_runs_project_status", "project_id", "status"),
        Index("idx_baseline_runs_project_created", "project_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Celery job_id used to correlate with Redis status cache
    job_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)

    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        server_default=BaselineRunStatus.PENDING.value,
    )

    # Timing
    started_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    # Optional link to the resulting ThreatModelBaseline row
    baseline_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("threat_model_baselines.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Branch context
    repo_full_name: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    base_branch: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Compact severity snapshot — never stores full threat_model_json
    summary_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<BaselineAnalysisRun(id={self.id}, project={self.project_id}, status={self.status})>"
