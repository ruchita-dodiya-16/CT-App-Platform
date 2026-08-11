"""Add run_sequence to pr_analysis_runs; allow multiple rows per PR.

Revision ID: 037
Revises: 036
Create Date: 2026-05-26

Changes:
- Add ``run_sequence`` INTEGER column (default 1, NOT NULL)
- Set all existing rows to run_sequence = 1
- Drop old unique constraint uq_pr_analysis_runs_project_pr
- Add new unique constraint uq_pr_analysis_runs_project_pr_seq on
  (project_id, pr_number, run_sequence)
"""

import sqlalchemy as sa

from alembic import op

revision = "045_pr_analysis_run_sequence"
down_revision = "044_pr_analysis_trigger_field"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Add the column (nullable first so existing rows don't fail)
    op.add_column(
        "pr_analysis_runs",
        sa.Column("run_sequence", sa.Integer(), nullable=True),
    )
    # 2. Backfill: every existing row is the first (and only) run
    op.execute("UPDATE pr_analysis_runs SET run_sequence = 1 WHERE run_sequence IS NULL")
    # 3. Make it NOT NULL now that it's populated
    op.alter_column("pr_analysis_runs", "run_sequence", nullable=False, server_default="1")
    # 4. Drop the old per-(project,pr) unique index.
    # NOTE: this was created as a CREATE UNIQUE INDEX (not ADD CONSTRAINT), so
    # it must be dropped with DROP INDEX rather than DROP CONSTRAINT.
    # op.drop_constraint would silently fail here; use execute() instead.
    op.execute("DROP INDEX IF EXISTS uq_pr_analysis_runs_project_pr")
    # 5. Add the new per-(project,pr,sequence) unique constraint
    op.create_unique_constraint(
        "uq_pr_analysis_runs_project_pr_seq",
        "pr_analysis_runs",
        ["project_id", "pr_number", "run_sequence"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_pr_analysis_runs_project_pr_seq", "pr_analysis_runs", type_="unique")
    # Restore the old single-row-per-PR unique index.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_pr_analysis_runs_project_pr ON pr_analysis_runs (project_id, pr_number)"
    )
    op.drop_column("pr_analysis_runs", "run_sequence")
