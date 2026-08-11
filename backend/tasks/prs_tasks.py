"""PRS background tasks for downstream platform surfaces."""

from __future__ import annotations

import logging
from typing import Any

from celery_app import celery
from core.config import get_settings
from core.redis_pool import LockNotAcquired, get_redis, redis_lock
from database.db import get_db_session
from database.models.pr_analysis_models import PRAnalysisRun, PRAnalysisRunStatus
from services.prs import PRSNotFoundError, PRSServiceError, render_pr_comment, run_sync
from services.vcs_comment_service import post_pr_issue_comment

logger = logging.getLogger(__name__)

TASK_RENDER_PRS_PR_COMMENT = "tasks.prs_tasks.render_prs_pr_comment"
TASK_SYNC_PROJECT_PRS_AFTER_BASELINE = "tasks.prs_tasks.sync_project_prs_after_baseline"

_COMMENT_DEDUP_TTL_S = 7 * 24 * 60 * 60


def _comment_dedup_key(*, org_id: int, repo_full_name: str, pr_number: int, head_sha: str | None) -> str:
    return f"prs:comment:{org_id}:{repo_full_name}:{pr_number}:{head_sha or 'unknown'}"


def _emit_prs_pr_comment_impl(
    *,
    org_id: int,
    project_id: int,
    repo_full_name: str,
    pr_number: int,
    base_branch: str,
    head_sha: str | None,
    comment_renderer: Any = render_pr_comment,
    comment_poster: Any = post_pr_issue_comment,
    redis_client: Any | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.PRS_PLATFORM_ENABLED or not settings.PRS_PLATFORM_TASKS_ENABLED:
        return {"ok": True, "status": "disabled"}
    if not settings.PRS_PLATFORM_PR_COMMENT_ENABLED:
        return {"ok": True, "status": "comment_disabled"}

    dedup_key = _comment_dedup_key(
        org_id=org_id,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        head_sha=head_sha,
    )
    redis_conn = redis_client or get_redis()
    if redis_conn.get(dedup_key):
        return {"ok": True, "status": "already_posted"}

    try:
        with redis_lock(f"{dedup_key}:lock", timeout=120, blocking_timeout=0):
            if redis_conn.get(dedup_key):
                return {"ok": True, "status": "already_posted"}
            rendered = run_sync(
                comment_renderer(
                    org_id=org_id,
                    project_id=str(project_id),
                    change_id=None,
                    repo_full_name=repo_full_name,
                    pr_number=pr_number,
                    base_branch=base_branch,
                    head_sha=head_sha,
                )
            )
            comment_poster(
                org_id,
                repo_full_name,
                pr_number,
                rendered.body,
                label="PRS readiness comment",
            )
            redis_conn.setex(dedup_key, _COMMENT_DEDUP_TTL_S, "1")
            logger.info(
                "prs.comment.posted project=%s repo=%s pr=%s head_sha=%s",
                project_id,
                repo_full_name,
                pr_number,
                head_sha or "-",
            )
            return {"ok": True, "status": "posted"}
    except LockNotAcquired:
        return {"ok": True, "status": "already_running"}
    except PRSNotFoundError as exc:
        logger.info(
            "prs.comment.not_ready project=%s repo=%s pr=%s error=%s",
            project_id,
            repo_full_name,
            pr_number,
            exc.detail,
        )
        return {"ok": False, "status": "not_ready", "error": exc.detail}
    except PRSServiceError as exc:
        logger.warning(
            "prs.comment.upstream_error project=%s repo=%s pr=%s error=%s",
            project_id,
            repo_full_name,
            pr_number,
            exc.detail,
        )
        return {"ok": False, "status": "upstream_error", "error": exc.detail}


@celery.task(
    name=TASK_RENDER_PRS_PR_COMMENT,
    queue="analysis",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    soft_time_limit=60,
    time_limit=90,
)
def render_prs_pr_comment(
    self,
    org_id: int,
    project_id: int,
    repo_full_name: str,
    pr_number: int,
    base_branch: str = "",
    head_sha: str | None = None,
) -> dict[str, Any]:
    retry_limit = max(0, int(get_settings().PRS_PLATFORM_COMMENT_RETRY_LIMIT))
    result = _emit_prs_pr_comment_impl(
        org_id=org_id,
        project_id=project_id,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        base_branch=base_branch,
        head_sha=head_sha,
    )
    if result.get("status") == "not_ready" and self.request.retries < min(self.max_retries, retry_limit):
        raise self.retry(countdown=60)
    return result


def _sync_project_prs_after_baseline_impl(
    *,
    org_id: int,
    project_id: int,
    max_prs: int = 20,
    dispatch_task: Any | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.PRS_PLATFORM_ENABLED or not settings.PRS_PLATFORM_TASKS_ENABLED:
        return {"ok": True, "status": "disabled"}
    if not settings.PRS_PLATFORM_BASELINE_SYNC_ENABLED:
        return {"ok": True, "status": "baseline_sync_disabled"}

    task_fn = dispatch_task or render_prs_pr_comment
    with get_db_session() as session:
        rows = (
            session.query(PRAnalysisRun)
            .filter(
                PRAnalysisRun.project_id == project_id,
                PRAnalysisRun.status.in_(
                    [
                        PRAnalysisRunStatus.COMPLETED.value,
                        PRAnalysisRunStatus.OUTDATED.value,
                    ]
                ),
            )
            .order_by(PRAnalysisRun.updated_at.desc())
            .limit(max_prs)
            .all()
        )

    dispatched = 0
    for row in rows:
        if not row.repo_full_name or not row.pr_number:
            continue
        try:
            task_fn.apply_async(
                kwargs={
                    "org_id": org_id,
                    "project_id": project_id,
                    "repo_full_name": row.repo_full_name,
                    "pr_number": row.pr_number,
                    "base_branch": row.base_branch or "",
                    "head_sha": row.latest_head_sha or row.head_sha,
                },
                queue="analysis",
            )
            dispatched += 1
        except Exception as exc:
            logger.warning(
                "prs.baseline_sync.dispatch_failed project=%s pr=%s error=%s",
                project_id,
                row.pr_number,
                exc,
            )
    logger.info(
        "prs.baseline_sync.dispatched project=%s count=%s",
        project_id,
        dispatched,
    )
    return {"ok": True, "status": "queued", "dispatched": dispatched}


@celery.task(
    name=TASK_SYNC_PROJECT_PRS_AFTER_BASELINE,
    queue="analysis",
    bind=True,
    max_retries=1,
    default_retry_delay=30,
    soft_time_limit=60,
    time_limit=90,
)
def sync_project_prs_after_baseline(
    self,
    org_id: int,
    project_id: int,
    max_prs: int = 20,
) -> dict[str, Any]:
    return _sync_project_prs_after_baseline_impl(
        org_id=org_id,
        project_id=project_id,
        max_prs=max_prs,
    )
