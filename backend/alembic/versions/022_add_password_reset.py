"""Add must_change_password to users table.

Adds a boolean flag so that admin-provisioned / admin-reset passwords can be
marked as requiring a change on next login.  The password-reset token is stored
transiently in the existing profile_data JSON column rather than as dedicated
columns — no additional columns are needed for that flow.

Revision ID: 022_add_password_reset
Revises: 021_org_repo_provider_metadata
"""

import sqlalchemy as sa

from alembic import op

revision = "022_add_password_reset"
down_revision = "021_org_repo_provider_metadata"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )


def downgrade():
    op.drop_column("users", "must_change_password")
