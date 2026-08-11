"""Add environment identifier to projects table.

Adds a nullable ``environment`` VARCHAR(50) column so each project can be
tagged with a lifecycle stage (development, staging, production, testing, …).
Existing rows default to NULL (no label set).

Revision ID: 024_add_project_environment
Revises: 023_add_project_repositories
"""

import sqlalchemy as sa

from alembic import op

revision = "024_add_project_environment"
down_revision = "023_add_project_repositories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(
            sa.Column(
                "environment",
                sa.String(50),
                nullable=True,
                server_default=None,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_column("environment")
