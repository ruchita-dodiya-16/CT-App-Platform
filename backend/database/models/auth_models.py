"""
Authentication database models — OAuth provider accounts linked to users.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base


class AuthAccount(Base):
    """
    Provider-specific authentication accounts linked to users.

    Stores OAuth tokens and provider-specific data. Tokens are encrypted
    before storage via TokenService.
    """

    __tablename__ = "auth_accounts"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_user_provider"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    provider_user_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    refresh_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    token_expires_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    scopes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    provider_data: Mapped[dict] = mapped_column(JSON, nullable=True, server_default="{}")

    last_sync: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    user: Mapped["User"] = relationship("User", back_populates="auth_accounts", lazy="selectin")

    def __repr__(self) -> str:
        return f"<AuthAccount(id={self.id}, provider='{self.provider}')>"
