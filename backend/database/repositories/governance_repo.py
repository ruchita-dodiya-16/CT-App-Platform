"""Governance data-access repository."""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from database.models.governance_models import (
    AgentTrace,
    GovernanceConfig,
    GovernancePolicy,
)
from database.repositories.base_repo import BaseRepository


class GovernancePolicyRepository(BaseRepository[GovernancePolicy]):
    def __init__(self, db: Session):
        super().__init__(db, GovernancePolicy)

    def get_active_policies(self, org_id: int) -> Sequence[GovernancePolicy]:
        stmt = select(GovernancePolicy).where(
            GovernancePolicy.org_id == org_id,
            GovernancePolicy.is_active.is_(True),
        )
        return self.db.scalars(stmt).all()


class AgentTraceRepository(BaseRepository[AgentTrace]):
    def __init__(self, db: Session):
        super().__init__(db, AgentTrace)

    def get_recent(self, org_id: int, limit: int = 50) -> Sequence[AgentTrace]:
        stmt = select(AgentTrace).where(AgentTrace.org_id == org_id).order_by(desc(AgentTrace.created_at)).limit(limit)
        return self.db.scalars(stmt).all()


class GovernanceConfigRepository(BaseRepository[GovernanceConfig]):
    def __init__(self, db: Session):
        super().__init__(db, GovernanceConfig)

    def get_for_org(self, org_id: int) -> Optional[GovernanceConfig]:
        stmt = select(GovernanceConfig).where(GovernanceConfig.org_id == org_id)
        return self.db.scalars(stmt).first()
