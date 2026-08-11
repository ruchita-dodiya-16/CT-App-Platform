"""Per-org Slack channel allow/deny list (plan §4.6).

Each row represents either an *included* (``mode='include'``) or
*excluded* (``mode='exclude'``) Slack channel for a given org.

Resolution semantics (matches :pyfunc:`OrgSlackChannelService.is_allowed`):

* No rows for org → all channels allowed (back-compat default).
* One or more ``include`` rows → only those channels allowed.
* One or more ``exclude`` rows → all channels allowed *except* those.
* Both shapes present → ``include`` wins (most-restrictive default).
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from database.models.base import Base

CHANNEL_MODES = ("include", "exclude")


class OrgSlackChannel(Base):
    """A single channel-scoped Slack ingestion ACL row."""

    __tablename__ = "org_slack_channels"
    __table_args__ = (UniqueConstraint("org_id", "channel_id", name="uq_org_slack_channels"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel_id: Mapped[str] = mapped_column(String(64), nullable=False)
    channel_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, server_default="include")
    added_by: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    added_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<OrgSlackChannel(org={self.org_id} channel={self.channel_id} mode={self.mode})>"


__all__ = ["OrgSlackChannel", "CHANNEL_MODES"]
