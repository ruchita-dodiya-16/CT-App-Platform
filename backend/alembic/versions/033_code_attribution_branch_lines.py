"""032 code attribution branch and line count columns

Revision ID: 032_code_attr_branch_lines
Revises: 031_dashboard_preferences
Create Date: 2026-05-12

Adds branch_name, ai_line_count, total_line_count to code_attributions.
These columns support Phase 3 defect correlation and trace correlation queries.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "033_code_attr_branch_lines"
down_revision = "032_dashboard_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "code_attributions",
        sa.Column("branch_name", sa.String(500), nullable=True),
    )
    op.add_column(
        "code_attributions",
        sa.Column("ai_line_count", sa.Integer(), nullable=True, server_default="0"),
    )
    op.add_column(
        "code_attributions",
        sa.Column("total_line_count", sa.Integer(), nullable=True, server_default="0"),
    )
    op.create_index(
        "idx_code_attr_branch",
        "code_attributions",
        ["branch_name"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_code_attr_branch", table_name="code_attributions")
    op.drop_column("code_attributions", "total_line_count")
    op.drop_column("code_attributions", "ai_line_count")
    op.drop_column("code_attributions", "branch_name")
