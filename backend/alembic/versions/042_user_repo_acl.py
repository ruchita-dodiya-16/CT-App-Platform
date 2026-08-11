"""042 user_repo_acl — per-repo ACL rows backing Brain Repo RBAC

Revision ID: 042_user_repo_acl
Revises: 041_verification_advisories
Create Date: 2026-05-27

Adds a single table, ``user_repo_acl``, that scopes Brain repo access
for individual organisation members. Existing rows / users are
unaffected: when no ACL row exists for an (org_id, user_id) pair the
JWT mint sites default to ``repo_access_mode="all"`` so backwards
compatibility is preserved.

The migration is purely additive — no existing column or row is
modified. Downgrade drops the table.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "042_user_repo_acl"
down_revision = "041_verification_advisories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_repo_acl",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "repo_id",
            sa.Integer(),
            sa.ForeignKey("org_repositories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "permission_level",
            sa.String(length=20),
            nullable=False,
            server_default="read",
        ),
        sa.Column(
            "granted_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "granted_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "revoked_at",
            sa.TIMESTAMP(timezone=True),
            nullable=True,
        ),
        sa.UniqueConstraint("org_id", "user_id", "repo_id", name="uq_user_repo_acl"),
    )
    op.create_index(
        "idx_user_repo_acl_user_org",
        "user_repo_acl",
        ["user_id", "org_id"],
    )
    op.create_index(
        "idx_user_repo_acl_repo",
        "user_repo_acl",
        ["repo_id"],
    )
    op.create_index(
        "ix_user_repo_acl_org_id",
        "user_repo_acl",
        ["org_id"],
    )
    op.create_index(
        "ix_user_repo_acl_user_id",
        "user_repo_acl",
        ["user_id"],
    )
    op.create_index(
        "ix_user_repo_acl_repo_id",
        "user_repo_acl",
        ["repo_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_user_repo_acl_repo_id", table_name="user_repo_acl")
    op.drop_index("ix_user_repo_acl_user_id", table_name="user_repo_acl")
    op.drop_index("ix_user_repo_acl_org_id", table_name="user_repo_acl")
    op.drop_index("idx_user_repo_acl_repo", table_name="user_repo_acl")
    op.drop_index("idx_user_repo_acl_user_org", table_name="user_repo_acl")
    op.drop_table("user_repo_acl")
