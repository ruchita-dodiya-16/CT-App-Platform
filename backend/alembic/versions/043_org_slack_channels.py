"""043 org_slack_channels — per-org Slack channel allow/deny list (plan §4.6).

Revision ID: 043_org_slack_channels
Revises: 042_user_repo_acl
Create Date: 2026-05-27

Backs the Slack ingestion ACL: a row marks a channel as either
``include`` (only listed channels are ingested) or ``exclude``
(every channel except the listed ones is ingested). The plugin
falls back to "allow all" when no rows exist for an org.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "043_org_slack_channels"
down_revision = "042_user_repo_acl"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "org_slack_channels",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("channel_id", sa.String(length=64), nullable=False),
        sa.Column("channel_name", sa.String(length=255), nullable=True),
        sa.Column(
            "mode",
            sa.String(length=16),
            nullable=False,
            server_default="include",
        ),
        sa.Column(
            "added_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "added_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("org_id", "channel_id", name="uq_org_slack_channels"),
    )
    op.create_index(
        "ix_org_slack_channels_org_id",
        "org_slack_channels",
        ["org_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_org_slack_channels_org_id", table_name="org_slack_channels")
    op.drop_table("org_slack_channels")
