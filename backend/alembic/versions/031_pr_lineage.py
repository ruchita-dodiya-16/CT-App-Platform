"""Add pr_lineage table for fix/enhancement chain correlation.

The pr_lineage table stores parent-child relationships between PRs,
enabling fix-chain tracking, enhancement correlation, and total feature
cost computation.

Revision ID: 030_pr_lineage
Revises: 029_agent_decision_trail
"""

import sqlalchemy as sa

from alembic import op

revision = "031_pr_lineage"
down_revision = "030_agent_decision_trail"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pr_lineage",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "child_pr_id",
            sa.Integer,
            sa.ForeignKey("pr_analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_pr_id",
            sa.Integer,
            sa.ForeignKey("pr_analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("lineage_type", sa.String(20), nullable=False),
        sa.Column("detection_method", sa.String(20), nullable=False),
        sa.Column("confidence", sa.Numeric(3, 2), nullable=False),
        sa.Column("parent_feature_tag", sa.String(255), nullable=True),
        sa.Column("child_feature_tag", sa.String(255), nullable=True),
        sa.Column("details_json", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )
    op.create_index("ix_pr_lineage_org_id", "pr_lineage", ["org_id"])
    op.create_index("ix_pr_lineage_child_pr_id", "pr_lineage", ["child_pr_id"])
    op.create_index(
        "ix_pr_lineage_parent_pr_id",
        "pr_lineage",
        ["parent_pr_id"],
    )
    op.create_index(
        "ix_pr_lineage_parent_feature_tag",
        "pr_lineage",
        ["parent_feature_tag"],
    )
    op.create_unique_constraint(
        "uq_pr_lineage_child_parent",
        "pr_lineage",
        ["child_pr_id", "parent_pr_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_pr_lineage_child_parent",
        "pr_lineage",
        type_="unique",
    )
    op.drop_index(
        "ix_pr_lineage_parent_feature_tag",
        table_name="pr_lineage",
    )
    op.drop_index(
        "ix_pr_lineage_parent_pr_id",
        table_name="pr_lineage",
    )
    op.drop_index(
        "ix_pr_lineage_child_pr_id",
        table_name="pr_lineage",
    )
    op.drop_index("ix_pr_lineage_org_id", table_name="pr_lineage")
    op.drop_table("pr_lineage")
