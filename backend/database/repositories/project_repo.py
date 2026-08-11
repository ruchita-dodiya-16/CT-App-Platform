"""Project data-access repository."""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models.project_models import Project
from database.repositories.base_repo import BaseRepository


class ProjectRepository(BaseRepository[Project]):
    def __init__(self, db: Session):
        super().__init__(db, Project)

    def get_by_slug(self, org_id: int, slug: str) -> Optional[Project]:
        stmt = select(Project).where(Project.org_id == org_id, Project.slug == slug)
        return self.db.scalars(stmt).first()

    def list_for_org(
        self,
        org_id: int,
        *,
        statuses: list[str] | None = None,
    ) -> Sequence[Project]:
        """Return all projects for an org matching the given statuses.

        Defaults to active, archived, and draft — deliberately excludes
        'deleted' so soft-deleted projects never surface in any list.
        """
        if statuses is None:
            statuses = ["active", "archived", "draft"]
        stmt = select(Project).where(Project.org_id == org_id, Project.status.in_(statuses))
        return self.db.scalars(stmt).all()
