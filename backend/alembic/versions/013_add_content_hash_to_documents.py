"""Add content_hash (SHA-256) column to org_documents for duplicate detection.

Revision ID: 013_add_content_hash_to_documents
Revises: 012_plugin_credential_enhancements
"""

import sqlalchemy as sa

from alembic import op

revision = "013_add_content_hash_to_document"
down_revision = "012_plugin_credential_enhance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "org_documents",
        sa.Column("content_hash", sa.String(64), nullable=True),
    )
    op.create_index(
        "idx_org_doc_content_hash",
        "org_documents",
        ["org_id", "content_hash"],
    )


def downgrade() -> None:
    op.drop_index("idx_org_doc_content_hash", table_name="org_documents")
    op.drop_column("org_documents", "content_hash")
