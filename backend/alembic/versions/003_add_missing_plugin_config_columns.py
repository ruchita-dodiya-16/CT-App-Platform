"""Add missing columns to plugin_configs and ide_sessions.

plugin_configs: integration_identifier, access_token, refresh_token,
token_scope, disconnected_at, provider_data, created_at, updated_at.

ide_sessions: disconnected_at — records when a user explicitly logged
out of the extension so the dashboard can show "last active" time.

Revision ID: 003_plugin_and_session_cols
Revises: 002_add_projects_and_restructure
"""

import sqlalchemy as sa

from alembic import op

revision = "003_plugin_and_session_cols"
down_revision = "002_add_projects_and_restructure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── plugin_configs — missing columns ───────────────────────────────
    op.add_column(
        "plugin_configs",
        sa.Column("integration_identifier", sa.String(500), nullable=True),
    )
    op.add_column(
        "plugin_configs",
        sa.Column("access_token", sa.Text, nullable=True),
    )
    op.add_column(
        "plugin_configs",
        sa.Column("refresh_token", sa.Text, nullable=True),
    )
    op.add_column(
        "plugin_configs",
        sa.Column("token_scope", sa.String(500), nullable=True),
    )
    op.add_column(
        "plugin_configs",
        sa.Column("disconnected_at", sa.DateTime, nullable=True),
    )
    op.add_column(
        "plugin_configs",
        sa.Column("provider_data", sa.JSON, nullable=True),
    )
    op.add_column(
        "plugin_configs",
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column(
        "plugin_configs",
        sa.Column(
            "updated_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    # ── ide_sessions — activity tracking + disconnect timestamp ──────
    op.add_column(
        "ide_sessions",
        sa.Column("last_active_at", sa.DateTime, nullable=True),
    )
    op.add_column(
        "ide_sessions",
        sa.Column("disconnected_at", sa.DateTime, nullable=True),
    )
    # Backfill last_active_at from existing last_heartbeat values
    op.execute(
        "UPDATE ide_sessions SET last_active_at = last_heartbeat "
        "WHERE last_active_at IS NULL AND last_heartbeat IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("ide_sessions", "disconnected_at")
    op.drop_column("ide_sessions", "last_active_at")
    op.drop_column("plugin_configs", "updated_at")
    op.drop_column("plugin_configs", "created_at")
    op.drop_column("plugin_configs", "provider_data")
    op.drop_column("plugin_configs", "disconnected_at")
    op.drop_column("plugin_configs", "token_scope")
    op.drop_column("plugin_configs", "refresh_token")
    op.drop_column("plugin_configs", "access_token")
    op.drop_column("plugin_configs", "integration_identifier")
