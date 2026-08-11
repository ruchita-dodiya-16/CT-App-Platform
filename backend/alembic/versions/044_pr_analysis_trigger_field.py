"""Add trigger field to pr_analysis_runs

Revision ID: 036_pr_analysis_trigger_field
Revises: 035_perf_indexes
Create Date: 2026-05-26

Adds a `trigger` column to `pr_analysis_runs` to track whether a run was
started manually by a user or automatically after a PR merge.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "044_pr_analysis_trigger_field"
down_revision = "043_org_slack_channels"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pr_analysis_runs",
        sa.Column(
            "trigger",
            sa.String(50),
            nullable=True,
            server_default="manual",
        ),
    )


def downgrade() -> None:
    op.drop_column("pr_analysis_runs", "trigger")
