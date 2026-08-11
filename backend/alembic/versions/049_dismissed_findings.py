"""Add dismissed_findings table for false-positive memory.

Stores canonical_id and content fingerprints of findings dismissed by the
Verification Engine or by users. Subsequent analysis runs filter against this
table before reaching the Verification Engine.

Revision ID: 049_dismissed_findings
Revises: 048_llm_call_audit_logs
"""

import sqlalchemy as sa

from alembic import op

revision = "049_dismissed_findings"
down_revision = "048_llm_call_audit_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dismissed_findings",
        sa.Column("id", sa.Integer(), nullable=False, autoincrement=True),
        sa.Column("project_id", sa.Integer(), nullable=False),
        # Canonical ID: repo:file:line:category hash from deterministic_postprocess
        sa.Column("canonical_id", sa.String(length=128), nullable=False),
        # Content fingerprint: hash of (file_path, category, description_prefix)
        # Survives line-number drift from minor refactors
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        # "verification_rejected" | "user_dismissed" | "false_positive"
        sa.Column(
            "reason",
            sa.String(length=50),
            nullable=False,
            server_default="verification_rejected",
        ),
        # Optional human-readable explanation
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "dismissed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        # "system" for pipeline; user_id string for manual dismissals
        sa.Column(
            "dismissed_by",
            sa.String(length=255),
            nullable=False,
            server_default="system",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            ondelete="CASCADE",
        ),
    )

    op.create_index(
        "idx_dismissed_project",
        "dismissed_findings",
        ["project_id"],
    )
    op.create_index(
        "idx_dismissed_canonical",
        "dismissed_findings",
        ["project_id", "canonical_id"],
    )
    op.create_index(
        "idx_dismissed_fingerprint",
        "dismissed_findings",
        ["project_id", "fingerprint"],
    )


def downgrade() -> None:
    op.drop_index("idx_dismissed_fingerprint", table_name="dismissed_findings")
    op.drop_index("idx_dismissed_canonical", table_name="dismissed_findings")
    op.drop_index("idx_dismissed_project", table_name="dismissed_findings")
    op.drop_table("dismissed_findings")
