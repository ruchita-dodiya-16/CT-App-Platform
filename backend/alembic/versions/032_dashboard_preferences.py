"""031 dashboard preferences

Revision ID: 031_dashboard_preferences
Revises: 030_pr_lineage
Create Date: 2026-05-12

Adds ``dashboard_preferences`` table for per-user, per-dashboard layout
persistence (widget positions, widget configs, widget groups, persona).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "032_dashboard_preferences"
down_revision = "031_pr_lineage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_preferences",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dashboard_key",
            sa.String(50),
            nullable=False,
            server_default="engineering_metrics",
        ),
        # react-grid-layout compatible position array
        sa.Column("layout_json", sa.JSON, nullable=False, server_default="[]"),
        # widget config list: id, type, title, size, settings, groupId
        sa.Column("widgets_json", sa.JSON, nullable=False, server_default="[]"),
        # user-defined widget groups: id, title, order, collapsed
        sa.Column("groups_json", sa.JSON, nullable=True),
        # em | vp | ciso | custom
        sa.Column("persona", sa.String(20), nullable=True),
        sa.Column("is_default", sa.Boolean, server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
            nullable=False,
        ),
    )

    op.create_index(
        "ix_dashboard_pref_user_org",
        "dashboard_preferences",
        ["user_id", "org_id"],
    )
    op.create_index(
        "ix_dashboard_pref_org",
        "dashboard_preferences",
        ["org_id"],
    )
    op.create_unique_constraint(
        "uq_dashboard_pref_user_key",
        "dashboard_preferences",
        ["user_id", "org_id", "dashboard_key"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_dashboard_pref_user_key", "dashboard_preferences", type_="unique")
    op.drop_index("ix_dashboard_pref_user_org", table_name="dashboard_preferences")
    op.drop_index("ix_dashboard_pref_org", table_name="dashboard_preferences")
    op.drop_table("dashboard_preferences")
