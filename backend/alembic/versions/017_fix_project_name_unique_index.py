"""Fix project name unique index to only apply to active projects.

Previously the index excluded 'archived' but still blocked 'draft' and 'deleted'
projects from sharing a name with active ones. With the addition of draft project
creation and soft-delete ('deleted' status), the index must be narrowed to only
enforce uniqueness among 'active' projects.

Revision ID: 017_fix_project_name_unique_index
Revises: 016_unique_project_name_per_org
Create Date: 2026-04-30
"""

from alembic import op

revision = "017_proj_name_idx"
down_revision = "016_unique_project_name_per_org"
branch_labels = None
depends_on = None


def upgrade():
    # Drop the old partial index that excluded only 'archived'
    op.execute("DROP INDEX IF EXISTS uq_project_org_name")

    # Rename any active projects that share a case-insensitive name within
    # the same org before applying the narrower unique index.  Migration 016
    # already handled the broader non-archived scope, but a project's status
    # may have changed to 'active' since then, creating new collisions.
    # The oldest project keeps its original name; duplicates get " (<id>)".
    op.execute(
        """
        WITH ranked AS (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY org_id, lower(name)
                       ORDER BY created_at, id
                   ) AS rn
            FROM projects
            WHERE status = 'active'
        )
        UPDATE projects
        SET name       = projects.name || ' (' || ranked.id::text || ')',
            updated_at = now()
        FROM ranked
        WHERE projects.id = ranked.id
          AND ranked.rn > 1
        """
    )

    # Create a new partial index that only applies to active projects
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_project_org_name_active
        ON projects (org_id, lower(name))
        WHERE status = 'active'
        """
    )


def downgrade():
    op.execute("DROP INDEX IF EXISTS uq_project_org_name_active")
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_project_org_name
        ON projects (org_id, lower(name))
        WHERE status != 'archived'
        """
    )
