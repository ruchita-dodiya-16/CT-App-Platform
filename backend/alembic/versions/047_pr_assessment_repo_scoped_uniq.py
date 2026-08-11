"""Scope pending PR assessments by repo_full_name.

Revision ID: 047_pr_assessment_repo_uniq
Revises: 046_pr_analysis_repo_scoped_uniq
Create Date: 2026-06-10

Projects can link multiple repositories, and each repository can have a PR with
the same number. The old pending-assessment uniqueness only used
``(project_id, pr_number)``, so the second repo's PR #1 failed at persistence.
"""

from alembic import op


revision = "047_pr_assessment_repo_uniq"
down_revision = "046_pr_analysis_repo_scoped_uniq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE pr_threat_assessments SET repo_full_name = '' WHERE repo_full_name IS NULL")
    op.execute("DROP INDEX IF EXISTS idx_pr_assessment_project_pr")
    op.create_index(
        "idx_pr_assessment_project_pr",
        "pr_threat_assessments",
        ["project_id", "repo_full_name", "pr_number"],
    )
    op.execute("DROP INDEX IF EXISTS uq_pr_threat_assessments_pending")
    op.execute(
        """
        CREATE UNIQUE INDEX uq_pr_threat_assessments_pending
        ON pr_threat_assessments (project_id, repo_full_name, pr_number)
        WHERE status = 'pending'
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_pr_threat_assessments_pending")
    op.execute(
        """
        CREATE UNIQUE INDEX uq_pr_threat_assessments_pending
        ON pr_threat_assessments (project_id, pr_number)
        WHERE status = 'pending'
        """
    )
    op.execute("DROP INDEX IF EXISTS idx_pr_assessment_project_pr")
    op.create_index(
        "idx_pr_assessment_project_pr",
        "pr_threat_assessments",
        ["project_id", "pr_number"],
    )
