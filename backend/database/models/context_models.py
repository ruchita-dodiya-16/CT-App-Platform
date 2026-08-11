"""
Context event models — placeholder tables for the Contextual Intelligence team.

These will be populated by the unified event bus and enrichment pipeline.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class ContextEvent(Base):
    """Normalized security events from the unified event bus."""

    __tablename__ = "context_events"
    __table_args__ = (
        Index("idx_context_event_org_type", "org_id", "event_type"),
        Index("idx_context_event_created", "org_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    platform: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    actor_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=True)
    event_metadata: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    def __repr__(self) -> str:
        return f"<ContextEvent(id={self.id}, type='{self.event_type}')>"


class ContextEnrichment(Base):
    """Enrichment results attached to context events."""

    __tablename__ = "context_enrichments"
    __table_args__ = (Index("idx_enrichment_event", "event_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("context_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    enrichment_type: Mapped[str] = mapped_column(String(100), nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(nullable=True)

    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    def __repr__(self) -> str:
        return f"<ContextEnrichment(id={self.id}, type='{self.enrichment_type}')>"
