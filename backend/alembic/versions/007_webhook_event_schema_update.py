"""Add category, external_id, metadata_payload, raw_payload to webhook_events.

Revision ID: 007_webhook_event_schema_update
Revises: 006_add_threat_model_versioning
"""

import sqlalchemy as sa

from alembic import op

revision = "007_webhook_event_schema_update"
down_revision = "006_add_threat_model_versioning"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add missing columns to webhook_events
    op.add_column("webhook_events", sa.Column("category", sa.String(50), nullable=True))
    op.add_column("webhook_events", sa.Column("external_id", sa.String(255), nullable=True))
    op.add_column("webhook_events", sa.Column("metadata_payload", sa.JSON, nullable=True))
    op.add_column("webhook_events", sa.Column("raw_payload", sa.JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("webhook_events", "raw_payload")
    op.drop_column("webhook_events", "metadata_payload")
    op.drop_column("webhook_events", "external_id")
    op.drop_column("webhook_events", "category")
