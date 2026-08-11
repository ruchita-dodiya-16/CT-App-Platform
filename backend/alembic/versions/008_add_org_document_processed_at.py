"""Add processed_at to org_documents.

Revision ID: 008_org_doc_processed_at
Revises: 007_webhook_event_schema_update
"""

import sqlalchemy as sa

from alembic import op

revision = "008_org_doc_processed_at"
down_revision = "007_webhook_event_schema_update"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "org_documents",
        sa.Column("processed_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "idx_org_doc_org_processed",
        "org_documents",
        ["org_id", "processed_at"],
    )


def downgrade() -> None:
    op.drop_index("idx_org_doc_org_processed", table_name="org_documents")
    op.drop_column("org_documents", "processed_at")
