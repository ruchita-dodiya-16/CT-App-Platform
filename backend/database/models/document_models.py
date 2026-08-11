"""Organization and project document models."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class OrgDocument(Base):
    """Organization-level document (SOPs, policies, compliance docs)."""

    __tablename__ = "org_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(500))
    original_filename: Mapped[str] = mapped_column(String(500))
    category: Mapped[str] = mapped_column(String(50), default="Other")
    content_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    size: Mapped[int] = mapped_column(default=0)
    storage_path: Mapped[str] = mapped_column(String(1000))
    content_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("idx_org_doc_org_category", "org_id", "category"),
        Index("idx_org_doc_org_processed", "org_id", "processed_at"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "org_id": self.org_id,
            "filename": self.original_filename,
            "category": self.category,
            "content_type": self.content_type,
            "size": self.size,
            "content_hash": self.content_hash,
            "uploaded_by": self.uploaded_by,
            "processed_at": (self.processed_at.isoformat() if self.processed_at else None),
            "is_processed": self.processed_at is not None,
            "created_at": (self.created_at.isoformat() if self.created_at else None),
            "updated_at": (self.updated_at.isoformat() if self.updated_at else None),
        }


class ProjectExternalLink(Base):
    """External document reference for a project (Figma, Notion, etc.)."""

    __tablename__ = "project_external_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(Text)
    doc_type: Mapped[str] = mapped_column(String(50), default="Other")
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("idx_ext_link_project", "project_id"),)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "name": self.name,
            "url": self.url,
            "doc_type": self.doc_type,
            "created_by": self.created_by,
            "created_at": (self.created_at.isoformat() if self.created_at else None),
        }


class WebhookSubscription(Base):
    """Webhook event subscription for a plugin."""

    __tablename__ = "webhook_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    plugin_id: Mapped[str] = mapped_column(String(100))
    event_type: Mapped[str] = mapped_column(String(100))
    target_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    secret: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    __table_args__ = (Index("idx_webhook_sub_org_plugin", "org_id", "plugin_id"),)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "org_id": self.org_id,
            "plugin_id": self.plugin_id,
            "event_type": self.event_type,
            "target_url": self.target_url,
            "is_active": self.is_active,
            "created_by": self.created_by,
            "created_at": (self.created_at.isoformat() if self.created_at else None),
        }
