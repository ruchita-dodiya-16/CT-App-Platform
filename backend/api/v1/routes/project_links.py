"""Project external link management API.

Provides CRUD endpoints for project-scoped external document references
(Figma, Notion, Google Docs, etc.).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database.db import get_db_session
from database.models.project_models import Project
from database.repositories.document_repo import (
    ProjectExternalLinkRepository,
)
from services.rbac import require_org_permission

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/projects/{project_id}/external-links",
    tags=["Project External Links"],
)


class CreateLinkRequest(BaseModel):
    name: str
    url: str
    doc_type: str = "Other"


def _get_project_or_404(db, project_id: int, org_id: int) -> Project:
    from sqlalchemy import select

    stmt = select(Project).where(Project.id == project_id, Project.org_id == org_id)
    project = db.scalars(stmt).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


# ── List external links ────────────────────────────────────────────────


@router.get("")
async def list_external_links(
    project_id: int,
    ctx=Depends(require_org_permission("documents:project", "read")),
):
    """List all external links for a project."""
    with get_db_session() as db:
        _get_project_or_404(db, project_id, ctx.org_id)
        repo = ProjectExternalLinkRepository(db)
        links = repo.list_for_project(project_id)
    return {"links": [ln.to_dict() for ln in links], "count": len(links)}


# ── Create external link ──────────────────────────────────────────────


@router.post("", status_code=201)
async def create_external_link(
    project_id: int,
    req: CreateLinkRequest,
    ctx=Depends(require_org_permission("documents:project", "write")),
):
    """Add an external document reference to a project."""
    with get_db_session() as db:
        _get_project_or_404(db, project_id, ctx.org_id)
        repo = ProjectExternalLinkRepository(db)
        link = repo.create(
            project_id=project_id,
            org_id=ctx.org_id,
            name=req.name,
            url=req.url,
            doc_type=req.doc_type,
            created_by=ctx.user_id,
        )
        result = link.to_dict()
    return result


# ── Delete external link ──────────────────────────────────────────────


@router.delete("/{link_id}", status_code=204)
async def delete_external_link(
    project_id: int,
    link_id: int,
    ctx=Depends(require_org_permission("documents:project", "delete")),
):
    """Remove an external document reference from a project."""
    with get_db_session() as db:
        _get_project_or_404(db, project_id, ctx.org_id)
        repo = ProjectExternalLinkRepository(db)
        link = repo.get_for_project(project_id, link_id)
        if not link:
            raise HTTPException(status_code=404, detail="Link not found")
        repo.delete(link)
