"""Add autofix_merge_queue table for deferred merge queue.

Revision ID: 037_autofix_merge_queue
Revises: 036_autofix_runs
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "037_autofix_merge_queue"
down_revision = "036_autofix_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "autofix_merge_queue",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_id", sa.String(255), nullable=False),
        sa.Column("repo_full_name", sa.String(512), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("finding_id", sa.String(512), nullable=False, server_default=""),
        sa.Column("merge_method", sa.String(32), nullable=False, server_default="squash"),
        sa.Column("commit_title", sa.String(512), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("merge_sha", sa.String(64), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("detail_json", JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_mq_project_status", "autofix_merge_queue", ["project_id", "status"])
    op.create_index(
        "idx_mq_repo_pr",
        "autofix_merge_queue",
        ["repo_full_name", "pr_number"],
        unique=True,
    )
    op.create_index("idx_mq_run_id", "autofix_merge_queue", ["run_id"])


def downgrade() -> None:
    op.drop_index("idx_mq_run_id", table_name="autofix_merge_queue")
    op.drop_index("idx_mq_repo_pr", table_name="autofix_merge_queue")
    op.drop_index("idx_mq_project_status", table_name="autofix_merge_queue")
    op.drop_table("autofix_merge_queue")
