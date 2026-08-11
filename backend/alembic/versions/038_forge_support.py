"""038 Atlassian Forge app support

Revision ID: 038_forge_support
Revises: 037_autofix_merge_queue
Create Date: 2026-05-21

No-op migration — Forge installation tracking is stored in the existing
``provider_data`` JSON field (``provider_data["forge_installation_id"]``),
so no new schema columns are required.
"""

from __future__ import annotations

revision = "038_forge_support"
down_revision = "037_autofix_merge_queue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
