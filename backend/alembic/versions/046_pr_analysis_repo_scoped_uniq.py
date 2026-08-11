"""Scope pr_analysis_runs uniqueness by repo_full_name.

Revision ID: 046_pr_analysis_repo_scoped_uniq
Revises: 045_pr_analysis_run_sequence
Create Date: 2026-06-05

Background:
    Migration 045 created ``uq_pr_analysis_runs_project_pr_seq`` on
    ``(project_id, pr_number, run_sequence)`` — it omitted ``repo_full_name``.
    A project can link multiple repos, and two repos can legitimately have a
    PR with the SAME number. Under the old constraint the second repo's run
    could not be inserted (IntegrityError) and lookups conflated the two PRs.

Changes:
    - Drop the constraint ``uq_pr_analysis_runs_project_pr_seq``
      (project_id, pr_number, run_sequence).
    - Recreate it including ``repo_full_name`` so each repo's PR gets its own
      run rows. This matches the ORM model declaration.
"""

from alembic import op

revision = "046_pr_analysis_repo_scoped_uniq"
down_revision = "045_pr_analysis_run_sequence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Normalize any NULL repo_full_name to '' so it participates in the unique
    # constraint deterministically (the column is NOT NULL with server_default
    # '' in the model, but legacy rows may predate that).
    op.execute("UPDATE pr_analysis_runs SET repo_full_name = '' WHERE repo_full_name IS NULL")

    # The 045 constraint may exist either as a unique constraint or a unique
    # index depending on the backend; drop defensively.
    op.execute("ALTER TABLE pr_analysis_runs DROP CONSTRAINT IF EXISTS uq_pr_analysis_runs_project_pr_seq")
    op.execute("DROP INDEX IF EXISTS uq_pr_analysis_runs_project_pr_seq")

    op.create_unique_constraint(
        "uq_pr_analysis_runs_project_pr_seq",
        "pr_analysis_runs",
        ["project_id", "repo_full_name", "pr_number", "run_sequence"],
    )


def downgrade() -> None:
    op.execute("ALTER TABLE pr_analysis_runs DROP CONSTRAINT IF EXISTS uq_pr_analysis_runs_project_pr_seq")
    op.execute("DROP INDEX IF EXISTS uq_pr_analysis_runs_project_pr_seq")
    op.create_unique_constraint(
        "uq_pr_analysis_runs_project_pr_seq",
        "pr_analysis_runs",
        ["project_id", "pr_number", "run_sequence"],
    )
