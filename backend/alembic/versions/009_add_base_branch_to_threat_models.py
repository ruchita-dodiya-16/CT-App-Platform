"""Add base_branch to threat model baseline tables.

Revision ID: 009_base_branch_threat_models
Revises: 008_org_doc_processed_at
"""

import sqlalchemy as sa

from alembic import op

revision = "009_base_branch_threat_models"
down_revision = "008_org_doc_processed_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "threat_model_baselines",
        sa.Column("base_branch", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "pr_threat_assessments",
        sa.Column("base_branch", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("pr_threat_assessments", "base_branch")
    op.drop_column("threat_model_baselines", "base_branch")
