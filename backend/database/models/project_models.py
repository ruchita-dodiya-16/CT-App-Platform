"""Project model — one project contains many repositories."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.base import Base

if TYPE_CHECKING:
    from database.models.organization_models import OrgRepository

# Association table for the many-to-many between Project and OrgRepository.
# A repository may belong to more than one project; assigning a repo to a new
# project no longer removes it from any existing project.
project_repositories = Table(
    "project_repositories",
    Base.metadata,
    Column(
        "project_id",
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "repo_id",
        Integer,
        ForeignKey("org_repositories.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Project(Base):
    """A multi-repo project container scoped to an organization."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    slug: Mapped[str] = mapped_column(String(255))
    description: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="active")
    environment: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    settings: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    repositories: Mapped[list["OrgRepository"]] = relationship(
        "OrgRepository",
        secondary=project_repositories,
        back_populates="projects",
        lazy="select",
    )

    __table_args__ = (
        UniqueConstraint("org_id", "slug", name="uq_project_org_slug"),
        Index("idx_project_org_status", "org_id", "status"),
    )
