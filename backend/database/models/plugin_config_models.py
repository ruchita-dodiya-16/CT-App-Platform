"""Plugin configuration model — the single source of truth for all integrations."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class PluginConfig(Base):
    """Per-org plugin connection, credential, and identity state.

    Every integration (GitHub, Slack, Jira, Azure DevOps, Cursor, …) stores
    its connection details here.  The ``integration_identifier`` holds the
    provider-side identity (e.g. GitHub login, Slack workspace ID, ADO
    display-name) so the frontend can show *who* is connected.
    ``access_token`` stores the raw token/PAT/bot-token used for API calls
    (encrypted at rest via Fernet when ``credentials`` was used previously;
    new code should prefer ``access_token``).
    """

    __tablename__ = "plugin_configs"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    plugin_id: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(50), default="disconnected")
    config: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    # Provider-side identity (login, workspace name, display name, …)
    integration_identifier: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Raw access token / PAT / bot token for the provider
    access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    refresh_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    token_scope: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # Legacy encrypted credential blob (kept for backward compat)
    credentials: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)

    connected_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    connected_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    disconnected_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    credential_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    credential_status: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, default="unknown")
    credential_expires_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    credential_last_validated: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    credential_error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # Provider-specific metadata (e.g. GitHub user ID, Slack team info)
    provider_data: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("org_id", "plugin_id", name="uq_plugin_org"),
        Index("idx_plugin_org_status", "org_id", "status"),
        Index("idx_plugin_category", "org_id", "category"),
    )

    def __repr__(self) -> str:
        return f"<PluginConfig(org={self.org_id}, plugin='{self.plugin_id}', status='{self.status}')>"
