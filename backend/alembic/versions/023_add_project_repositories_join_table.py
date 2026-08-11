"""Add project_repositories many-to-many join table.

Replaces the single ``project_id`` FK on ``org_repositories`` with a proper
join table so that a repository can belong to more than one project without
being silently removed from its previous project.

Migration steps:
  1. Create ``project_repositories`` (project_id PK, repo_id PK).
  2. Copy every non-NULL ``org_repositories.project_id`` row into the join
     table (preserving all existing associations).
  3. Drop the index and FK constraint on ``org_repositories.project_id``.
  4. Drop the ``org_repositories.project_id`` column.

Revision ID: 023_add_project_repositories
Revises: 022_add_password_reset
"""

import sqlalchemy as sa

from alembic import op

revision = "023_add_project_repositories"
down_revision = "022_add_password_reset"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = inspector.get_table_names()

    # 1. Create the join table (skip if already present from a partial run)
    if "project_repositories" not in existing_tables:
        op.create_table(
            "project_repositories",
            sa.Column(
                "project_id",
                sa.Integer(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                primary_key=True,
                nullable=False,
            ),
            sa.Column(
                "repo_id",
                sa.Integer(),
                sa.ForeignKey("org_repositories.id", ondelete="CASCADE"),
                primary_key=True,
                nullable=False,
            ),
        )

    # 2. Migrate existing associations from the old FK column (if it still exists)
    existing_cols = {c["name"] for c in inspector.get_columns("org_repositories")}
    if "project_id" in existing_cols:
        op.execute(
            sa.text(
                """
            INSERT INTO project_repositories (project_id, repo_id)
            SELECT project_id, id
            FROM org_repositories
            WHERE project_id IS NOT NULL
            ON CONFLICT DO NOTHING
            """
            )
        )

    # 3. Drop the old FK index, constraint, and column — guarded so the
    #    migration is safe on databases where these objects were never created
    #    or were already cleaned up.
    if "project_id" in existing_cols:
        # Drop index if present (name may differ across installs)
        op.execute(sa.text("DROP INDEX IF EXISTS ix_org_repositories_project_id"))
        # Drop FK constraint if present
        op.execute(sa.text("ALTER TABLE org_repositories DROP CONSTRAINT IF EXISTS org_repositories_project_id_fkey"))
        # Drop the column itself
        with op.batch_alter_table("org_repositories") as batch_op:
            batch_op.drop_column("project_id")


def downgrade() -> None:
    # 1. Re-add the project_id column with its FK and index
    with op.batch_alter_table("org_repositories") as batch_op:
        batch_op.add_column(sa.Column("project_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "org_repositories_project_id_fkey",
            "projects",
            ["project_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_org_repositories_project_id", ["project_id"])

    # 2. Restore data: for repos in multiple projects take the lowest
    #    project_id (matches pre-migration primary assignment)
    op.execute(
        """
        UPDATE org_repositories r
        SET project_id = (
            SELECT project_id
            FROM project_repositories pr
            WHERE pr.repo_id = r.id
            ORDER BY pr.project_id ASC
            LIMIT 1
        )
        """
    )

    # 3. Drop the join table
    op.drop_table("project_repositories")
