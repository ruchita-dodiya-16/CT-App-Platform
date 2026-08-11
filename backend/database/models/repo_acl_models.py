"""User-level repository access control rows.

Implements the Repo RBAC table that backs the ``repo_scopes`` JWT claim
described in Phase H of ``brain-sdlc-moat`` and §4.4 of the
``brain-context-contract`` plan.

A single row grants one user (``user_id``) one permission level on one
``OrgRepository`` (``repo_id``). Absence of any row for a (org, user)
pair means *no ACL is configured* — the JWT mint defaults to
``repo_access_mode="all"`` so existing installs keep working.

Owner / admin / manager organisation roles bypass this table entirely
when minting the JWT (they always get ``repo_access_mode="all"``); the
table only applies to base members. Custom roles can additionally
narrow access through ``OrgMemberCustomRole.scope.repo_ids``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base


PERMISSION_LEVELS = ("read", "write", "admin")


class UserRepoACL(Base):
    """One user's permission on one repo within one org.

    Permission semantics (least → most):

    * ``read``  — listing + view-only on Brain change / governance pages.
    * ``write`` — same as ``read`` plus governance writes (policy CRUD,
      verify, override) scoped to the repo.
    * ``admin`` — same as ``write`` plus the ability to grant or revoke
      ``user_repo_acl`` rows for other members.
    """

    __tablename__ = "user_repo_acl"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", "repo_id", name="uq_user_repo_acl"),
        Index("idx_user_repo_acl_user_org", "user_id", "org_id"),
        Index("idx_user_repo_acl_repo", "repo_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    repo_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("org_repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    permission_level: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default="read",
    )
    granted_by: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    granted_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    repository = relationship("OrgRepository", lazy="selectin")

    def __repr__(self) -> str:
        return (
            f"<UserRepoACL(org={self.org_id} user={self.user_id} "
            f"repo={self.repo_id} level={self.permission_level})>"
        )


__all__ = ["UserRepoACL", "PERMISSION_LEVELS"]
