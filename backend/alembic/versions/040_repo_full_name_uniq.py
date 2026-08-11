"""Add repo_full_name to pr_analysis_runs unique constraint

Revision ID: 040_repo_full_name_uniq
Revises: 039_encrypt_plugin_tokens
Create Date: 2026-05-26

"""

import sqlalchemy as sa

from alembic import op

revision = "040_repo_full_name_uniq"
down_revision = "039_encrypt_plugin_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # 1. Add repo_full_name column only if it does not already exist.
    #    batch_alter_table defers execution to context exit so try/except inside
    #    it cannot catch DuplicateColumn — use an information_schema check instead.
    existing_cols = [
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name='pr_analysis_runs' AND column_name='repo_full_name'"
            )
        )
    ]
    if not existing_cols:
        op.add_column(
            "pr_analysis_runs",
            sa.Column("repo_full_name", sa.String(length=512), nullable=True),
        )

    # 2. Drop the old uniqueness object — it may be a plain unique index (created
    #    via op.create_index in migration 011) or a real unique constraint added by
    #    a later migration.  Try the constraint path first; fall back to index drop.
    existing_constraints = [
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT conname FROM pg_constraint"
                " WHERE conrelid='pr_analysis_runs'::regclass"
                " AND conname='uq_pr_analysis_runs_project_pr'"
            )
        )
    ]
    if existing_constraints:
        op.drop_constraint("uq_pr_analysis_runs_project_pr", "pr_analysis_runs", type_="unique")
    else:
        # Created as a unique index in migration 011 — drop via DROP INDEX
        existing_indexes = [
            row[0]
            for row in conn.execute(
                sa.text(
                    "SELECT indexname FROM pg_indexes"
                    " WHERE tablename='pr_analysis_runs'"
                    " AND indexname='uq_pr_analysis_runs_project_pr'"
                )
            )
        ]
        if existing_indexes:
            op.drop_index("uq_pr_analysis_runs_project_pr", table_name="pr_analysis_runs")

    # 3. Create the new unique constraint including repo_full_name, only if missing.
    existing_new = [
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT indexname FROM pg_indexes"
                " WHERE tablename='pr_analysis_runs'"
                " AND indexname='uq_pr_analysis_runs_project_repo_pr'"
            )
        )
    ]
    if not existing_new:
        op.create_unique_constraint(
            "uq_pr_analysis_runs_project_repo_pr",
            "pr_analysis_runs",
            ["project_id", "repo_full_name", "pr_number"],
        )


def downgrade() -> None:
    op.drop_constraint(
        "uq_pr_analysis_runs_project_repo_pr",
        "pr_analysis_runs",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_pr_analysis_runs_project_pr",
        "pr_analysis_runs",
        ["project_id", "pr_number"],
    )
