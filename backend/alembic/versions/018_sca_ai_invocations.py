"""SCA AI invocation audit and feedback tables.

Revision ID: 018_sca_ai_invocations
Revises: 017_proj_name_idx
"""

import sqlalchemy as sa

from alembic import op

revision = "018_sca_ai_invocations"
down_revision = "017_proj_name_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sca_ai_invocations",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("run_id", sa.String(64), nullable=True, index=True),
        sa.Column("agent", sa.String(32), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("output_hash", sa.String(64), nullable=False),
        sa.Column("provenance", sa.JSON, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("cost_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("redaction_applied", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sca_ai_invocations_org_created", "sca_ai_invocations", ["org_id", "created_at"])
    op.create_table(
        "sca_ai_feedback",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
        ),
        sa.Column("user_id", sa.Integer, nullable=True),
        sa.Column(
            "invocation_id", sa.BigInteger, sa.ForeignKey("sca_ai_invocations.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("finding_id", sa.String(255), nullable=True),
        sa.Column("rating", sa.String(8), nullable=False),
        sa.Column("comment", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.execute(
        """
        UPDATE org_roles
        SET permissions = permissions::jsonb || '{"sca_intelligence":["use"]}'::jsonb
        WHERE name IN ('owner','admin','manager','developer')
          AND NOT (permissions::jsonb ? 'sca_intelligence')
        """
    )


def downgrade() -> None:
    op.drop_table("sca_ai_feedback")
    op.drop_index("ix_sca_ai_invocations_org_created", table_name="sca_ai_invocations")
    op.drop_table("sca_ai_invocations")
