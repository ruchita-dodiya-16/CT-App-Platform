"""Organization data-access repository."""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models.organization_models import (
    Organization,
    OrgMember,
    OrgRepository,
    OrgRole,
)
from database.repositories.base_repo import BaseRepository


class OrganizationRepository(BaseRepository[Organization]):
    def __init__(self, db: Session):
        super().__init__(db, Organization)

    def get_by_slug(self, slug: str) -> Optional[Organization]:
        stmt = select(Organization).where(Organization.slug == slug)
        return self.db.scalars(stmt).first()

    def get_members(self, org_id: int) -> Sequence[OrgMember]:
        stmt = select(OrgMember).where(OrgMember.organization_id == org_id)
        return self.db.scalars(stmt).all()

    def get_roles(self, org_id: int) -> Sequence[OrgRole]:
        stmt = select(OrgRole).where(OrgRole.organization_id == org_id)
        return self.db.scalars(stmt).all()

    def get_repositories(self, org_id: int) -> Sequence[OrgRepository]:
        stmt = select(OrgRepository).where(OrgRepository.organization_id == org_id)
        return self.db.scalars(stmt).all()
