"""Project CRUD routes.

Provides endpoints for managing multi-repo project containers:
list, create, get, update, delete, manage repo associations and
runtime configs.

New endpoints (PR Analysis):
- GET  /{project_id}/prs                        — list PRs with analysis status
- POST /{project_id}/prs/{pr_number}/analyze    — trigger PR analysis
- GET  /{project_id}/prs/status                 — lightweight polling endpoint
- GET  /{project_id}/run/status                 — baseline run status
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, field_validator
from sqlalchemy import case, func

from api.v1.normalizers import normalize_threat_model_for_response as _normalize_threat_model_for_response
from core.config import get_settings
from core.redis_pool import LockNotAcquired, redis_lock
from database.db import get_db_session
from database.models.baseline_run_models import BaselineAnalysisRun, BaselineRunStatus
from database.models.organization_models import OrgRepository
from database.models.pr_analysis_models import (
    ACTIVE_STATUSES,
    PRAnalysisRun,
    PRAnalysisRunStatus,
)
from database.models.project_models import Project, project_repositories
from database.models.threat_model_models import PRThreatAssessment, ThreatModelBaseline
from database.repositories.project_repo import ProjectRepository
from services.pr_analysis_service import (
    PRAnalysisService,
    derive_analysis_quality,
    latest_run_sequence_subquery,
    pr_analysis_artifact_exists,
)
from services.rbac import (
    get_current_user,
    require_org_permission,
    require_repo_access,
)
from shared.validation_utils import is_valid_git_ref

logger = logging.getLogger(__name__)

# Celery app — imported once at module load so it can be patched in tests.
# If celery_app is unavailable (e.g. lightweight test environment), _celery is
# None and task-revocation operations become no-ops.
try:
    from celery_app import celery as _celery  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _celery = None  # type: ignore[assignment]

router = APIRouter(
    prefix="/project-analysis/projects",
    tags=["Projects"],
)

_proj_read = Depends(require_org_permission("projects", "read"))
_proj_write = Depends(require_org_permission("projects", "write"))
_proj_delete = Depends(require_org_permission("projects", "delete"))

# Redis lock key for baseline analysis (one per project)
_BASELINE_LOCK_KEY = "baseline_analysis:{project_id}"
_AUTOFIX_LOCK_KEY = "autofix:run:{project_id}"


# ─────────────────────────────────────────────────────────────────────────────
# Request / Response models
# ─────────────────────────────────────────────────────────────────────────────


class CreateProjectRequest(BaseModel):
    name: str
    description: Optional[str] = None
    environment: Optional[str] = None
    draft: bool = False


class UpdateProjectRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    environment: Optional[str] = None
    status: Optional[str] = None


class UpsertReposRequest(BaseModel):
    repos: list[dict]


class UpdateRepoBranchRequest(BaseModel):
    default_branch: str

    @field_validator("default_branch")
    @classmethod
    def _validate_branch(cls, value: str) -> str:
        value = (value or "").strip()
        if not is_valid_git_ref(value):
            raise ValueError("invalid branch name")
        return value


class TriggerPRAnalysisRequest(BaseModel):
    repo_full_name: str
    pr_url: str
    pr_title: Optional[str] = None
    pr_author: Optional[str] = None
    base_branch: str = "main"
    head_sha: Optional[str] = None

    @field_validator("base_branch")
    @classmethod
    def _validate_base_branch(cls, value: str) -> str:
        value = (value or "main").strip()
        if not is_valid_git_ref(value):
            raise ValueError("invalid base_branch name")
        return value


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _org_project_dir(org_id: int, project_id: int, subdir: str) -> str:
    settings = get_settings()
    return os.path.join(
        settings.UPLOAD_DIR,
        f"org_{org_id}",
        "projects",
        str(project_id),
        subdir,
    )


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "project"


def _repo_to_dict(r: OrgRepository) -> dict:
    return {
        "id": r.id,
        "provider": r.provider,
        "owner": r.owner,
        "name": r.name,
        "full_name": r.full_name,
        "visibility": r.visibility,
        "default_branch": r.default_branch,
        "status": r.status,
    }


def _project_to_dict(
    p: Project,
    repo_count: int = 0,
    repos: list | None = None,
    any_in_progress: bool = False,
    pr_in_progress_count: int = 0,
    pr_total_count: int = 0,
    baseline_in_progress_count: int = 0,
) -> dict:
    d = {
        "id": p.id,
        "org_id": p.org_id,
        "name": p.name,
        "slug": p.slug,
        "description": p.description,
        "status": p.status,
        "environment": p.environment,
        "settings": p.settings,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        "repo_count": repo_count,
        "any_in_progress": any_in_progress,
        "pr_in_progress_count": pr_in_progress_count,
        "pr_total_count": pr_total_count,
        "baseline_in_progress_count": baseline_in_progress_count,
        "in_progress_total_count": pr_in_progress_count + baseline_in_progress_count,
    }
    if repos is not None:
        d["repositories"] = [_repo_to_dict(r) for r in repos]
    return d


def _recommendation_action_for_run(db, run: PRAnalysisRun) -> Optional[str]:
    if not run.assessment_id:
        return None
    row = db.query(PRThreatAssessment.recommendation_action).filter(PRThreatAssessment.id == run.assessment_id).first()
    return row[0] if row else None


def _run_enrichment(db, run: PRAnalysisRun) -> dict:
    artifact_present = pr_analysis_artifact_exists(run.project_id, run.pr_number)
    recommendation_action = _recommendation_action_for_run(db, run)
    analysis_quality = derive_analysis_quality(run, artifact_present=artifact_present)
    expose_error = run.status in (
        PRAnalysisRunStatus.FAILED.value,
        PRAnalysisRunStatus.COMPLETED_WITH_WARNINGS.value,
    ) or (run.status == PRAnalysisRunStatus.COMPLETED.value and not artifact_present)
    return {
        "artifact_present": artifact_present,
        "analysis_quality": analysis_quality,
        "recommendation_action": recommendation_action,
        "error_message": run.error_message if expose_error else None,
    }


def _run_to_dict(r: PRAnalysisRun, db=None) -> dict:
    base = {
        "id": r.id,
        "pr_number": r.pr_number,
        "pr_url": r.pr_url,
        "pr_title": r.pr_title,
        "pr_author": r.pr_author,
        "repo_full_name": r.repo_full_name,
        "base_branch": r.base_branch,
        "head_sha": r.head_sha,
        "latest_head_sha": r.latest_head_sha,
        "status": r.status,
        "is_outdated": r.status == PRAnalysisRunStatus.OUTDATED.value
        or (r.head_sha and r.latest_head_sha and r.head_sha != r.latest_head_sha),
        "commit_mismatch": bool(r.head_sha and r.latest_head_sha and r.head_sha != r.latest_head_sha),
        "assessment_id": r.assessment_id,
        "trigger": getattr(r, "trigger", None) or "manual",
        "run_sequence": getattr(r, "run_sequence", 1) or 1,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }
    if db is not None:
        base.update(_run_enrichment(db, r))
    else:
        artifact_present = pr_analysis_artifact_exists(r.project_id, r.pr_number)
        base["artifact_present"] = artifact_present
        base["analysis_quality"] = derive_analysis_quality(r, artifact_present=artifact_present)
        base["recommendation_action"] = None
        base["error_message"] = r.error_message
    return base


def _run_status_dict(r: PRAnalysisRun, db=None) -> dict:
    """Minimal dict for the polling endpoint."""
    d = {
        "pr_number": r.pr_number,
        "repo_full_name": getattr(r, "repo_full_name", None) or "",
        "status": r.status,
        "head_sha": r.head_sha,
        "latest_head_sha": r.latest_head_sha,
    }
    if db is not None:
        d.update(_run_enrichment(db, r))
    else:
        artifact_present = pr_analysis_artifact_exists(r.project_id, r.pr_number)
        d["artifact_present"] = artifact_present
        d["analysis_quality"] = derive_analysis_quality(r, artifact_present=artifact_present)
        d["recommendation_action"] = None
        d["error_message"] = r.error_message
    return d


def _query_latest_pr_runs(db, project_id: int, status_filter: Optional[str] = None):
    """Return ORM rows for the latest run_sequence per (repo, pr_number)."""
    latest_sq = latest_run_sequence_subquery(project_id)
    q = (
        db.query(PRAnalysisRun)
        .join(
            latest_sq,
            (PRAnalysisRun.project_id == latest_sq.c.project_id)
            & (PRAnalysisRun.repo_full_name == latest_sq.c.repo_full_name)
            & (PRAnalysisRun.pr_number == latest_sq.c.pr_number)
            & (PRAnalysisRun.run_sequence == latest_sq.c.max_seq),
        )
        .filter(PRAnalysisRun.project_id == project_id)
    )
    if status_filter:
        q = q.filter(PRAnalysisRun.status == status_filter)
    return q


def _coerce_int(value, default: int = 0) -> int:
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _revoke_project_tasks(db, project_id: int) -> int:
    """Revoke running Celery tasks for a project. Returns count of tasks revoked."""
    try:
        from celery_app import celery as celery_app
    except Exception:
        return 0

    revoked = 0
    error_msg = "Cancelled: project was deleted"

    baseline_runs = (
        db.query(BaselineAnalysisRun)
        .filter(
            BaselineAnalysisRun.project_id == project_id,
            BaselineAnalysisRun.status.in_(
                [
                    BaselineRunStatus.PENDING.value,
                    BaselineRunStatus.IN_PROGRESS.value,
                ]
            ),
        )
        .all()
    )
    for run in baseline_runs:
        if run.job_id:
            try:
                celery_app.control.revoke(run.job_id, terminate=True, signal="SIGTERM")
                revoked += 1
            except Exception:
                pass
        run.status = BaselineRunStatus.FAILED.value
        run.error_message = error_msg

    pr_active_values = [s.value for s in ACTIVE_STATUSES]
    pr_runs = (
        db.query(PRAnalysisRun)
        .filter(
            PRAnalysisRun.project_id == project_id,
            PRAnalysisRun.status.in_(pr_active_values),
        )
        .all()
    )
    for run in pr_runs:
        task_id = run.celery_task_id or run.baseline_task_id
        if task_id:
            try:
                celery_app.control.revoke(task_id, terminate=True, signal="SIGTERM")
                revoked += 1
            except Exception:
                pass
        run.status = PRAnalysisRunStatus.FAILED.value
        run.error_message = error_msg

    return revoked


def _cleanup_project_artifacts(org_id: int, project_id: int) -> bool:
    """Remove workspace files for a project. Returns True if anything was cleaned."""
    settings = get_settings()
    project_dir = os.path.join(settings.UPLOAD_DIR, f"org_{org_id}", "projects", str(project_id))
    if os.path.isdir(project_dir):
        try:
            shutil.rmtree(project_dir)
            logger.info("Cleaned artifacts for project %s (org %s)", project_id, org_id)
            return True
        except Exception as exc:
            logger.warning("Failed to clean artifacts for project %s: %s", project_id, exc)
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Project CRUD
# ─────────────────────────────────────────────────────────────────────────────


@router.get("")
async def list_projects(
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """List all active projects for the user's organization.

    Each project now includes ``any_in_progress`` — true when at least one
    PR analysis (or a baseline building for this project) is currently running.
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    active_status_values = [s.value for s in ACTIVE_STATUSES]
    baseline_active_status_values = [
        BaselineRunStatus.PENDING.value,
        BaselineRunStatus.IN_PROGRESS.value,
    ]

    with get_db_session() as db:
        repo = ProjectRepository(db)
        projects = repo.list_for_org(org_id)  # returns active, archived, draft
        if projects:
            pids = [p.id for p in projects]
            # Auto-heal stale "running" PR + baseline rows after worker/server restarts.
            PRAnalysisService.reconcile_projects_active_runs(pids)
            PRAnalysisService.reconcile_projects_baseline_runs(pids, org_id=org_id)

        project_ids = [p.id for p in projects]

        repo_counts: dict[int, int] = {}
        pr_counts: dict[int, dict] = {}
        baseline_counts: dict[int, dict] = {}

        if project_ids:
            for pid, count in (
                db.query(
                    project_repositories.c.project_id,
                    func.count(project_repositories.c.repo_id),
                )
                .filter(project_repositories.c.project_id.in_(project_ids))
                .group_by(project_repositories.c.project_id)
                .all()
            ):
                repo_counts[int(pid)] = int(count or 0)

            pr_rows = (
                db.query(
                    PRAnalysisRun.project_id,
                    func.count(PRAnalysisRun.id).label("total"),
                    func.sum(
                        case(
                            (PRAnalysisRun.status.in_(active_status_values), 1),
                            else_=0,
                        )
                    ).label("active"),
                )
                .filter(PRAnalysisRun.project_id.in_(project_ids))
                .group_by(PRAnalysisRun.project_id)
                .all()
            )
            for pid, total, active in pr_rows:
                pr_counts[int(pid)] = {
                    "total": _coerce_int(total),
                    "active": _coerce_int(active),
                }

            baseline_rows = (
                db.query(
                    BaselineAnalysisRun.project_id,
                    func.count(BaselineAnalysisRun.id).label("total"),
                    func.sum(
                        case(
                            (BaselineAnalysisRun.status.in_(baseline_active_status_values), 1),
                            else_=0,
                        )
                    ).label("active"),
                )
                .filter(BaselineAnalysisRun.project_id.in_(project_ids))
                .group_by(BaselineAnalysisRun.project_id)
                .all()
            )
            for pid, total, active in baseline_rows:
                baseline_counts[int(pid)] = {
                    "total": _coerce_int(total),
                    "active": _coerce_int(active),
                }

        result = []
        for p in projects:
            rc = repo_counts.get(p.id, 0)
            pr_active = pr_counts.get(p.id, {}).get("active", 0)
            pr_total = pr_counts.get(p.id, {}).get("total", 0)
            baseline_active = baseline_counts.get(p.id, {}).get("active", 0)
            any_active = pr_active > 0 or baseline_active > 0
            result.append(
                _project_to_dict(
                    p,
                    rc,
                    any_in_progress=any_active,
                    pr_in_progress_count=pr_active,
                    pr_total_count=pr_total,
                    baseline_in_progress_count=baseline_active,
                )
            )
        return {"projects": result, "count": len(result)}


