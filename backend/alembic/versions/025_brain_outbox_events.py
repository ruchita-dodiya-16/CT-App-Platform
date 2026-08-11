"""Add backend-to-brain outbox ledger.

Revision ID: 025_brain_outbox_events
Revises: 024_add_project_environment
"""

import sqlalchemy as sa

from alembic import op

revision = "025_brain_outbox_events"
down_revision = "024_add_project_environment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brain_outbox_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("org_id", sa.Integer(), nullable=False),
        sa.Column("webhook_event_id", sa.Integer(), nullable=True),
        sa.Column("producer", sa.String(length=100), nullable=False, server_default="backend"),
        sa.Column("schema_version", sa.String(length=50), nullable=False),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=True),
        sa.Column("event_type", sa.String(length=100), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("traceparent", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("delivered_at", sa.DateTime(), nullable=True),
        sa.Column("dead_lettered_at", sa.DateTime(), nullable=True),
        sa.Column("response_status_code", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["webhook_event_id"], ["webhook_events.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_brain_outbox_org_idempotency"),
    )
    op.create_index("ix_brain_outbox_events_org_id", "brain_outbox_events", ["org_id"], unique=False)
    op.create_index("idx_brain_outbox_status_next_attempt", "brain_outbox_events", ["status", "next_attempt_at"])
    op.create_index("idx_brain_outbox_webhook_event", "brain_outbox_events", ["webhook_event_id"])
    op.create_index("idx_brain_outbox_event_id", "brain_outbox_events", ["event_id"])


def downgrade() -> None:
    op.drop_index("idx_brain_outbox_event_id", table_name="brain_outbox_events")
    op.drop_index("idx_brain_outbox_webhook_event", table_name="brain_outbox_events")
    op.drop_index("idx_brain_outbox_status_next_attempt", table_name="brain_outbox_events")
    op.drop_index("ix_brain_outbox_events_org_id", table_name="brain_outbox_events")
    op.drop_table("brain_outbox_events")
