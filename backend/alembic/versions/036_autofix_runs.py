"""AutoFix standalone runs and audit trail tables.

Revision ID: 036_autofix_runs
Revises: 035_perf_indexes
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "036_autofix_runs"
down_revision = "035_perf_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "autofix_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer,
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", sa.String(255), nullable=False, unique=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="pending"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_json", JSONB, nullable=True),
        sa.Column("error_message", sa.Text, nullable=True),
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
    op.create_index("idx_autofix_runs_project_status", "autofix_runs", ["project_id", "status"])
    op.create_index("idx_autofix_runs_job_id", "autofix_runs", ["job_id"])

    op.create_table(
        "autofix_audit",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer,
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_id", sa.String(255), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("pr_number", sa.Integer, nullable=True),
        sa.Column("sha", sa.String(64), nullable=True),
        sa.Column("revert_sha", sa.String(64), nullable=True),
        sa.Column("actor", sa.String(255), nullable=True),
        sa.Column("detail_json", JSONB, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_autofix_audit_project_run", "autofix_audit", ["project_id", "run_id"])


def downgrade() -> None:
    op.drop_index("idx_autofix_audit_project_run", table_name="autofix_audit")
    op.drop_table("autofix_audit")
    op.drop_index("idx_autofix_runs_job_id", table_name="autofix_runs")
    op.drop_index("idx_autofix_runs_project_status", table_name="autofix_runs")
    op.drop_table("autofix_runs")
