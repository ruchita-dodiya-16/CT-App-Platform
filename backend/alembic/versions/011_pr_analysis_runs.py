"""PR Analysis Runs tracking table + head_sha on PR assessments.

Revision ID: 011_pr_analysis_runs
Revises: 010_production_hardening

Adds:
- ``pr_analysis_runs`` table: one row per (project_id, pr_number) tracking the
  full lifecycle (NOT_RUN → PENDING_BASELINE → IN_PROGRESS → COMPLETED /
  FAILED / OUTDATED → MERGED / DISCARDED).  Stores Celery task IDs for
  revocation, commit SHAs for staleness detection, and a link to the
  completed PRThreatAssessment.
- ``head_sha`` column on ``pr_threat_assessments``: records the exact commit
  SHA that was analyzed so staleness can be verified after the fact.
"""

import sqlalchemy as sa

from alembic import op

revision = "011_pr_analysis_runs"
down_revision = "010_production_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pr_analysis_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer,
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pr_number", sa.Integer, nullable=False),
        sa.Column("pr_url", sa.String(1000), nullable=False, server_default=""),
        sa.Column("pr_title", sa.String(500), nullable=True),
        sa.Column("pr_author", sa.String(255), nullable=True),
        sa.Column("repo_full_name", sa.String(500), nullable=False, server_default=""),
        sa.Column("base_branch", sa.String(255), nullable=True),
        sa.Column("head_sha", sa.String(64), nullable=True),
        sa.Column("latest_head_sha", sa.String(64), nullable=True),
        sa.Column(
            "status",
            sa.String(50),
            nullable=False,
            server_default="not_run",
        ),
        sa.Column("celery_task_id", sa.String(255), nullable=True),
        sa.Column("baseline_task_id", sa.String(255), nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column(
            "assessment_id",
            sa.Integer,
            sa.ForeignKey("pr_threat_assessments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    # Unique: one tracking row per PR per project
    op.create_index(
        "uq_pr_analysis_runs_project_pr",
        "pr_analysis_runs",
        ["project_id", "pr_number"],
        unique=True,
    )

    # Index for status queries (frontend polling, list endpoint)
    op.create_index(
        "idx_pr_analysis_runs_project_status",
        "pr_analysis_runs",
        ["project_id", "status"],
    )

    # Index for Celery task revocation lookups
    op.create_index(
        "idx_pr_analysis_runs_celery_task",
        "pr_analysis_runs",
        ["celery_task_id"],
    )

    # Add head_sha to existing pr_threat_assessments for audit trail
    op.add_column(
        "pr_threat_assessments",
        sa.Column("head_sha", sa.String(64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("pr_threat_assessments", "head_sha")
    op.drop_index("idx_pr_analysis_runs_celery_task", table_name="pr_analysis_runs")
    op.drop_index("idx_pr_analysis_runs_project_status", table_name="pr_analysis_runs")
    op.drop_index("uq_pr_analysis_runs_project_pr", table_name="pr_analysis_runs")
    op.drop_table("pr_analysis_runs")
