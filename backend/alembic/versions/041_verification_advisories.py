"""041 verification advisories + overrides + governance config blocking flags

Revision ID: 041_verification_advisories
Revises: 040_repo_full_name_uniq
Create Date: 2026-05-21

Adds two new tables that back the advisory ``verify_agent_action`` workflow:

1. ``verification_advisories``
   One row per Brain advisory verify call. Stores the score, verdict,
   reasons, the GitHub status state we posted, the per-call chain_hash and
   a snapshot of the GovernanceConfig flags at posting time (so the
   override audit trail can answer "was blocking enabled when this fired?").

2. ``verification_overrides``
   Admin override audit trail — references ``verification_advisories.id``
   with ON DELETE CASCADE. Stores the actor, free-form reason, and the
   Brain chain_hash returned by ``fork_emit_governance_verdict(override=true)``.

3. Two new boolean / integer columns on ``governance_configs`` so each org
   can opt into PR blocking with a per-org score threshold:
   ``verification_blocking_enabled`` (default false), and
   ``verification_block_threshold`` (default 50).

The migration is purely additive — no existing column or row is touched.
Down-migration drops the new tables and columns; no data loss for any
non-advisory functionality.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "041_verification_advisories"
down_revision = "040_repo_full_name_uniq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "governance_configs",
        sa.Column(
            "verification_blocking_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "governance_configs",
        sa.Column(
            "verification_block_threshold",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("50"),
        ),
    )

    op.create_table(
        "verification_advisories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("change_id", sa.String(length=255), nullable=False),
        sa.Column(
            "pr_run_id",
            sa.Integer(),
            sa.ForeignKey("pr_analysis_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("agent_id", sa.String(length=255), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column(
            "verdict",
            sa.String(length=20),
            nullable=False,
            server_default="unknown",
        ),
        sa.Column("reasons", sa.JSON(), nullable=True),
        sa.Column("posted_status", sa.String(length=20), nullable=True),
        sa.Column("chain_hash", sa.String(length=128), nullable=True),
        sa.Column(
            "blocking_enabled_at_post",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "block_threshold_at_post",
            sa.Integer(),
            nullable=False,
            server_default="50",
        ),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_verify_advisory_org_created",
        "verification_advisories",
        ["org_id", "created_at"],
    )
    op.create_index(
        "idx_verify_advisory_change",
        "verification_advisories",
        ["change_id"],
    )
    op.create_index(
        "idx_verify_advisory_pr_run",
        "verification_advisories",
        ["pr_run_id"],
    )

    op.create_table(
        "verification_overrides",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "advisory_id",
            sa.Integer(),
            sa.ForeignKey("verification_advisories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "org_id",
            sa.Integer(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("chain_hash", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_verify_override_advisory",
        "verification_overrides",
        ["advisory_id"],
    )
    op.create_index(
        "idx_verify_override_org_created",
        "verification_overrides",
        ["org_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_verify_override_org_created", table_name="verification_overrides")
    op.drop_index("idx_verify_override_advisory", table_name="verification_overrides")
    op.drop_table("verification_overrides")

    op.drop_index("idx_verify_advisory_pr_run", table_name="verification_advisories")
    op.drop_index("idx_verify_advisory_change", table_name="verification_advisories")
    op.drop_index("idx_verify_advisory_org_created", table_name="verification_advisories")
    op.drop_table("verification_advisories")

    op.drop_column("governance_configs", "verification_block_threshold")
    op.drop_column("governance_configs", "verification_blocking_enabled")
