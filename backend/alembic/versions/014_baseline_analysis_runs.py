"""Baseline analysis runs tracking table.

Revision ID: 014_baseline_analysis_runs
Revises: 013_add_content_hash_to_documents

Adds:
- ``baseline_analysis_runs`` table: append-only record of every baseline
  analysis execution, capturing status, timing, branch context, and a
  compact severity summary for the project Runs tab.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "014_baseline_analysis_runs"
down_revision = "013_add_content_hash_to_document"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "baseline_analysis_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer,
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", sa.String(255), nullable=True),
        sa.Column(
            "status",
            sa.String(50),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "baseline_id",
            sa.Integer,
            sa.ForeignKey("threat_model_baselines.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("repo_full_name", sa.String(512), nullable=True),
        sa.Column("base_branch", sa.String(255), nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
        sa.Column("summary_json", JSONB, nullable=True),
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

    op.create_index(
        "idx_baseline_runs_project_status",
        "baseline_analysis_runs",
        ["project_id", "status"],
    )
    op.create_index(
        "idx_baseline_runs_project_created",
        "baseline_analysis_runs",
        ["project_id", "created_at"],
    )
    op.create_index(
        "idx_baseline_runs_job_id",
        "baseline_analysis_runs",
        ["job_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_baseline_runs_job_id", table_name="baseline_analysis_runs")
    op.drop_index("idx_baseline_runs_project_created", table_name="baseline_analysis_runs")
    op.drop_index("idx_baseline_runs_project_status", table_name="baseline_analysis_runs")
    op.drop_table("baseline_analysis_runs")
