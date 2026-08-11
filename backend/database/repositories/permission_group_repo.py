"""Permission-group data-access repository."""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models.permission_group_models import OrgPermissionGroup
from database.repositories.base_repo import BaseRepository


class PermissionGroupRepository(BaseRepository[OrgPermissionGroup]):
    def __init__(self, db: Session):
        super().__init__(db, OrgPermissionGroup)

    def list_for_org(self, org_id: int) -> Sequence[OrgPermissionGroup]:
        stmt = select(OrgPermissionGroup).where(OrgPermissionGroup.org_id == org_id)
        return self.db.scalars(stmt).all()

    def get_by_name(self, org_id: int, name: str) -> Optional[OrgPermissionGroup]:
        stmt = select(OrgPermissionGroup).where(
            OrgPermissionGroup.org_id == org_id,
            OrgPermissionGroup.name == name,
        )
        return self.db.scalars(stmt).first()

    def get_system_groups(self, org_id: int) -> Sequence[OrgPermissionGroup]:
        stmt = select(OrgPermissionGroup).where(
            OrgPermissionGroup.org_id == org_id,
            OrgPermissionGroup.is_system.is_(True),
        )
        return self.db.scalars(stmt).all()

    def get_custom_groups(self, org_id: int) -> Sequence[OrgPermissionGroup]:
        stmt = select(OrgPermissionGroup).where(
            OrgPermissionGroup.org_id == org_id,
            OrgPermissionGroup.is_system.is_(False),
        )
        return self.db.scalars(stmt).all()
