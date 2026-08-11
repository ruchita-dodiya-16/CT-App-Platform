"""
Integration configuration and webhook event models.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class IntegrationConfig(Base):
    """Per-org integration settings (Slack webhook URL, Jira config, etc.)."""

    __tablename__ = "integration_configs"
    __table_args__ = (
        UniqueConstraint("org_id", "provider", name="uq_integration_org_provider"),
        Index("idx_integration_org_status", "org_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, server_default="disconnected")
    config: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    credentials: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    connected_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    connected_by: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<IntegrationConfig(org={self.org_id}, provider='{self.provider}')>"


class WebhookEvent(Base):
    """Incoming webhook event log."""

    __tablename__ = "webhook_events"
    __table_args__ = (
        Index("idx_webhook_org_source", "org_id", "source"),
        Index("idx_webhook_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    event_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    external_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    metadata_payload: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    raw_payload: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    payload_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, server_default="received")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    def __repr__(self) -> str:
        return f"<WebhookEvent(id={self.id}, source='{self.source}')>"


class BrainOutboxEvent(Base):
    """Durable backend-to-brain delivery ledger."""

    __tablename__ = "brain_outbox_events"
    __table_args__ = (
        UniqueConstraint("org_id", "idempotency_key", name="uq_brain_outbox_org_idempotency"),
        Index("idx_brain_outbox_status_next_attempt", "status", "next_attempt_at"),
        Index("idx_brain_outbox_webhook_event", "webhook_event_id"),
        Index("idx_brain_outbox_event_id", "event_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    webhook_event_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("webhook_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    producer: Mapped[str] = mapped_column(String(100), nullable=False, server_default="backend")
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    event_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    traceparent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, server_default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    dead_lettered_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    response_status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<BrainOutboxEvent(id={self.id}, status='{self.status}', org_id={self.org_id})>"


class NotificationChannel(Base):
    """Notification delivery targets per org."""

    __tablename__ = "notification_channels"
    __table_args__ = (UniqueConstraint("org_id", "channel_type", name="uq_notification_org_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel_type: Mapped[str] = mapped_column(String(50), nullable=False)
    config: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")
    is_active: Mapped[bool] = mapped_column(nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now(), onupdate=func.now())

    def __repr__(self) -> str:
        return f"<NotificationChannel(org={self.org_id}, type='{self.channel_type}')>"