@router.post("", status_code=201)
async def create_project(
    body: CreateProjectRequest,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    slug = _slugify(body.name)

    with get_db_session() as db:
        repo = ProjectRepository(db)

        # Check for duplicate project name (case-insensitive) within the org.
        # Exclude archived, deleted, and draft projects — only active ones block.
        name_conflict = (
            db.query(Project)
            .filter(
                Project.org_id == org_id,
                func.lower(Project.name) == body.name.lower(),
                Project.status == "active",
            )
            .first()
        )
        if name_conflict:
            raise HTTPException(
                status_code=409,
                detail=f"A project named '{body.name}' already exists in this organization.",
            )

        existing = repo.get_by_slug(org_id, slug)
        if existing:
            slug = f"{slug}-{uuid.uuid4().hex[:6]}"

        initial_status = "draft" if body.draft else "active"
        project = Project(
            org_id=org_id,
            name=body.name,
            slug=slug,
            description=body.description,
            environment=body.environment,
            status=initial_status,
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        return _project_to_dict(project)


@router.get("/{project_id}")
async def get_project(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    active_status_values = [s.value for s in ACTIVE_STATUSES]
    baseline_active_status_values = [
        BaselineRunStatus.PENDING.value,
        BaselineRunStatus.IN_PROGRESS.value,
    ]

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        PRAnalysisService.reconcile_project_active_runs(project_id)
        PRAnalysisService.reconcile_project_baseline_runs(project_id, org_id=org_id)
        repos = (
            db.query(OrgRepository)
            .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
            .filter(project_repositories.c.project_id == project.id)
            .all()
        )

        pr_total_raw = (
            db.query(func.count(PRAnalysisRun.id)).filter(PRAnalysisRun.project_id == project_id).scalar()
        ) or 0
        pr_in_progress_raw = (
            db.query(func.count(PRAnalysisRun.id))
            .filter(
                PRAnalysisRun.project_id == project_id,
                PRAnalysisRun.status.in_(active_status_values),
            )
            .scalar()
        ) or 0
        baseline_in_progress_raw = (
            db.query(func.count(BaselineAnalysisRun.id))
            .filter(
                BaselineAnalysisRun.project_id == project_id,
                BaselineAnalysisRun.status.in_(baseline_active_status_values),
            )
            .scalar()
        ) or 0
        pr_total = _coerce_int(pr_total_raw)
        pr_in_progress = _coerce_int(pr_in_progress_raw)
        baseline_in_progress = _coerce_int(baseline_in_progress_raw)

        # Count runtime configs on disk (needed for draft resume step detection)
        config_dir = _org_project_dir(org_id, project_id, "runtime-configs")
        runtime_config_count = 0
        if os.path.isdir(config_dir):
            runtime_config_count = sum(1 for f in os.listdir(config_dir) if f != "_status.json")

        result = _project_to_dict(
            project,
            len(repos),
            repos,
            any_in_progress=(pr_in_progress > 0 or baseline_in_progress > 0),
            pr_in_progress_count=pr_in_progress,
            pr_total_count=pr_total,
            baseline_in_progress_count=baseline_in_progress,
        )
        result["runtime_config_count"] = runtime_config_count
        return result


@router.patch("/{project_id}")
async def update_project(
    project_id: int,
    body: UpdateProjectRequest,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        if body.name is not None and body.name != project.name:
            # Check for duplicate project name (case-insensitive), excluding self and non-active
            name_conflict = (
                db.query(Project)
                .filter(
                    Project.org_id == org_id,
                    Project.id != project_id,
                    func.lower(Project.name) == body.name.lower(),
                    Project.status == "active",
                )
                .first()
            )
            if name_conflict:
                raise HTTPException(
                    status_code=409,
                    detail=f"A project named '{body.name}' already exists in this organization.",
                )
            project.name = body.name
            new_slug = _slugify(body.name)
            # Handle slug collision (same as create_project)
            if new_slug != project.slug:
                collision = (
                    db.query(Project)
                    .filter(Project.org_id == org_id, Project.slug == new_slug, Project.id != project_id)
                    .first()
                )
                if collision:
                    new_slug = f"{new_slug}-{uuid.uuid4().hex[:6]}"
            project.slug = new_slug
        if body.description is not None:
            project.description = body.description
        if body.environment is not None:
            project.environment = body.environment if body.environment != "" else None
        if body.status is not None:
            project.status = body.status

        db.commit()
        db.refresh(project)
        return _project_to_dict(project)


@router.delete("/{project_id}", status_code=200)
async def delete_project(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_delete,
):
    """Soft-delete a project.

    Running analysis tasks are revoked first. The project row is kept in the
    database with status="deleted" so auditing and billing data are preserved.
    Workspace artifact files are removed from disk.
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        tasks_revoked = _revoke_project_tasks(db, project_id)
        project.status = "deleted"
        db.commit()

    artifacts_cleaned = _cleanup_project_artifacts(org_id, project_id)
    return {
        "ok": True,
        "project_id": project_id,
        "tasks_revoked": tasks_revoked,
        "artifacts_cleaned": artifacts_cleaned,
    }


@router.put("/{project_id}/repos")
async def upsert_repos(
    project_id: int,
    body: UpsertReposRequest,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    """Upsert repository associations for a project."""
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        # Resolve or create every submitted repo, updating metadata as needed.
        repos_to_link: list[OrgRepository] = []
        for repo_data in body.repos:
            repo: OrgRepository | None = None
            repo_id = repo_data.get("repo_id")
            if repo_id:
                repo = (
                    db.query(OrgRepository)
                    .filter(OrgRepository.id == repo_id, OrgRepository.organization_id == org_id)
                    .first()
                )

            if not repo and repo_data.get("full_name"):
                repo = (
                    db.query(OrgRepository)
                    .filter(OrgRepository.organization_id == org_id, OrgRepository.full_name == repo_data["full_name"])
                    .first()
                )

            ext_id = str(repo_data.get("external_id") or repo_data.get("id") or "")
            provider = repo_data.get("provider", "github")
            if not repo and ext_id:
                repo = (
                    db.query(OrgRepository)
                    .filter(
                        OrgRepository.organization_id == org_id,
                        OrgRepository.provider == provider,
                        OrgRepository.external_id == ext_id,
                    )
                    .first()
                )

            # The GitHub App installation that owns this repo. Persisting it lets
            # multi-org installs resolve the correct token later (PR listing,
            # clone). Without it, token resolution falls back to the first
            # installation and unrelated repos 404.
            installation_id = repo_data.get("installation_id")

            if not repo and (repo_data.get("full_name") or repo_data.get("name")):
                full_name = repo_data.get("full_name") or repo_data.get("name", "")
                owner_info = repo_data.get("owner", "")
                owner_login = owner_info.get("login", "") if isinstance(owner_info, dict) else str(owner_info)
                repo = OrgRepository(
                    organization_id=org_id,
                    provider=provider,
                    external_id=ext_id or full_name,
                    owner=owner_login or (full_name.split("/")[0] if "/" in full_name else ""),
                    name=repo_data.get("name") or full_name.split("/")[-1],
                    full_name=full_name,
                    visibility="private" if repo_data.get("private") else "public",
                    default_branch=repo_data.get("default_branch", "main"),
                    status="active",
                    provider_metadata=({"installation_id": installation_id} if installation_id else None),
                )
                db.add(repo)
                db.flush()

            if repo:
                if repo_data.get("default_branch"):
                    repo.default_branch = repo_data["default_branch"]
                if installation_id:
                    repo.provider_metadata = {
                        **(repo.provider_metadata or {}),
                        "installation_id": installation_id,
                    }
                repos_to_link.append(repo)

        # Replace this project's repo list via the join table.
        # SQLAlchemy only touches rows where project_id = this project, so
        # repos shared with other projects are left untouched in those projects.
        project.repositories = repos_to_link
        db.commit()
        return {"ok": True, "linked_repos": len(repos_to_link)}


# ─────────────────────────────────────────────────────────────────────────────
# Runtime configs
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/{project_id}/runtime-configs")
async def list_runtime_configs(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    config_dir = _org_project_dir(org_id, project_id, "runtime-configs")
    if not os.path.isdir(config_dir):
        return {"configs": [], "count": 0}

    status_path = os.path.join(config_dir, "_status.json")
    statuses = {}
    if os.path.isfile(status_path):
        try:
            with open(status_path) as sf:
                statuses = json.load(sf)
        except Exception:
            pass

    hashes_path = os.path.join(config_dir, "_hashes.json")
    hashes: dict[str, str] = {}
    if os.path.isfile(hashes_path):
        try:
            with open(hashes_path) as hf:
                hashes = json.load(hf)
        except Exception:
            pass

    configs = []
    idx = 0
    for fname in sorted(os.listdir(config_dir)):
        if fname.startswith("_"):
            continue
        fpath = os.path.join(config_dir, fname)
        if os.path.isfile(fpath):
            configs.append(
                {
                    "id": idx,
                    "filename": fname,
                    "size": os.path.getsize(fpath),
                    "doc_status": statuses.get(fname, "active"),
                    "content_hash": hashes.get(fname),
                }
            )
            idx += 1
    return {"configs": configs, "count": len(configs)}


@router.post("/{project_id}/runtime-configs", status_code=201)
async def upload_runtime_config(
    project_id: int,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    config_dir = _org_project_dir(org_id, project_id, "runtime-configs")
    os.makedirs(config_dir, exist_ok=True)

    content = await file.read()
    content_hash = hashlib.sha256(content).hexdigest()

    # Check for duplicate content via the persisted hash map
    hashes_path = os.path.join(config_dir, "_hashes.json")
    hashes: dict[str, str] = {}
    if os.path.isfile(hashes_path):
        try:
            with open(hashes_path) as hf:
                hashes = json.load(hf)
        except Exception:
            pass

    for existing_name, existing_hash in hashes.items():
        if existing_hash == content_hash:
            raise HTTPException(
                status_code=409,
                detail=f"Duplicate: identical content already uploaded as '{existing_name}'",
            )

    dest = os.path.join(config_dir, file.filename or "config.txt")
    with open(dest, "wb") as f:
        f.write(content)

    # Persist the hash so future uploads and list responses can use it
    hashes[file.filename or "config.txt"] = content_hash
    try:
        with open(hashes_path, "w") as hf:
            json.dump(hashes, hf)
    except Exception:
        pass  # Non-fatal: dedup degrades gracefully if write fails

    return {"ok": True, "filename": file.filename, "size": len(content), "content_hash": content_hash}


@router.delete("/{project_id}/runtime-configs/{config_id}", status_code=204)
async def delete_runtime_config(
    project_id: int,
    config_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    config_dir = _org_project_dir(org_id, project_id, "runtime-configs")
    if not os.path.isdir(config_dir):
        raise HTTPException(status_code=404, detail="Config not found")

    files = sorted(os.listdir(config_dir))
    if config_id < 0 or config_id >= len(files):
        raise HTTPException(status_code=404, detail="Config not found")

    os.remove(os.path.join(config_dir, files[config_id]))


@router.patch("/{project_id}/repos/{repo_id}/branch")
async def update_repo_branch(
    project_id: int,
    repo_id: int,
    body: UpdateRepoBranchRequest,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
    _repo: dict = Depends(require_repo_access(repo_param="repo_id")),
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        repo = (
            db.query(OrgRepository)
            .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
            .filter(
                OrgRepository.id == repo_id,
                project_repositories.c.project_id == project_id,
                OrgRepository.organization_id == org_id,
            )
            .first()
        )
        if not repo:
            raise HTTPException(status_code=404, detail="Repository not found in project")
        repo.default_branch = body.default_branch
        db.commit()
        return {"ok": True, "default_branch": repo.default_branch}


class UpdateConfigStatusRequest(BaseModel):
    status: str


@router.patch("/{project_id}/runtime-configs/{config_id}/status")
async def update_config_status(
    project_id: int,
    config_id: int,
    body: UpdateConfigStatusRequest,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")
    if body.status not in ("active", "outdated", "archived"):
        raise HTTPException(status_code=422, detail="Status must be active, outdated, or archived")

    config_dir = _org_project_dir(org_id, project_id, "runtime-configs")
    if not os.path.isdir(config_dir):
        raise HTTPException(status_code=404, detail="Config not found")

    files = sorted(os.listdir(config_dir))
    real_files = [f for f in files if f != "_status.json"]
    if config_id < 0 or config_id >= len(real_files):
        raise HTTPException(status_code=404, detail="Config not found")

    status_path = os.path.join(config_dir, "_status.json")
    statuses = {}
    if os.path.isfile(status_path):
        with open(status_path) as f:
            statuses = json.load(f)

    statuses[real_files[config_id]] = body.status
    with open(status_path, "w") as f:
        json.dump(statuses, f)

    return {"ok": True, "filename": real_files[config_id], "status": body.status}


# ─────────────────────────────────────────────────────────────────────────────
# Baseline analysis run (hardened with concurrency guard)
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/{project_id}/run")
async def run_analysis(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    """Trigger a baseline analysis run.

    Guarded by a Redis distributed lock so concurrent clicks / multiple users
    cannot spawn duplicate baseline analyses for the same project.
    Returns 409 if a baseline analysis is already running.
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        repos = (
            db.query(OrgRepository)
            .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
            .filter(project_repositories.c.project_id == project_id)
            .all()
        )
        if not repos:
            raise HTTPException(status_code=400, detail="No repositories linked to this project")

    # Redis lock prevents a double-click / concurrent HTTP requests from racing
    # past the dedup check inside dispatch_baseline_analysis.
    lock_key = _BASELINE_LOCK_KEY.format(project_id=project_id)
    try:
        with redis_lock(lock_key, timeout=60, blocking_timeout=0):
            from tasks.pr_analysis_tasks import TASK_DISPATCH_PENDING_PR_ANALYSES

            dispatch = PRAnalysisService.dispatch_baseline_analysis(
                org_id=org_id,
                project_id=project_id,
                chain_next=TASK_DISPATCH_PENDING_PR_ANALYSES,
                chain_kwargs={"org_id": org_id, "project_id": project_id},
            )

            if dispatch.get("existing"):
                raise HTTPException(
                    status_code=409,
                    detail="A baseline analysis is already running for this project. Please wait.",
                )

            if not dispatch.get("ok"):
                logger.error(
                    "Celery dispatch failed for baseline analysis project %s: %s",
                    project_id,
                    dispatch.get("error"),
                )
                raise HTTPException(
                    status_code=503,
                    detail="Analysis queue unavailable. Please try again shortly.",
                )

            logger.info(
                "Baseline analysis dispatched for project %s — job %s",
                project_id,
                dispatch["job_id"],
            )
            return {"ok": True, "job_id": dispatch["job_id"], "status": "queued"}

    except LockNotAcquired:
        raise HTTPException(
            status_code=409,
            detail="A baseline analysis is already running for this project. Please wait.",
        )


@router.get("/{project_id}/run/status")
async def get_baseline_run_status(
    project_id: int,
    job_id: str = Query(..., description="job_id returned from POST /run"),
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Poll baseline analysis status via Redis job cache.

    Returns the cached status if available, otherwise falls back to checking
    whether a baseline now exists in the DB (analysis may have completed
    before we could cache the result).
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

    # Check Redis cache first (written by the Celery task)
    from core.job_cache import get_cached_job_status

    cached = get_cached_job_status(job_id)
    if cached:
        return {
            "job_id": job_id,
            "state": cached.get("status", "UNKNOWN"),
            "progress": cached.get("progress", 0),
            "message": cached.get("message"),
        }

    # Fallback: check baseline_analysis_runs for this specific job_id first
    with get_db_session() as db:
        from database.models.baseline_run_models import BaselineAnalysisRun, BaselineRunStatus

        run = (
            db.query(BaselineAnalysisRun)
            .filter(BaselineAnalysisRun.project_id == project_id, BaselineAnalysisRun.job_id == job_id)
            .order_by(BaselineAnalysisRun.id.desc())
            .first()
        )
        if run:
            status_val = run.status
            if status_val in (BaselineRunStatus.COMPLETED.value, BaselineRunStatus.OUTDATED.value):
                return {"job_id": job_id, "state": "SUCCESS", "progress": 100, "message": None}
            if status_val == BaselineRunStatus.FAILED.value:
                return {
                    "job_id": job_id,
                    "state": "FAILED",
                    "progress": 0,
                    "message": run.error_message or "Analysis failed",
                }
            if status_val == BaselineRunStatus.IN_PROGRESS.value:
                return {"job_id": job_id, "state": "STARTED", "progress": 50, "message": "Analysis in progress"}

        # If no run record found for this job_id, check whether any baseline exists
        baseline = (
            db.query(ThreatModelBaseline)
            .filter(ThreatModelBaseline.project_id == project_id)
            .order_by(ThreatModelBaseline.version.desc())
            .first()
        )
        if baseline:
            return {"job_id": job_id, "state": "SUCCESS", "progress": 100, "message": None}

    return {"job_id": job_id, "state": "PENDING", "progress": 0, "message": None}


# ─────────────────────────────────────────────────────────────────────────────
# Standalone AutoFix (UI button)
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/{project_id}/autofix/run")
async def run_autofix(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    """Trigger standalone AutoFix from the UI (PR + auto-merge for Tier 1)."""
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        baseline = (
            db.query(ThreatModelBaseline)
            .filter(ThreatModelBaseline.project_id == project_id)
            .order_by(ThreatModelBaseline.version.desc())
            .first()
        )
        if not baseline or not baseline.finding_count:
            raise HTTPException(status_code=400, detail="No baseline findings available for AutoFix")

        repos = (
            db.query(OrgRepository)
            .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
            .filter(project_repositories.c.project_id == project_id)
            .all()
        )
        if not repos:
            raise HTTPException(status_code=400, detail="No repositories linked to this project")

    from services.autofix_run_service import autofix_lock_key, create_run
    from tasks.autofix_tasks import TASK_RUN_AUTOFIX_STANDALONE

    lock_key = autofix_lock_key(project_id)
    try:
        with redis_lock(lock_key, timeout=3600, blocking_timeout=0):
            job_id = create_run(project_id)
            if _celery is None:
                raise HTTPException(status_code=503, detail="Task queue unavailable")
            _celery.send_task(
                TASK_RUN_AUTOFIX_STANDALONE,
                args=[org_id, project_id, job_id],
                queue="analysis",
            )
            logger.info("AutoFix dispatched for project %s — job %s", project_id, job_id)
            return {"ok": True, "job_id": job_id, "status": "queued"}
    except LockNotAcquired:
        raise HTTPException(
            status_code=409,
            detail="AutoFix is already running for this project. Please wait.",
        )


class AutoFixRevertRequest(BaseModel):
    reason: Optional[str] = None


@router.post("/{project_id}/autofix/runs/{run_id}/findings/{finding_id}/revert")
async def revert_autofix_finding(
    project_id: int,
    run_id: str,
    finding_id: str,
    body: AutoFixRevertRequest = AutoFixRevertRequest(),
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    """Revert a Tier-1 auto-merged AutoFix finding by opening a revert PR."""
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

    # Resolve a GitHub client for the project.
    try:
        from project_analysis.Auto.github.client import GitHubClient
        from project_analysis.Auto.github.credentials import GitHubCredentialProvider
        from project_analysis.meta_orchestrator_agent import _ensure_autofix_workspace_env

        _ensure_autofix_workspace_env(project_id)

        async def _resolve_gh():
            repos = _repos_for_project(project_id)
            if not repos:
                return None
            repo = repos[0]
            full_name = repo.get("full_name", "")
            base_branch = repo.get("branch") or repo.get("default_branch") or "main"
            if not full_name:
                return None
            provider = GitHubCredentialProvider()
            credentials = await provider.get_credentials(org_id, full_name, base_branch)
            return GitHubClient(credentials)

        loop = __import__("asyncio").get_event_loop()
        gh_client = loop.run_until_complete(_resolve_gh())
    except Exception as exc:
        logger.warning("revert_autofix_finding: could not resolve GitHub client: %s", exc)
        gh_client = None

    from project_analysis.Auto.revert.service import AutoFixRevertService

    user_id = user.get("id") or user.get("user_id") or 0
    requested_by = str(user.get("username") or user.get("email") or user_id)

    result = AutoFixRevertService.revert_tier1_autofix(
        run_id=run_id,
        finding_id=finding_id,
        org_id=org_id,
        project_id=project_id,
        requested_by=requested_by,
        reason=body.reason,
        gh_client=gh_client,
    )

    if result.status.value in ("failed",):
        status_code = 400
        # Return 409 for already_reverted so clients can distinguish.
        if result.error_code in ("run_not_found", "finding_not_found"):
            status_code = 404
        raise HTTPException(status_code=status_code, detail=result.message)

    return result.to_api_dict()


def _repos_for_project(project_id: int) -> list:
    """Return OrgRepository rows for *project_id* (or empty list on DB miss)."""
    try:
        with get_db_session() as db:
            return (
                db.query(OrgRepository)
                .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
                .filter(project_repositories.c.project_id == project_id)
                .all()
            )
    except Exception:
        return []


@router.get("/{project_id}/autofix/status")
async def get_autofix_status(
    project_id: int,
    job_id: Optional[str] = Query(None, description="job_id returned from POST /autofix/run"),
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Poll standalone AutoFix run status."""
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

    from services.autofix_run_service import get_run_status

    return get_run_status(project_id, job_id)


# ─────────────────────────────────────────────────────────────────────────────
# Baseline (DB-backed)
# ─────────────────────────────────────────────────────────────────────────────


# _normalize_threat_model_for_response is imported from api.v1.normalizers above.


def _baseline_to_dict(b: ThreatModelBaseline) -> dict:
    return {
        "id": b.id,
        "version": b.version,
        "architecture_mermaid": b.architecture_mermaid,
        "threat_model": _normalize_threat_model_for_response(b.threat_model_json),
        "finding_count": b.finding_count,
        "base_branch": b.base_branch,
        "created_by": b.created_by,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def _baseline_findings(threat_model: dict | None) -> list[dict]:
    if not isinstance(threat_model, dict):
        return []
    candidates = threat_model.get("findings")
    if not candidates:
        nested = threat_model.get("validated_deduplicated_threat_model")
        if isinstance(nested, dict):
            candidates = nested.get("findings")
    if not isinstance(candidates, list):
        return []
    return [_flatten_finding_for_latest(item) for item in candidates if isinstance(item, dict)]


def _flatten_finding_for_latest(finding: dict) -> dict:
    item = dict(finding)
    locations = item.get("locations") if isinstance(item.get("locations"), list) else []
    primary_location = next((loc for loc in locations if isinstance(loc, dict)), {})
    file_value = (
        item.get("file") or item.get("file_path") or primary_location.get("file") or primary_location.get("path")
    )
    if file_value and not item.get("file"):
        item["file"] = file_value
    line_value = item.get("line") or item.get("line_number") or primary_location.get("line")
    if not line_value and isinstance(primary_location.get("lines"), str):
        line_value = primary_location["lines"].split("-", 1)[0]
    if line_value and not item.get("line"):
        item["line"] = line_value
    cwe_value = item.get("cwe") or item.get("cwe_id")
    cwes = item.get("cwes") if isinstance(item.get("cwes"), list) else []
    if not cwe_value and cwes:
        first_cwe = cwes[0]
        cwe_value = first_cwe.get("id") if isinstance(first_cwe, dict) else first_cwe
    if cwe_value and not item.get("cwe"):
        item["cwe"] = cwe_value
    return item


@router.get("/{project_id}/results/latest")
async def get_latest_result(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        results_dir = _org_project_dir(org_id, project_id, "results")
        if os.path.isdir(results_dir):
            result_files = sorted(
                [f for f in os.listdir(results_dir) if f.endswith(".json")],
                reverse=True,
            )
            if result_files:
                with open(os.path.join(results_dir, result_files[0])) as f:
                    return {"result": json.load(f), "source": "filesystem"}

        # The filesystem result store is legacy and is no longer populated by
        # the baseline pipeline (results land in ThreatModelBaseline). Fall
        # back to the DB baseline so this endpoint reflects the real analysis
        # instead of returning a misleading null when a baseline exists.
        baseline = (
            db.query(ThreatModelBaseline)
            .filter(ThreatModelBaseline.project_id == project_id)
            .order_by(ThreatModelBaseline.version.desc())
            .first()
        )
        if baseline is None:
            return {"result": None}

        baseline_dict = _baseline_to_dict(baseline)
        return {
            "result": {
                **baseline_dict,
                "sca_result": baseline.sca_result_json,
                "findings": _baseline_findings(baseline.threat_model_json),
            },
            "source": "baseline",
        }


@router.get("/{project_id}/baseline/latest")
def get_latest_baseline(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Return the latest threat model baseline from DB."""
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        baseline = (
            db.query(ThreatModelBaseline)
            .filter(ThreatModelBaseline.project_id == project_id)
            .order_by(ThreatModelBaseline.version.desc())
            .first()
        )
        if not baseline:
            return {"baseline": None}
        return {"baseline": _baseline_to_dict(baseline)}


# ─────────────────────────────────────────────────────────────────────────────
# PR Analysis — new endpoints
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/{project_id}/prs")
def list_pr_runs(
    project_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    status: Optional[str] = None,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """List all PR analysis tracking rows for a project.

    Includes NOT_RUN, PENDING_BASELINE, IN_PROGRESS, COMPLETED, FAILED,
    OUTDATED, MERGED, and DISCARDED entries so the UI has a full picture.
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    active_status_values = [s.value for s in ACTIVE_STATUSES]
    PRAnalysisService.reconcile_project_active_runs(project_id)

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        q = _query_latest_pr_runs(db, project_id, status_filter=status)
        total = q.count()
        runs = q.order_by(PRAnalysisRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()

        any_in_progress = (
            db.query(PRAnalysisRun)
            .filter(
                PRAnalysisRun.project_id == project_id,
                PRAnalysisRun.status.in_(active_status_values),
            )
            .count()
        ) > 0

        return {
            "prs": [_run_to_dict(r, db) for r in runs],
            "total": total,
            "page": page,
            "page_size": page_size,
            "any_in_progress": any_in_progress,
        }


@router.get("/{project_id}/prs/status")
def get_prs_status(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Lightweight polling endpoint — returns only status fields, no JSON blobs.

    Designed for 5-second polling intervals from the frontend.
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    active_status_values = [s.value for s in ACTIVE_STATUSES]
    PRAnalysisService.reconcile_project_active_runs(project_id)

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        runs = _query_latest_pr_runs(db, project_id).all()
        any_in_progress = any(r.status in active_status_values for r in runs)

        return {
            "prs": [_run_status_dict(r, db) for r in runs],
            "any_in_progress": any_in_progress,
        }


@router.get("/{project_id}/live-prs")
async def list_live_prs(
    project_id: int,
    state: str = Query("open", regex="^(open|closed|all)$"),
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Fetch open PRs live from the VCS provider and merge with analysis status.

    Provider-agnostic: delegates to whichever VCS plugin (GitHub, Azure DevOps,
    …) is connected for this org. The outer project route stays completely
    unaware of the underlying provider.

    Each item in ``prs`` contains the normalised fields from the plugin
    (``number``, ``title``, ``author``, ``html_url``, ``head_sha``,
    ``base_branch``, ``repo_full_name``, …) plus:

    ``analysis_status``
        Current ``PRAnalysisRunStatus`` value, or ``"NOT_RUN"`` when no
        tracking row exists yet.
    ``analysis_run``
        The full tracking row dict (same shape as ``GET /{id}/prs``), or
        ``null`` when no row exists.
    ``can_trigger``
        ``True`` when a new analysis can be triggered right now.
    """
    from services.vcs_integration_service import VCSIntegrationService

    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        linked_repos = (
            db.query(OrgRepository)
            .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
            .filter(project_repositories.c.project_id == project_id)
            .all()
        )

        if not linked_repos:
            return {
                "prs": [],
                "any_in_progress": False,
                "vcs_configured": False,
                "vcs_connected": False,
                "repos_checked": [],
            }

        latest_runs = _query_latest_pr_runs(db, project_id).all()
        run_index: dict = {(r.repo_full_name, r.pr_number): r for r in latest_runs}
        active_status_values = [s.value for s in ACTIVE_STATUSES]
        terminal_statuses = {
            PRAnalysisRunStatus.COMPLETED.value,
            PRAnalysisRunStatus.COMPLETED_WITH_WARNINGS.value,
            PRAnalysisRunStatus.MERGED.value,
        }

    # Check if a VCS plugin has valid credentials before trying to fetch PRs.
    # This lets the frontend distinguish "no open PRs" from "VCS not connected".
    vcs_token = await VCSIntegrationService.get_valid_token(org_id)
    vcs_connected = vcs_token is not None

    # Fetch live PRs from VCS (outside the DB session — network I/O)
    all_live_prs: list = []
    repos_checked: list = []
    # Per-repo fetch failures so the UI can distinguish "no open PRs" from
    # "couldn't reach this repo" (e.g. wrong GitHub App installation in a
    # multi-org setup → 404). Previously these were swallowed and the repo
    # silently showed zero PRs.
    repo_errors: list = []

    for repo in linked_repos:
        repos_checked.append(repo.full_name)
        try:
            # NOTE: ``repo.full_name`` is ``owner/name`` — the plugin's
            # ``list_pull_requests(owner, repo)`` expects *just the repo name*
            # (not the owner prefix) and constructs ``repos/{owner}/{repo}``
            # itself.  Passing ``full_name`` here duplicated the owner segment
            # and produced 404s like ``repos/owner/owner/repo/pulls``.
            prs = await VCSIntegrationService.list_pull_requests(
                org_id=org_id,
                owner=repo.owner,
                repo=repo.name,
                state=state,
            )
            all_live_prs.extend(prs)
        except Exception as exc:
            logger.warning(
                "live-prs: failed to fetch PRs for repo %s (org %s): %s",
                repo.full_name,
                org_id,
                exc,
            )
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code == 404:
                message = (
                    "Repository not found for the connected GitHub App installation. "
                    "Verify the App is installed on this org and grants access to this repo."
                )
            elif status_code in (401, 403):
                message = "Access denied by the provider for this repository."
            else:
                message = "Failed to fetch pull requests for this repository."
            repo_errors.append({"repo_full_name": repo.full_name, "error": message})

    # Merge live PR data with stored analysis status
    merged: list = []
    any_in_progress = False

    with get_db_session() as db:
        for pr in all_live_prs:
            pr_number = pr.get("number")
            repo_full_name = pr.get("repo_full_name", "")
            run = run_index.get((repo_full_name, pr_number))
            live_head = pr.get("head_sha")

            if run:
                analysis_status = run.status
                analysis_run = _run_to_dict(run, db)
                enrich = _run_enrichment(db, run)
                can_ok, _reason = PRAnalysisService.can_trigger(run, head_sha=live_head)
                if analysis_status in terminal_statuses:
                    if live_head and run.head_sha and live_head == run.head_sha:
                        can_trigger_flag = False
                    elif (not live_head or not run.head_sha) and run.assessment_id:
                        can_trigger_flag = False
                    else:
                        can_trigger_flag = can_ok
                else:
                    can_trigger_flag = can_ok
            else:
                analysis_status = PRAnalysisRunStatus.NOT_RUN.value
                analysis_run = None
                enrich = {
                    "artifact_present": False,
                    "analysis_quality": "failed",
                    "recommendation_action": None,
                    "error_message": None,
                }
                can_trigger_flag = True

            if analysis_status in active_status_values:
                any_in_progress = True

            merged.append(
                {
                    **pr,
                    "analysis_status": analysis_status,
                    "analysis_run": analysis_run,
                    "can_trigger": can_trigger_flag,
                    **enrich,
                }
            )

    # Sort: active analyses first, then by PR number desc
    def _sort_key(item: dict) -> tuple:
        active = item["analysis_status"] in active_status_values
        return (not active, -(item.get("number") or 0))

    merged.sort(key=_sort_key)

    return {
        "prs": merged,
        "any_in_progress": any_in_progress,
        "vcs_configured": True,
        "vcs_connected": vcs_connected,
        "repos_checked": repos_checked,
        "repo_errors": repo_errors,
    }


@router.post("/{project_id}/prs/{pr_number}/analyze", status_code=202)
async def trigger_pr_analysis(
    project_id: int,
    pr_number: int,
    body: TriggerPRAnalysisRequest,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    """Trigger PR analysis from the platform UI.

    Validates:
    - Not already IN_PROGRESS or PENDING_BASELINE (409)
    - Not already COMPLETED with the same commit SHA (409)

    Then either:
    - Dispatches PR analysis directly (baseline exists) → returns IN_PROGRESS
    - Dispatches baseline first via ChainableTask chain → returns PENDING_BASELINE
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

    # Check existing run state (scoped to this repo so a same-numbered PR in
    # another repo of the project does not gate this one).
    existing_run = PRAnalysisService.get_run(project_id, pr_number, repo_full_name=body.repo_full_name)
    allowed, reason = PRAnalysisService.can_trigger(existing_run, body.head_sha)
    if not allowed:
        raise HTTPException(status_code=409, detail=reason)

    result = PRAnalysisService.dispatch_pr_analysis(
        project_id=project_id,
        pr_number=pr_number,
        org_id=org_id,
        pr_url=body.pr_url,
        pr_title=body.pr_title,
        pr_author=body.pr_author,
        repo_full_name=body.repo_full_name,
        base_branch=body.base_branch,
        head_sha=body.head_sha,
    )

    if not result.get("ok"):
        raise HTTPException(status_code=503, detail=result.get("error", "Dispatch failed"))

    return {
        "ok": True,
        "pr_number": pr_number,
        "status": result.get("status"),
        "celery_task_id": result.get("celery_task_id"),
        "baseline_task_id": result.get("baseline_task_id"),
    }


@router.post("/{project_id}/prs/{pr_number}/merge", status_code=202)
async def trigger_pr_merge(
    project_id: int,
    pr_number: int,
    repo_full_name: Optional[str] = Query(
        None, description="Disambiguates which repo's PR when the number is shared across repos"
    ),
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    """Manually trigger the post-merge flow for a PR (baseline update + re-queue).

    Useful when the GitHub webhook did not fire (e.g. local dev without ngrok).
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

    # Look up repo_full_name from the existing PR run (scoped when the caller
    # provides the repo to avoid cross-repo pr_number ambiguity).
    run = PRAnalysisService.get_run(project_id, pr_number, repo_full_name=repo_full_name)
    if not run:
        raise HTTPException(status_code=404, detail="No PR analysis run found for this PR")

    repo_full_name = run.repo_full_name
    if not repo_full_name:
        raise HTTPException(status_code=422, detail="PR run has no repo_full_name")

    from tasks.pr_analysis_tasks import handle_pr_merged

    handle_pr_merged.apply_async(
        kwargs={"org_id": org_id, "repo_full_name": repo_full_name, "pr_number": pr_number},
        queue="analysis",
    )

    return {"ok": True, "pr_number": pr_number, "message": "Post-merge flow queued"}


# ─────────────────────────────────────────────────────────────────────────────
# Legacy PR Analysis (PRThreatAssessment-based)
# ─────────────────────────────────────────────────────────────────────────────


def _assessment_to_dict(a: PRThreatAssessment) -> dict:
    drift = a.drift_json or {}
    # Prefer drift schema keys (added_findings/modified_findings) with fallback to legacy keys
    added = drift.get("added_findings") or drift.get("new_findings") or drift.get("findings") or []
    modified = drift.get("modified_findings") or []
    mitigated = drift.get("mitigated_findings") or []

    added_list = added if isinstance(added, list) else []
    modified_list = modified if isinstance(modified, list) else []
    mitigated_list = mitigated if isinstance(mitigated, list) else []

    return {
        "id": a.id,
        "pr_number": a.pr_number,
        "pr_url": a.pr_url,
        "repo_full_name": a.repo_full_name,
        "base_branch": a.base_branch,
        "baseline_version": a.baseline_version,
        "status": a.status,
        "recommendation_action": a.recommendation_action,
        # Counts — kept for backward compatibility with the UI
        "finding_count": len(added_list),
        "modified_finding_count": len(modified_list),
        "mitigated_count": len(mitigated_list),
        # Full finding details — title, description, severity, location, fix, etc.
        # Previously missing: the UI received only counts, not the actual findings.
        "findings": added_list,
        "modified_findings": modified_list,
        "mitigated_findings": mitigated_list,
        "head_sha": a.head_sha,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
    }


def _assessment_summary(a: PRThreatAssessment, pr_run_status: Optional[str] = None) -> dict:
    drift = a.drift_json or {}
    # Prefer drift schema keys (added_findings/modified_findings) with fallback to legacy keys
    new_findings = drift.get("added_findings") or drift.get("new_findings") or drift.get("findings") or []
    modified = drift.get("modified_findings") or []
    mitigated = drift.get("mitigated_findings") or []
    return {
        "id": a.id,
        "pr_number": a.pr_number,
        "pr_url": a.pr_url,
        "repo_full_name": a.repo_full_name,
        "base_branch": a.base_branch,
        "status": a.status,
        "pr_run_status": pr_run_status,
        "recommendation_action": a.recommendation_action,
        "new_finding_count": len(new_findings) if isinstance(new_findings, list) else 0,
        "modified_finding_count": len(modified) if isinstance(modified, list) else 0,
        "mitigated_count": len(mitigated) if isinstance(mitigated, list) else 0,
        "head_sha": a.head_sha,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


@router.get("/{project_id}/pr-analysis/prs")
def list_pr_analyses(
    project_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """List PR threat assessments for a project (newest first)."""
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        q = db.query(PRThreatAssessment).filter(PRThreatAssessment.project_id == project_id)
        if status:
            q = q.filter(PRThreatAssessment.status == status)

        total = q.count()
        assessments = (
            q.order_by(PRThreatAssessment.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
        )
        # Build a lookup of (repo_full_name, pr_number) -> run status so we can
        # surface merged/outdated state without conflating same-numbered PRs
        # across different repos in the project.
        pr_numbers = [a.pr_number for a in assessments]
        run_status_map: dict = {}
        if pr_numbers:
            latest_sq = latest_run_sequence_subquery(project_id)
            runs = (
                db.query(PRAnalysisRun)
                .join(
                    latest_sq,
                    (PRAnalysisRun.project_id == latest_sq.c.project_id)
                    & (PRAnalysisRun.repo_full_name == latest_sq.c.repo_full_name)
                    & (PRAnalysisRun.pr_number == latest_sq.c.pr_number)
                    & (PRAnalysisRun.run_sequence == latest_sq.c.max_seq),
                )
                .filter(
                    PRAnalysisRun.project_id == project_id,
                    PRAnalysisRun.pr_number.in_(pr_numbers),
                )
                .order_by(PRAnalysisRun.run_sequence.asc())
                .all()
            )
            # Later (higher run_sequence) rows overwrite earlier ones → latest status per key.
            run_status_map = {(r.repo_full_name, r.pr_number): r.status for r in runs}

        return {
            "assessments": [
                _assessment_summary(a, pr_run_status=run_status_map.get((a.repo_full_name, a.pr_number)))
                for a in assessments
            ],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.get("/{project_id}/pr-analysis/prs/{pr_number}")
def get_pr_analysis(
    project_id: int,
    pr_number: int,
    repo_full_name: Optional[str] = Query(
        None, description="Disambiguates which repo's PR when the number is shared across repos"
    ),
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        assessment_q = db.query(PRThreatAssessment).filter(
            PRThreatAssessment.project_id == project_id,
            PRThreatAssessment.pr_number == pr_number,
        )
        if repo_full_name:
            assessment_q = assessment_q.filter(PRThreatAssessment.repo_full_name == repo_full_name)
        assessment = assessment_q.order_by(PRThreatAssessment.created_at.desc()).first()
        if not assessment:
            raise HTTPException(status_code=404, detail="No assessment found for this PR")
        return {"assessment": _assessment_to_dict(assessment)}


@router.get("/{project_id}/pr-analysis/summary")
def pr_analysis_summary(
    project_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Aggregated PR analysis stats for the analytics dashboard."""
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        project = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

        total = db.query(func.count(PRThreatAssessment.id)).filter(PRThreatAssessment.project_id == project_id).scalar()

        by_action_rows = (
            db.query(PRThreatAssessment.recommendation_action, func.count())
            .filter(PRThreatAssessment.project_id == project_id)
            .group_by(PRThreatAssessment.recommendation_action)
            .all()
        )
        by_action = {str(action): count for action, count in by_action_rows}

        latest_baseline = (
            db.query(ThreatModelBaseline)
            .filter(ThreatModelBaseline.project_id == project_id)
            .order_by(ThreatModelBaseline.version.desc())
            .first()
        )

        recent = (
            db.query(PRThreatAssessment)
            .filter(PRThreatAssessment.project_id == project_id)
            .order_by(PRThreatAssessment.created_at.desc())
            .limit(20)
            .all()
        )

        return {
            "total_prs_analyzed": total,
            "by_action": by_action,
            "latest_baseline": {
                "version": latest_baseline.version,
                "finding_count": latest_baseline.finding_count,
                "created_at": latest_baseline.created_at.isoformat() if latest_baseline.created_at else None,
            }
            if latest_baseline
            else None,
            "recent_assessments": [_assessment_summary(a) for a in recent],
        }


# ─────────────────────────────────────────────────────────────────────────────
# Unified Runs tab endpoints
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/{project_id}/runs")
async def list_project_runs(
    project_id: int,
    category: str = Query("all", regex="^(all|pr|baseline)$"),
    q: str = Query("", max_length=200),
    status: List[str] = Query(default=[]),
    date_from: Optional[datetime] = Query(None),
    date_to: Optional[datetime] = Query(None),
    sort: str = Query("created_at_desc"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    latest_only: bool = Query(True),
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Unified paginated list of PR + baseline runs for a project.

    Supported ``sort`` values: ``created_at_desc``, ``created_at_asc``,
    ``started_at_desc``, ``started_at_asc``, ``duration_ms_desc``.

    Each row carries ``severity_counts``, ``duration_ms``, ``summary_line``,
    and type-specific metadata — everything the Runs tab needs without
    loading full threat-model JSON blobs.
    """
    from services.run_history_service import RunHistoryService

    org_id = user.get("org_id")
    with get_db_session() as db:
        proj = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")

        result = RunHistoryService.list_runs(
            db,
            project_id,
            category=category,
            q=q,
            statuses=list(status),
            date_from=date_from,
            date_to=date_to,
            sort=sort,
            limit=limit,
            offset=offset,
            latest_only=latest_only,
        )
    return result


@router.get("/{project_id}/runs/summary")
async def get_project_runs_summary(
    project_id: int,
    days: int = Query(30, ge=1, le=365),
    user: dict = Depends(get_current_user),
    _ctx=_proj_read,
):
    """Severity chip totals, status counts, and 7-day trend series.

    Used by the Runs tab summary strip and the executive dashboard
    run health widget.
    """
    from services.run_history_service import RunHistoryService

    org_id = user.get("org_id")
    with get_db_session() as db:
        proj = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")

        result = RunHistoryService.get_runs_summary(db, project_id, days=days)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# False-positive / dismiss endpoint
# ─────────────────────────────────────────────────────────────────────────────


class DismissFindingRequest(BaseModel):
    canonical_id: str
    file_path: str
    category: str
    description: str
    reason: str = "user_dismissed"
    note: Optional[str] = None


@router.post("/{project_id}/findings/dismiss")
async def dismiss_finding(
    project_id: int,
    body: DismissFindingRequest,
    user: dict = Depends(get_current_user),
    _ctx=_proj_write,
):
    """Mark a project analysis finding as a false positive.

    The finding's canonical_id and a content fingerprint are persisted in
    ``dismissed_findings``. On the next analysis run the finding will be
    suppressed before reaching the Verification Engine.

    The caller must supply ``file_path``, ``category``, and ``description``
    so the fingerprint can be computed server-side (guards against stale
    canonical_id after code moves).
    """
    from project_analysis.fp_memory import compute_fingerprint, save_dismissed

    org_id = user.get("org_id")
    user_id = str(user.get("id") or user.get("user_id") or "unknown")

    with get_db_session() as db:
        proj = db.query(Project).filter(Project.id == project_id, Project.org_id == org_id).first()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")

    if body.reason not in ("user_dismissed", "false_positive", "accepted_risk"):
        raise HTTPException(
            status_code=422,
            detail="reason must be one of: user_dismissed, false_positive, accepted_risk",
        )

    fingerprint = compute_fingerprint(body.file_path, body.category, body.description)
    save_dismissed(
        project_id=project_id,
        canonical_id=body.canonical_id,
        fingerprint=fingerprint,
        reason=body.reason,
        note=body.note,
        dismissed_by=user_id,
    )

    return {
        "status": "dismissed",
        "project_id": project_id,
        "canonical_id": body.canonical_id,
        "fingerprint": fingerprint,
        "reason": body.reason,
    }
