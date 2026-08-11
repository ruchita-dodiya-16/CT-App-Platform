"""Repositories for document, external link, and webhook models."""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from database.models.document_models import (
    OrgDocument,
    ProjectExternalLink,
    WebhookSubscription,
)
from database.repositories.base_repo import BaseRepository


class OrgDocumentRepository(BaseRepository[OrgDocument]):
    def __init__(self, db: Session):
        super().__init__(db, OrgDocument)

    def list_for_org(
        self,
        org_id: int,
        *,
        category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[OrgDocument]:
        stmt = select(OrgDocument).where(OrgDocument.org_id == org_id)
        if category:
            stmt = stmt.where(OrgDocument.category == category)
        if search:
            pattern = f"%{search}%"
            stmt = stmt.where(
                or_(
                    OrgDocument.original_filename.ilike(pattern),
                    OrgDocument.category.ilike(pattern),
                )
            )
        stmt = stmt.order_by(OrgDocument.created_at.desc()).limit(limit).offset(offset)
        return self.db.scalars(stmt).all()

    def count_for_org(self, org_id: int) -> int:
        from sqlalchemy import func as sa_func

        stmt = select(sa_func.count()).select_from(OrgDocument).where(OrgDocument.org_id == org_id)
        return self.db.scalar(stmt) or 0

    def get_for_org(self, org_id: int, doc_id: int) -> Optional[OrgDocument]:
        stmt = select(OrgDocument).where(OrgDocument.id == doc_id, OrgDocument.org_id == org_id)
        return self.db.scalars(stmt).first()

    def list_unprocessed_for_org(self, org_id: int) -> Sequence[OrgDocument]:
        stmt = (
            select(OrgDocument)
            .where(
                OrgDocument.org_id == org_id,
                OrgDocument.processed_at.is_(None),
            )
            .order_by(OrgDocument.created_at.asc(), OrgDocument.id.asc())
        )
        return self.db.scalars(stmt).all()

    def find_by_hash(self, org_id: int, content_hash: str) -> Optional[OrgDocument]:
        """Return an existing document with the same content hash, or None."""
        stmt = select(OrgDocument).where(
            OrgDocument.org_id == org_id,
            OrgDocument.content_hash == content_hash,
        )
        return self.db.scalars(stmt).first()

    def mark_processed(
        self,
        documents: Sequence[OrgDocument],
        *,
        processed_at: datetime,
    ) -> None:
        for document in documents:
            document.processed_at = processed_at
        self.db.flush()


class ProjectExternalLinkRepository(BaseRepository[ProjectExternalLink]):
    def __init__(self, db: Session):
        super().__init__(db, ProjectExternalLink)

    def list_for_project(self, project_id: int, *, limit: int = 100, offset: int = 0) -> Sequence[ProjectExternalLink]:
        stmt = (
            select(ProjectExternalLink)
            .where(ProjectExternalLink.project_id == project_id)
            .order_by(ProjectExternalLink.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return self.db.scalars(stmt).all()

    def get_for_project(self, project_id: int, link_id: int) -> Optional[ProjectExternalLink]:
        stmt = select(ProjectExternalLink).where(
            ProjectExternalLink.id == link_id,
            ProjectExternalLink.project_id == project_id,
        )
        return self.db.scalars(stmt).first()


class WebhookSubscriptionRepository(BaseRepository[WebhookSubscription]):
    def __init__(self, db: Session):
        super().__init__(db, WebhookSubscription)

    def list_for_plugin(self, org_id: int, plugin_id: str) -> Sequence[WebhookSubscription]:
        stmt = (
            select(WebhookSubscription)
            .where(
                WebhookSubscription.org_id == org_id,
                WebhookSubscription.plugin_id == plugin_id,
            )
            .order_by(WebhookSubscription.created_at.desc())
        )
        return self.db.scalars(stmt).all()

    def get_subscription(self, org_id: int, plugin_id: str, sub_id: int) -> Optional[WebhookSubscription]:
        stmt = select(WebhookSubscription).where(
            WebhookSubscription.id == sub_id,
            WebhookSubscription.org_id == org_id,
            WebhookSubscription.plugin_id == plugin_id,
        )
        return self.db.scalars(stmt).first()
