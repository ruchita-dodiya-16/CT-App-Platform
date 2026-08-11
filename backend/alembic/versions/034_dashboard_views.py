"""033 dashboard views

Revision ID: 033_dashboard_views
Revises: 032_code_attribution_branch_lines
Create Date: 2026-05-15

Adds ``dashboard_views`` table for dynamic, user/admin-defined view category
tabs. Replaces the hardcoded EM/VP/CISO persona system with fully configurable
org-scoped and personal dashboard views.

Each view:
- Has a label, icon, scope (org | personal), and sort_order
- Optionally seeds from a system template (engineering | management | security)
- Has visibility_json to restrict which org roles can see it
- Is linked to dashboard_preferences via dashboard_key = 'view_{id}'
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "034_dashboard_views"
down_revision = "033_code_attr_branch_lines"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_views",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # NULL for org-scoped views; set for personal views
        sa.Column(
            "owner_user_id",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        # URL-safe slug, unique within (org_id, owner_user_id)
        sa.Column("slug", sa.String(100), nullable=False),
        # Display label (e.g., "Engineering", "DevOps", "My Sprint View")
        sa.Column("label", sa.String(100), nullable=False),
        # Lucide icon name (optional)
        sa.Column("icon", sa.String(30), nullable=True),
        # 'org' | 'personal'
        sa.Column("scope", sa.String(20), nullable=False, server_default="org"),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default="0"),
        # system template used to seed initial layout
        # 'engineering' | 'management' | 'security' | NULL
        sa.Column("template_key", sa.String(20), nullable=True),
        # for org tabs: {"roles": ["owner","admin"], "member_ids": []}
        sa.Column("visibility_json", sa.JSON, nullable=True),
        sa.Column(
            "created_by",
            sa.Integer,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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

    op.create_index("ix_dashboard_views_org_id", "dashboard_views", ["org_id"])
    op.create_index(
        "ix_dashboard_views_org_scope",
        "dashboard_views",
        ["org_id", "scope"],
    )
    op.create_index(
        "ix_dashboard_views_owner",
        "dashboard_views",
        ["owner_user_id"],
    )
    # Unique slug per (org, owner) — allows same slug for different users' personal views
    op.create_unique_constraint(
        "uq_dashboard_views_slug",
        "dashboard_views",
        ["org_id", "owner_user_id", "slug"],
    )

    # Extend dashboard_key column length to support 'view_{id}' format
    op.alter_column(
        "dashboard_preferences",
        "dashboard_key",
        type_=sa.String(100),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.drop_constraint("uq_dashboard_views_slug", "dashboard_views", type_="unique")
    op.drop_index("ix_dashboard_views_owner", table_name="dashboard_views")
    op.drop_index("ix_dashboard_views_org_scope", table_name="dashboard_views")
    op.drop_index("ix_dashboard_views_org_id", table_name="dashboard_views")
    op.drop_table("dashboard_views")
    op.alter_column(
        "dashboard_preferences",
        "dashboard_key",
        type_=sa.String(50),
        existing_nullable=False,
    )
