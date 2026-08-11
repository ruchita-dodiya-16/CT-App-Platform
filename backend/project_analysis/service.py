"""
Service layer for Project Analysis domain operations.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

from database.models.job_models import Job, JobStatus
from database.models.project_analysis_models import (
    Project,
    ProjectAnalysisResult,
    ProjectConnection,
    ProjectRepo,
    ProjectRuntimeConfig,
)
from database.models.repository_models import Repository
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from database.db import SessionLocal
from database.models.auth_models import AuthAccount
from database.models.organization_models import OrgMember, OrgRepository
from project_analysis.schema_validator import ProjectAnalysisSchemaError
from project_analysis.workspace import analysis_root, ensure_workspace_dirs, runtime_config_root

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _find_org_member_repository(
    session: Session,
    *,
    organization_id: Optional[int],
    provider: str,
    external_id: str,
    require_token: bool = False,
    user_id: Optional[int] = None,
) -> Optional[Repository]:
    if organization_id is not None:
        query = (
            session.query(Repository)
            .join(
                OrgMember,
                (OrgMember.user_id == Repository.user_id) & (OrgMember.organization_id == organization_id),
            )
            .filter(
                OrgMember.is_active == True,
                Repository.provider == provider,
                Repository.external_id == external_id,
            )
            .order_by(desc(Repository.updated_at))
        )
    elif user_id is not None:
        query = (
            session.query(Repository)
            .filter(
                Repository.user_id == user_id,
                Repository.provider == provider,
                Repository.external_id == external_id,
            )
            .order_by(desc(Repository.updated_at))
        )
    else:
        return None
    if require_token:
        query = (
            query.join(
                AuthAccount,
                (AuthAccount.user_id == Repository.user_id) & (AuthAccount.provider == Repository.provider),
            )
            .filter(AuthAccount.access_token.isnot(None))
            .order_by(desc(AuthAccount.updated_at), desc(Repository.updated_at))
        )
    return query.first()


def _azure_project_name(source: Dict[str, Any]) -> Optional[str]:
    raw_project = source.get("project")
    if isinstance(raw_project, dict):
        return raw_project.get("name")
    return source.get("project_name") or raw_project


def _azure_repo_location(source: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    clone_url = source.get("clone_url") or source.get("remote_url") or source.get("url")
    if not clone_url:
        return None, None, None, None
    try:
        parsed = urlparse(str(clone_url))
        host = (parsed.hostname or "").lower()
        parts = [unquote(p) for p in parsed.path.split("/") if p]
        if host == "dev.azure.com" and len(parts) >= 4 and parts[2] == "_git":
            return parts[0], parts[1], parts[3], clone_url
        if host.endswith(".visualstudio.com") and len(parts) >= 3 and parts[1] == "_git":
            return host.split(".visualstudio.com")[0], parts[0], parts[2], clone_url
    except Exception:
        return None, None, None, clone_url
    return None, None, None, clone_url


def _canonicalize_project_repo_payload(
    session: Session,
    *,
    organization_id: Optional[int],
    org_repo: OrgRepository,
    project_repo: Optional[ProjectRepo] = None,
    repo_payload: Optional[Dict[str, Any]] = None,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    payload = dict(repo_payload or {})
    payload["full_name"] = org_repo.full_name
    payload["name"] = org_repo.name

    provider = (org_repo.provider or "").strip().lower()
    if provider not in ("azure_devops", "azure", "ado"):
        return payload

    metadata = dict(payload.get("metadata") or {})
    settings = getattr(org_repo, "settings", None) or {}
    canonical_org = settings.get("organization")
    canonical_project = settings.get("project")
    canonical_name = org_repo.name
    canonical_clone_url = metadata.get("clone_url")

    user_repo = _find_org_member_repository(
        session,
        organization_id=organization_id,
        provider=org_repo.provider,
        external_id=org_repo.external_id,
        user_id=user_id,
    )
    if user_repo and getattr(user_repo, "repo_data", None):
        rd = user_repo.repo_data or {}
        parsed_org, parsed_project, parsed_repo_name, parsed_clone_url = _azure_repo_location(rd)
        canonical_org = parsed_org or rd.get("organization") or rd.get("owner") or canonical_org
        canonical_project = parsed_project or _azure_project_name(rd) or canonical_project
        canonical_name = parsed_repo_name or rd.get("name") or getattr(user_repo, "name", None) or canonical_name
        canonical_clone_url = parsed_clone_url or canonical_clone_url

    if canonical_org:
        metadata["organization"] = canonical_org
    if canonical_project:
        metadata["project"] = canonical_project
    if canonical_clone_url:
        metadata["clone_url"] = canonical_clone_url
    if org_repo.external_id:
        metadata["repo_id"] = org_repo.external_id

    payload["metadata"] = metadata
    payload["name"] = canonical_name or payload.get("name")
    if project_repo is not None:
        payload["selected_branch"] = project_repo.selected_branch
        payload["default_branch"] = project_repo.default_branch
        payload["node_id"] = project_repo.node_id
        payload["org_repository_id"] = project_repo.org_repository_id
    return payload


class ProjectAnalysisService:
    """CRUD and persistence for project analysis entities."""

    @staticmethod
    def _session() -> Session:
        return SessionLocal()

    @staticmethod
    def _ownership_filter(organization_id: Optional[int], user_id: Optional[int] = None):
        """Build SQLAlchemy filter for project ownership.
        When organization_id is set, filter by org. Otherwise filter by created_by."""
        if organization_id is not None:
            return Project.organization_id == organization_id
        if user_id is not None:
            return Project.created_by == user_id
        raise ValueError("Either organization_id or user_id must be provided")

    @staticmethod
    def _project_to_dict(project: Project) -> Dict[str, Any]:
        return {
            "id": project.id,
            "organization_id": project.organization_id,
            "created_by": project.created_by,
            "name": project.name,
            "description": project.description,
            "status": project.status,
            "canvas_json": project.canvas_json or {"repos": [], "connections": []},
            "created_at": project.created_at.isoformat() if project.created_at else None,
            "updated_at": project.updated_at.isoformat() if project.updated_at else None,
        }

    @staticmethod
    def create_project(
        *,
        organization_id: Optional[int],
        created_by: int,
        name: str,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        session = ProjectAnalysisService._session()
        try:
            normalized_name = name.strip()
            if not normalized_name:
                raise ValueError("Project name cannot be empty")

            ownership = ProjectAnalysisService._ownership_filter(organization_id, created_by)
            existing = (
                session.query(Project.id)
                .filter(
                    ownership,
                    func.lower(func.trim(Project.name)) == normalized_name.lower(),
                )
                .first()
            )
            if existing:
                raise ValueError("A project with this name already exists")

            project = Project(
                organization_id=organization_id,
                created_by=created_by,
                name=normalized_name,
                description=description,
                status="active",
                canvas_json={"repos": [], "connections": []},
            )
            session.add(project)
            session.commit()
            session.refresh(project)
            ensure_workspace_dirs(project.id)
            return ProjectAnalysisService._project_to_dict(project)
        finally:
            session.close()

    @staticmethod
    def list_projects(organization_id: Optional[int], user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            rows = session.query(Project).filter(ownership).order_by(desc(Project.updated_at)).all()
            return [ProjectAnalysisService._project_to_dict(row) for row in rows]
        finally:
            session.close()

    @staticmethod
    def get_latest_result_summaries(
        organization_id: Optional[int], user_id: Optional[int] = None
    ) -> Dict[int, Dict[str, int]]:
        """Return latest completed result's finding_count and critical_count per project_id."""
        session = ProjectAnalysisService._session()
        terminal = (
            JobStatus.COMPLETED.value,
            JobStatus.FAILED.value,
            JobStatus.CANCELLED.value,
            JobStatus.TIMEOUT.value,
        )
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            rows = (
                session.query(ProjectAnalysisResult.project_id, ProjectAnalysisResult.summary_json)
                .join(Project, Project.id == ProjectAnalysisResult.project_id)
                .join(Job, Job.id == ProjectAnalysisResult.job_id)
                .filter(
                    ownership,
                    Job.status.in_(terminal),
                )
                .order_by(desc(ProjectAnalysisResult.completed_at), desc(ProjectAnalysisResult.updated_at))
                .all()
            )
            out: Dict[int, Dict[str, int]] = {}
            for project_id, summary in rows:
                if project_id is not None and project_id not in out:
                    s = summary or {}
                    out[int(project_id)] = {
                        "finding_count": int(s.get("finding_count") or 0),
                        "critical_count": int(s.get("critical_count") or 0),
                    }
            return out
        finally:
            session.close()

    @staticmethod
    def get_project(
        project_id: int, organization_id: Optional[int], user_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            row = (
                session.query(Project)
                .filter(
                    Project.id == project_id,
                    ownership,
                )
                .first()
            )
            if not row:
                return None
            out = ProjectAnalysisService._project_to_dict(row)
            # Hydrate canvas repos with canonical repo metadata for UI/API consistency.
            canvas = out.get("canvas_json") or {}
            repos = list(canvas.get("repos") or [])
            if repos:
                org_ids = [int(r.get("org_repository_id")) for r in repos if r.get("org_repository_id") is not None]
                if org_ids:
                    repo_rows = (
                        session.query(ProjectRepo)
                        .filter(
                            ProjectRepo.project_id == project_id,
                            ProjectRepo.org_repository_id.in_(org_ids),
                        )
                        .all()
                    )
                    project_repo_by_org_id = {r.org_repository_id: r for r in repo_rows}
                    repo_rows_org = session.query(OrgRepository).filter(OrgRepository.id.in_(org_ids)).all()
                    org_repo_by_id = {r.id: r for r in repo_rows_org}
                    # Canvas may store Repository.id (from frontend list); fallback to Repository table
                    name_by_org_id = {
                        oid: org_repo_by_id[oid].full_name
                        for oid in org_ids
                        if oid in org_repo_by_id and org_repo_by_id[oid].full_name
                    }
                    missing = [oid for oid in org_ids if name_by_org_id.get(oid) is None]
                    if missing:
                        repo_rows_user = (
                            session.query(Repository.id, Repository.full_name).filter(Repository.id.in_(missing)).all()
                        )
                        for row in repo_rows_user:
                            rid, fname = row[0], row[1]
                            name_by_org_id[rid] = fname or str(rid)
                    enriched = []
                    for r in repos:
                        r2 = dict(r)
                        oid = r.get("org_repository_id")
                        if oid is not None:
                            org_repo = org_repo_by_id.get(int(oid))
                            project_repo = project_repo_by_org_id.get(int(oid))
                            if org_repo:
                                r2 = _canonicalize_project_repo_payload(
                                    session,
                                    organization_id=organization_id,
                                    org_repo=org_repo,
                                    project_repo=project_repo,
                                    repo_payload=r2,
                                    user_id=user_id,
                                )
                            elif not (r.get("full_name") or r.get("name")):
                                r2["full_name"] = name_by_org_id.get(int(oid))
                        enriched.append(r2)
                    out["canvas_json"] = {**canvas, "repos": enriched}
            return out
        finally:
            session.close()

    @staticmethod
    def update_project(
        *,
        project_id: int,
        organization_id: Optional[int],
        user_id: Optional[int] = None,
        name: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            row = (
                session.query(Project)
                .filter(
                    Project.id == project_id,
                    ownership,
                )
                .first()
            )
            if not row:
                return None
            if name is not None:
                normalized_name = name.strip()
                if not normalized_name:
                    raise ValueError("Project name cannot be empty")
                existing = (
                    session.query(Project.id)
                    .filter(
                        ownership,
                        Project.id != project_id,
                        func.lower(func.trim(Project.name)) == normalized_name.lower(),
                    )
                    .first()
                )
                if existing:
                    raise ValueError("A project with this name already exists")
                row.name = normalized_name
            if description is not None:
                row.description = description
            if status is not None:
                row.status = status
            row.updated_at = _utcnow()
            session.commit()
            session.refresh(row)
            return ProjectAnalysisService._project_to_dict(row)
        finally:
            session.close()

    @staticmethod
    def save_canvas(
        *,
        project_id: int,
        organization_id: Optional[int],
        user_id: Optional[int] = None,
        canvas: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            row = (
                session.query(Project)
                .filter(
                    Project.id == project_id,
                    ownership,
                )
                .first()
            )
            if not row:
                return None
            repo_rows = session.query(ProjectRepo).filter(ProjectRepo.project_id == project_id).all()
            org_repo_rows = (
                session.query(OrgRepository)
                .filter(OrgRepository.id.in_([r.org_repository_id for r in repo_rows]))
                .all()
                if repo_rows
                else []
            )
            org_repo_by_id = {r.id: r for r in org_repo_rows}
            canonical_repos = []
            for repo in canvas.get("repos", []):
                repo_payload = dict(repo)
                org_repo_id = repo_payload.get("org_repository_id")
                if org_repo_id is not None:
                    org_repo = org_repo_by_id.get(int(org_repo_id))
                    project_repo = next((r for r in repo_rows if r.org_repository_id == int(org_repo_id)), None)
                    if org_repo:
                        repo_payload = _canonicalize_project_repo_payload(
                            session,
                            organization_id=organization_id,
                            org_repo=org_repo,
                            project_repo=project_repo,
                            repo_payload=repo_payload,
                            user_id=user_id,
                        )
                canonical_repos.append(repo_payload)
            canvas = {**canvas, "repos": canonical_repos}
            row.canvas_json = canvas
            # Persist directed edges in normalized table for analysis use.
            session.query(ProjectConnection).filter(ProjectConnection.project_id == project_id).delete(
                synchronize_session=False
            )

            repo_by_node_id = {r.node_id: r.id for r in repo_rows if r.node_id}
            repo_by_org_repo_id = {r.org_repository_id: r.id for r in repo_rows}

            for edge in canvas.get("connections", []):
                src = edge.get("source_repo_id")
                dst = edge.get("target_repo_id")
                if src is None:
                    src = repo_by_node_id.get(edge.get("source")) or repo_by_node_id.get(edge.get("source_node_id"))
                    if src is None and edge.get("source_org_repository_id") is not None:
                        src = repo_by_org_repo_id.get(int(edge["source_org_repository_id"]))
                if dst is None:
                    dst = repo_by_node_id.get(edge.get("target")) or repo_by_node_id.get(edge.get("target_node_id"))
                    if dst is None and edge.get("target_org_repository_id") is not None:
                        dst = repo_by_org_repo_id.get(int(edge["target_org_repository_id"]))

                if not src or not dst:
                    continue

                connection = ProjectConnection(
                    project_id=project_id,
                    source_repo_id=int(src),
                    target_repo_id=int(dst),
                    edge_type=edge.get("edge_type") or "dependency",
                    label=edge.get("label"),
                    metadata_json=edge.get("metadata", {}) or {},
                )
                session.add(connection)

            row.updated_at = _utcnow()
            session.commit()
            session.refresh(row)
            return ProjectAnalysisService._project_to_dict(row)
        finally:
            session.close()

    @staticmethod
    def delete_project(project_id: int, organization_id: Optional[int], user_id: Optional[int] = None) -> bool:
        """Delete a project and its related data (cascade). Returns True if deleted."""
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            row = (
                session.query(Project)
                .filter(
                    Project.id == project_id,
                    ownership,
                )
                .first()
            )
            if not row:
                return False
            session.delete(row)
            session.commit()
            return True
        finally:
            session.close()

    @staticmethod
    def upsert_project_repos(
        *,
        project_id: int,
        organization_id: Optional[int],
        repos: List[Dict[str, Any]],
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        session = ProjectAnalysisService._session()
        try:
            # replace strategy keeps consistency between canvas and selected repos
            session.query(ProjectRepo).filter(ProjectRepo.project_id == project_id).delete(synchronize_session=False)
            session.query(ProjectConnection).filter(ProjectConnection.project_id == project_id).delete(
                synchronize_session=False
            )

            saved: List[Dict[str, Any]] = []
            for item in repos:
                org_repo_id = int(item["org_repository_id"])
                org_repo = (
                    session.query(OrgRepository)
                    .filter(
                        OrgRepository.id == org_repo_id,
                        OrgRepository.organization_id == organization_id,
                    )
                    .first()
                )
                # Backward-compatibility:
                # frontend /repos returns user Repository IDs, while project-analysis expects
                # org_repositories IDs. If no org repo is found, map/create from repositories.
                if not org_repo:
                    repo_query = session.query(Repository).filter(Repository.id == org_repo_id)
                    if user_id is not None:
                        repo_query = repo_query.filter(Repository.user_id == user_id)
                    user_repo = repo_query.first()
                    if user_repo:
                        org_repo = (
                            session.query(OrgRepository)
                            .filter(
                                OrgRepository.organization_id == organization_id,
                                OrgRepository.provider == user_repo.provider,
                                OrgRepository.external_id == user_repo.external_id,
                            )
                            .first()
                        )
                        if not org_repo:
                            org_repo_settings: Dict[str, Any] = {}
                            if (user_repo.provider or "").strip().lower() in ("azure_devops", "azure", "ado"):
                                rd = getattr(user_repo, "repo_data", None) or {}
                                if rd:
                                    parsed_org, parsed_project, _parsed_repo_name, parsed_clone_url = (
                                        _azure_repo_location(rd)
                                    )
                                    org_repo_settings["organization"] = (
                                        parsed_org or rd.get("organization") or rd.get("owner")
                                    )
                                    org_repo_settings["project"] = parsed_project or _azure_project_name(rd)
                                    if parsed_clone_url:
                                        org_repo_settings["clone_url"] = parsed_clone_url
                            org_repo = OrgRepository(
                                organization_id=organization_id,
                                provider=user_repo.provider,
                                external_id=user_repo.external_id,
                                owner=user_repo.owner,
                                name=user_repo.name,
                                full_name=user_repo.full_name,
                                visibility=user_repo.visibility,
                                default_branch=user_repo.default_branch,
                                status="active",
                                settings=org_repo_settings,
                                purposes=user_repo.purposes or ["code_assessment"],
                                last_synced=user_repo.last_synced,
                            )
                            session.add(org_repo)
                            session.flush()
                if not org_repo:
                    continue
                metadata_json: Dict[str, Any] = dict(item.get("metadata") or {})
                if (org_repo.provider or "").strip().lower() in ("azure_devops", "azure", "ado"):
                    settings = getattr(org_repo, "settings", None) or {}
                    # Use repo_data from a user in this project's org (actual Azure DevOps org from OAuth)
                    canonical_org = settings.get("organization")
                    canonical_project = settings.get("project")
                    canonical_clone_url = settings.get("clone_url")
                    if not metadata_json.get("organization") or not metadata_json.get("project"):
                        user_repo_for_meta = _find_org_member_repository(
                            session,
                            organization_id=organization_id,
                            provider=org_repo.provider,
                            external_id=org_repo.external_id,
                            user_id=user_id,
                        )
                        if user_repo_for_meta and getattr(user_repo_for_meta, "repo_data", None):
                            rd = user_repo_for_meta.repo_data or {}
                            parsed_org, parsed_project, _parsed_repo_name, parsed_clone_url = _azure_repo_location(rd)
                            canonical_org = parsed_org or rd.get("organization") or rd.get("owner") or canonical_org
                            canonical_project = parsed_project or _azure_project_name(rd) or canonical_project
                            canonical_clone_url = parsed_clone_url or canonical_clone_url
                    if canonical_org:
                        metadata_json["organization"] = canonical_org
                    if canonical_project:
                        metadata_json["project"] = canonical_project
                    if canonical_clone_url:
                        metadata_json["clone_url"] = canonical_clone_url
                row = ProjectRepo(
                    project_id=project_id,
                    org_repository_id=org_repo.id,
                    provider=org_repo.provider,
                    full_name=org_repo.full_name,
                    default_branch=org_repo.default_branch,
                    selected_branch=item.get("selected_branch") or org_repo.default_branch,
                    node_id=item.get("node_id"),
                    metadata_json=metadata_json,
                )
                session.add(row)
                session.flush()
                saved.append(
                    {
                        "id": row.id,
                        "org_repository_id": row.org_repository_id,
                        "provider": row.provider,
                        "full_name": row.full_name,
                        "default_branch": row.default_branch,
                        "selected_branch": row.selected_branch,
                        "node_id": row.node_id,
                        "metadata_json": row.metadata_json,
                    }
                )

            session.commit()
            return saved
        finally:
            session.close()

    @staticmethod
    def get_project_clone_repos(
        *,
        project_id: int,
        organization_id: Optional[int],
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            rows = (
                session.query(ProjectRepo, OrgRepository)
                .join(Project, Project.id == ProjectRepo.project_id)
                .join(OrgRepository, OrgRepository.id == ProjectRepo.org_repository_id)
                .filter(
                    ProjectRepo.project_id == project_id,
                    ownership,
                )
                .all()
            )
            result: List[Dict[str, Any]] = []
            for row, org_repo in rows:
                metadata = dict(row.metadata_json or {})
                provider = (row.provider or "").strip().lower()
                org_member_repo = _find_org_member_repository(
                    session,
                    organization_id=organization_id,
                    provider=org_repo.provider,
                    external_id=org_repo.external_id,
                    user_id=user_id,
                )
                token_source_repo = (
                    _find_org_member_repository(
                        session,
                        organization_id=organization_id,
                        provider=org_repo.provider,
                        external_id=org_repo.external_id,
                        require_token=True,
                        user_id=user_id,
                    )
                    or org_member_repo
                )
                repo_name = getattr(org_repo, "name", None) or (row.full_name or "").split("/")[-1] or "repo"
                if provider in ("azure_devops", "azure", "ado"):
                    # Azure DevOps clone requires organization/project in metadata
                    settings = (org_repo.settings or {}) if hasattr(org_repo, "settings") else {}
                    canonical_org = settings.get("organization")
                    canonical_project = settings.get("project")
                    canonical_name = repo_name
                    # If still missing, use Repository.repo_data from a user in this project's org
                    # (the actual Azure DevOps org/project they used when connecting the repo via OAuth)
                    user_repo = org_member_repo
                    if user_repo and getattr(user_repo, "repo_data", None):
                        rd = user_repo.repo_data or {}
                        canonical_org = rd.get("organization") or rd.get("owner") or canonical_org
                        canonical_project = _azure_project_name(rd) or canonical_project
                        canonical_name = rd.get("name") or getattr(user_repo, "name", None) or canonical_name
                    if canonical_org:
                        metadata["organization"] = canonical_org
                    if canonical_project:
                        metadata["project"] = canonical_project
                    metadata["repo_id"] = org_repo.external_id
                    repo_name = canonical_name
                result.append(
                    {
                        "project_repo_id": row.id,
                        "id": row.id,
                        "org_repository_id": row.org_repository_id,
                        "provider": row.provider,
                        "full_name": row.full_name,
                        "external_id": org_repo.external_id,
                        "name": repo_name,
                        "default_branch": row.default_branch,
                        "selected_branch": row.selected_branch,
                        "metadata": metadata,
                        "token_user_id": getattr(token_source_repo, "user_id", None),
                    }
                )
            return result
        finally:
            session.close()

    @staticmethod
    def get_project_connection_edges(
        *,
        project_id: int,
        organization_id: Optional[int],
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Return user-defined connection edges (from canvas) for the project as list of dicts with from, to, edge_type, label."""
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            connections = (
                session.query(ProjectConnection)
                .join(Project, Project.id == ProjectConnection.project_id)
                .filter(
                    ProjectConnection.project_id == project_id,
                    ownership,
                )
                .all()
            )
            if not connections:
                return []
            repo_ids = set()
            for c in connections:
                repo_ids.add(c.source_repo_id)
                repo_ids.add(c.target_repo_id)
            repos = session.query(ProjectRepo.id, ProjectRepo.full_name).filter(ProjectRepo.id.in_(repo_ids)).all()
            id_to_full_name = {r.id: r.full_name for r in repos}
            return [
                {
                    "from": id_to_full_name.get(c.source_repo_id, ""),
                    "to": id_to_full_name.get(c.target_repo_id, ""),
                    "edge_type": c.edge_type or "dependency",
                    "label": c.label,
                }
                for c in connections
                if id_to_full_name.get(c.source_repo_id) and id_to_full_name.get(c.target_repo_id)
            ]
        finally:
            session.close()

    @staticmethod
    def save_runtime_config(
        *,
        project_id: int,
        organization_id: Optional[int],
        created_by: int,
        filename: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> Dict[str, Any]:
        root = runtime_config_root(project_id)
        root.mkdir(parents=True, exist_ok=True)

        content_hash = hashlib.sha256(content).hexdigest()
        safe_name = Path(filename).name
        storage_name = f"{content_hash}_{safe_name}"
        storage_path = root / storage_name
        storage_path.write_bytes(content)

        parsed_json: Dict[str, Any]
        if safe_name.lower().endswith(".json"):
            try:
                parsed_json = json.loads(content.decode("utf-8"))
            except Exception:
                parsed_json = {"raw": content.decode("utf-8", errors="ignore")}
        else:
            parsed_json = {"raw": content.decode("utf-8", errors="ignore")}

        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, created_by)
            project = (
                session.query(Project)
                .filter(
                    Project.id == project_id,
                    ownership,
                )
                .first()
            )
            if not project:
                raise ValueError("Project not found")

            row = ProjectRuntimeConfig(
                project_id=project_id,
                config_name=safe_name,
                config_type=content_type,
                storage_path=str(storage_path),
                content_hash=content_hash,
                parsed_json=parsed_json,
                created_by=created_by,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return {
                "id": row.id,
                "config_name": row.config_name,
                "config_type": row.config_type,
                "content_hash": row.content_hash,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
        finally:
            session.close()

    @staticmethod
    def list_runtime_configs(
        project_id: int, organization_id: Optional[int], user_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            rows = (
                session.query(ProjectRuntimeConfig)
                .join(Project, Project.id == ProjectRuntimeConfig.project_id)
                .filter(
                    ProjectRuntimeConfig.project_id == project_id,
                    ownership,
                )
                .order_by(desc(ProjectRuntimeConfig.created_at))
                .all()
            )
            return [
                {
                    "id": row.id,
                    "config_name": row.config_name,
                    "config_type": row.config_type,
                    "content_hash": row.content_hash,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]
        finally:
            session.close()

    @staticmethod
    def delete_runtime_config(
        project_id: int,
        organization_id: Optional[int],
        config_id: int,
        user_id: Optional[int] = None,
    ) -> bool:
        """Delete a runtime config by id. Returns True if deleted."""
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            row = (
                session.query(ProjectRuntimeConfig)
                .join(Project, Project.id == ProjectRuntimeConfig.project_id)
                .filter(
                    ProjectRuntimeConfig.id == config_id,
                    ProjectRuntimeConfig.project_id == project_id,
                    ownership,
                )
                .first()
            )
            if not row:
                return False
            storage_path = getattr(row, "storage_path", None)
            session.delete(row)
            session.commit()
            if storage_path and Path(storage_path).is_file():
                try:
                    Path(storage_path).unlink(missing_ok=True)
                except OSError:
                    pass
            return True
        finally:
            session.close()

    @staticmethod
    def create_or_get_result(
        *,
        project_id: int,
        organization_id: Optional[int],
        user_id: int,
        job_id: int,
        stage_state_json: Dict[str, Any],
    ) -> Dict[str, Any]:
        session = ProjectAnalysisService._session()
        try:
            row = (
                session.query(ProjectAnalysisResult)
                .filter(
                    ProjectAnalysisResult.project_id == project_id,
                    ProjectAnalysisResult.job_id == job_id,
                )
                .first()
            )
            if not row:
                row = ProjectAnalysisResult(
                    project_id=project_id,
                    job_id=job_id,
                    organization_id=organization_id,
                    user_id=user_id,
                    status="pending",
                    current_stage=None,
                    stage_state_json=stage_state_json,
                )
                session.add(row)
                session.commit()
                session.refresh(row)
            return {
                "id": row.id,
                "project_id": row.project_id,
                "job_id": row.job_id,
                "status": row.status,
                "current_stage": row.current_stage,
                "stage_state_json": row.stage_state_json or {},
            }
        finally:
            session.close()

    @staticmethod
    def update_result_stage(
        *,
        project_id: int,
        job_id: int,
        status: str,
        current_stage: Optional[str],
        stage_state_json: Dict[str, Any],
    ) -> None:
        session = ProjectAnalysisService._session()
        try:
            row = (
                session.query(ProjectAnalysisResult)
                .filter(
                    ProjectAnalysisResult.project_id == project_id,
                    ProjectAnalysisResult.job_id == job_id,
                )
                .first()
            )
            if not row:
                return
            row.status = status
            row.current_stage = current_stage
            row.stage_state_json = stage_state_json
            row.updated_at = _utcnow()
            session.commit()
        finally:
            session.close()

    @staticmethod
    def save_stage_artifacts(
        *,
        project_id: int,
        job_id: int,
        system_graph: Optional[Dict[str, Any]] = None,
        architecture: Optional[Dict[str, Any]] = None,
        supervisor_aggregate: Optional[Dict[str, Any]] = None,
        verified_threat_model: Optional[Dict[str, Any]] = None,
        deterministic_findings: Optional[Dict[str, Any]] = None,
        summary_json: Optional[Dict[str, Any]] = None,
        status: Optional[str] = None,
        current_stage: Optional[str] = None,
        completed: bool = False,
    ) -> None:
        session = ProjectAnalysisService._session()
        try:
            row = (
                session.query(ProjectAnalysisResult)
                .filter(
                    ProjectAnalysisResult.project_id == project_id,
                    ProjectAnalysisResult.job_id == job_id,
                )
                .first()
            )
            if not row:
                return
            if system_graph is not None:
                row.system_graph_json = system_graph
            if architecture is not None:
                row.architecture_json = architecture
            if supervisor_aggregate is not None:
                row.supervisor_aggregate_json = supervisor_aggregate
            if verified_threat_model is not None:
                row.verified_threat_model_json = verified_threat_model
            if deterministic_findings is not None:
                row.deterministic_findings_json = deterministic_findings
            if summary_json is not None:
                row.summary_json = summary_json
            if status is not None:
                row.status = status
            if current_stage is not None:
                row.current_stage = current_stage
            if completed:
                row.completed_at = _utcnow()
            row.updated_at = _utcnow()
            session.commit()
        finally:
            session.close()

    @staticmethod
    def _load_analysis_files(project_id: int) -> Dict[str, Any]:
        """Load file-based analysis outputs from the analysis folder."""
        root = analysis_root(project_id)
        out: Dict[str, Any] = {
            "architecture_mermaid": None,
            "threat_model": None,
            "validated_deduplicated_threat_model": None,
        }
        mmd_path = root / "architecture.mmd"
        if mmd_path.is_file():
            try:
                out["architecture_mermaid"] = mmd_path.read_text(encoding="utf-8")
            except (OSError, Exception):
                pass
        for key, filename in (
            ("threat_model", "threat_model.json"),
            ("validated_deduplicated_threat_model", "validated_deduplicated_threat_model.json"),
        ):
            path = root / filename
            if not path.is_file():
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    # validate_schema_or_raise("threat_model_file", data)
                    out[key] = data
            except (OSError, json.JSONDecodeError, ProjectAnalysisSchemaError, Exception) as exc:
                logger.warning("Failed to load %s for project %s: %s", filename, project_id, exc)
        return out

    @staticmethod
    def get_latest_result(
        project_id: int, organization_id: Optional[int], user_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """Get latest result: metadata from DB, architecture and findings from analysis files only."""
        session = ProjectAnalysisService._session()
        terminal = (
            JobStatus.COMPLETED.value,
            JobStatus.FAILED.value,
            JobStatus.CANCELLED.value,
            JobStatus.TIMEOUT.value,
        )
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            row = (
                session.query(ProjectAnalysisResult)
                .join(Project, Project.id == ProjectAnalysisResult.project_id)
                .join(Job, Job.id == ProjectAnalysisResult.job_id)
                .filter(
                    ProjectAnalysisResult.project_id == project_id,
                    ownership,
                    Job.status.in_(terminal),
                )
                .order_by(desc(ProjectAnalysisResult.completed_at), desc(ProjectAnalysisResult.updated_at))
                .first()
            )
            if not row:
                return None
            # Load architecture and threat model from analysis folder when present; else use DB
            files = ProjectAnalysisService._load_analysis_files(project_id)
            architecture_json = None
            if files.get("architecture_mermaid"):
                architecture_json = {"mermaid": files["architecture_mermaid"]}
            if architecture_json is None and getattr(row, "architecture_json", None):
                architecture_json = row.architecture_json
            deterministic_findings_json = files.get("validated_deduplicated_threat_model")
            if deterministic_findings_json is None and getattr(row, "deterministic_findings_json", None):
                deterministic_findings_json = row.deterministic_findings_json
            return {
                "id": row.id,
                "project_id": row.project_id,
                "job_id": row.job_id,
                "status": row.status,
                "current_stage": row.current_stage,
                "summary_json": row.summary_json or {},
                "system_graph_json": row.system_graph_json,
                "architecture_json": architecture_json,
                "verified_threat_model_json": row.verified_threat_model_json,
                "deterministic_findings_json": deterministic_findings_json,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            }
        finally:
            session.close()

    @staticmethod
    def get_result_by_job(
        job_id: int, organization_id: Optional[int], user_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """Get result for a specific job.

        Uses DB columns first; falls back to on-disk analysis files for
        architecture and findings — same strategy as ``get_latest_result``
        so all callers get consistent data.
        """
        session = ProjectAnalysisService._session()
        try:
            ownership = ProjectAnalysisService._ownership_filter(organization_id, user_id)
            row = (
                session.query(ProjectAnalysisResult)
                .join(Project, Project.id == ProjectAnalysisResult.project_id)
                .filter(
                    ProjectAnalysisResult.job_id == job_id,
                    ownership,
                )
                .first()
            )
            if not row:
                return None

            architecture_json = row.architecture_json
            deterministic_findings_json = row.deterministic_findings_json

            if not architecture_json or not deterministic_findings_json:
                files = ProjectAnalysisService._load_analysis_files(row.project_id)
                if not architecture_json and files.get("architecture_mermaid"):
                    architecture_json = {"mermaid": files["architecture_mermaid"]}
                if not deterministic_findings_json:
                    deterministic_findings_json = files.get("validated_deduplicated_threat_model")

            return {
                "id": row.id,
                "project_id": row.project_id,
                "job_id": row.job_id,
                "status": row.status,
                "current_stage": row.current_stage,
                "stage_state_json": row.stage_state_json or {},
                "summary_json": row.summary_json or {},
                "system_graph_json": row.system_graph_json,
                "architecture_json": architecture_json,
                "supervisor_aggregate_json": row.supervisor_aggregate_json,
                "verified_threat_model_json": row.verified_threat_model_json,
                "deterministic_findings_json": deterministic_findings_json,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "completed_at": row.completed_at.isoformat() if row.completed_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
        finally:
            session.close()
