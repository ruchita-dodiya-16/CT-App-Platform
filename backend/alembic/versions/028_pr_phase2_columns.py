"""Add source_branch + deployment/revert columns to pr_analysis_runs.

Revision ID: 027_pr_phase2_columns
Revises: 026_ai_analytics_enrichment

This migration adds the columns that Phase 2 (Metrics Engine + Pre-PR/Post-PR)
depends on from ``pr_analysis_runs``:

* ``source_branch`` — the feature/fix branch the PR was opened FROM.
  This is the join key for Pre-PR/Post-PR split:
  ``agent_traces.branch_name == pr_analysis_runs.source_branch``.

* ``deployed_at`` / ``deployment_environment`` — set by the deployment
  webhook handler when the PR's commit reaches an environment.
  Used for DORA lead-time (merge -> production) metric.

* ``was_reverted`` / ``reverted_at`` — set by revert-commit detection
  in ``webhook_tasks._handle_commit_push``.  Used for defect/quality
  metrics (revert rate, AI vs human revert comparison).

NOTE: Phase 2 plan originally referred to this as migration ``019``, but
``019_add_sca_result_to_threat_models.py`` already exists in the chain.
The correct revision number for this migration is ``021``.
"""

import sqlalchemy as sa

from alembic import op

revision = "028_pr_phase2_columns"
down_revision = "027_ai_analytics_enrichment"
branch_labels = None
depends_on = None


def _has_column(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(col.get("name") == column_name for col in inspector.get_columns(table_name))


def _has_index(table_name: str, index_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(idx.get("name") == index_name for idx in inspector.get_indexes(table_name))


def upgrade() -> None:
    # source_branch: the feature branch the PR was opened FROM.
    # Populated by the PR-opened webhook handler (webhook_tasks.py).
    if not _has_column("pr_analysis_runs", "source_branch"):
        op.add_column(
            "pr_analysis_runs",
            sa.Column("source_branch", sa.String(255), nullable=True),
        )
    if not _has_index("pr_analysis_runs", "idx_pr_analysis_source_branch"):
        op.create_index(
            "idx_pr_analysis_source_branch",
            "pr_analysis_runs",
            ["source_branch"],
        )

    # Deployment tracking columns
    if not _has_column("pr_analysis_runs", "deployed_at"):
        op.add_column(
            "pr_analysis_runs",
            sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=True),
        )
    if not _has_column("pr_analysis_runs", "deployment_environment"):
        op.add_column(
            "pr_analysis_runs",
            sa.Column("deployment_environment", sa.String(100), nullable=True),
        )

    # Revert tracking columns
    if not _has_column("pr_analysis_runs", "was_reverted"):
        op.add_column(
            "pr_analysis_runs",
            sa.Column("was_reverted", sa.Boolean, nullable=False, server_default="false"),
        )
    if not _has_column("pr_analysis_runs", "reverted_at"):
        op.add_column(
            "pr_analysis_runs",
            sa.Column("reverted_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    if _has_index("pr_analysis_runs", "idx_pr_analysis_source_branch"):
        op.drop_index("idx_pr_analysis_source_branch", table_name="pr_analysis_runs")
    if _has_column("pr_analysis_runs", "reverted_at"):
        op.drop_column("pr_analysis_runs", "reverted_at")
    if _has_column("pr_analysis_runs", "was_reverted"):
        op.drop_column("pr_analysis_runs", "was_reverted")
    if _has_column("pr_analysis_runs", "deployment_environment"):
        op.drop_column("pr_analysis_runs", "deployment_environment")
    if _has_column("pr_analysis_runs", "deployed_at"):
        op.drop_column("pr_analysis_runs", "deployed_at")
    if _has_column("pr_analysis_runs", "source_branch"):
        op.drop_column("pr_analysis_runs", "source_branch")
