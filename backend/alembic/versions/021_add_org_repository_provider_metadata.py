"""Add provider_metadata column to org_repositories.

Stores provider-specific data such as the GitHub App installation_id that
manages each repository.  This column was referenced in plugin code but
was missing from the schema.

Revision ID: 021_org_repo_provider_metadata
Revises: 020_sync_system_roles
"""

import sqlalchemy as sa

from alembic import op

revision = "021_org_repo_provider_metadata"
down_revision = "020_sync_system_roles"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "org_repositories",
        sa.Column(
            "provider_metadata",
            sa.JSON(),
            nullable=True,
            server_default="{}",
        ),
    )


def downgrade():
    op.drop_column("org_repositories", "provider_metadata")
