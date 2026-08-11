"""
IDE session and setup token models.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base


class IdeSession(Base):
    """Tracks active IDE extension connections."""

    __tablename__ = "ide_sessions"
    __table_args__ = (
        Index("idx_ide_session_org_status", "org_id", "status"),
        Index("idx_ide_session_user", "user_id", "ide_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    org_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    ide_type: Mapped[str] = mapped_column(String(50), nullable=False, server_default="cursor")
    extension_version: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    last_heartbeat: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    last_active_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    disconnected_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    def __repr__(self) -> str:
        return f"<IdeSession(user={self.user_id}, ide={self.ide_type})>"


class IdeSetupToken(Base):
    """Short-lived nonce-to-JWT mapping for browser-to-extension OAuth handoff."""

    __tablename__ = "ide_setup_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    nonce: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    jwt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    consumed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())

    def __repr__(self) -> str:
        return f"<IdeSetupToken(nonce={self.nonce[:8]}...)>"
