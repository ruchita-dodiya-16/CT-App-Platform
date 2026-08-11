"""Add partial unique index on (org_id, lower(name)) for non-archived projects.

Revision ID: 016_unique_project_name_per_org
Revises: 015_daily_reports
Create Date: 2026-04-29
"""

import sqlalchemy as sa

from alembic import op

revision = "016_unique_project_name_per_org"
down_revision = "015_daily_reports"
branch_labels = None
depends_on = None


def upgrade():
    # Rename duplicate project names within the same org (among non-archived
    # projects) so the unique index can be created without conflicts.
    # The oldest project (by created_at, then id) keeps its original name;
    # duplicates get " (<id>)" appended, e.g. "My Project (42)".
    op.execute(
        """
        WITH ranked AS (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY org_id, lower(name)
                       ORDER BY created_at, id
                   ) AS rn
            FROM projects
            WHERE status != 'archived'
        )
        UPDATE projects
        SET name       = projects.name || ' (' || ranked.id::text || ')',
            updated_at = now()
        FROM ranked
        WHERE projects.id = ranked.id
          AND ranked.rn > 1
        """
    )

    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_project_org_name
        ON projects (org_id, lower(name))
        WHERE status != 'archived'
        """
    )


def downgrade():
    op.execute("DROP INDEX IF EXISTS uq_project_org_name")
