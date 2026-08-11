"""Add persisted SCA result payloads to Project Analysis models.

Revision ID: 019_sca_result_json
Revises: 018_sca_ai_invocations
"""

import sqlalchemy as sa

from alembic import op

revision = "019_sca_result_json"
down_revision = "018_sca_ai_invocations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "threat_model_baselines",
        sa.Column("sca_result_json", sa.JSON(), nullable=True),
    )
    op.add_column(
        "pr_threat_assessments",
        sa.Column("sca_result_json", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("pr_threat_assessments", "sca_result_json")
    op.drop_column("threat_model_baselines", "sca_result_json")
