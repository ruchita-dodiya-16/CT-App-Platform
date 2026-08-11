"""Production hardening: unique indexes for deduplication + FK fixes.

Revision ID: 010_production_hardening
Revises: 009_base_branch_threat_models

Adds:
- Btree index on webhook_events(org_id, payload_hash, created_at) to accelerate
  the 1-hour dedup query in plugins.py. (PostgreSQL forbids NOW() in partial-index
  predicates, so rolling-window uniqueness cannot be enforced at the DB layer.)
- Partial unique index on pr_threat_assessments(project_id, pr_number) WHERE
  status = 'pending' to prevent duplicate concurrent assessments.
"""

import sqlalchemy as sa

from alembic import op

revision = "010_production_hardening"
down_revision = "009_base_branch_threat_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Speed up webhook dedup (org_id + payload_hash + created_at range).
    # Uniqueness within the 1-hour window is enforced in application code; a partial
    # unique index using NOW() in the predicate is invalid in PostgreSQL (volatile).
    op.create_index(
        "ix_webhook_events_org_hash_created",
        "webhook_events",
        ["org_id", "payload_hash", "created_at"],
        unique=False,
    )

    # Prevent two concurrent pending assessments for the same PR.
    op.create_index(
        "uq_pr_threat_assessments_pending",
        "pr_threat_assessments",
        ["project_id", "pr_number"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("uq_pr_threat_assessments_pending", table_name="pr_threat_assessments")
    op.drop_index("ix_webhook_events_org_hash_created", table_name="webhook_events")
