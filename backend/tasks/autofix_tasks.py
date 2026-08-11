"""Celery tasks for UI-triggered standalone AutoFix runs."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded

from celery_app import celery
from core.redis_pool import get_redis
from database.db import get_db_session
from database.models.autofix_run_models import AutoFixRun, AutoFixRunStatus
from database.models.organization_models import OrgRepository
from database.models.threat_model_models import ThreatModelBaseline
from project_analysis.Auto.github.client import GitHubClient
from project_analysis.Auto.github.credentials import GitHubCredentialProvider
from project_analysis.Auto.sla_config import AutoFixSLAConfig
from project_analysis.meta_orchestrator_agent import (
    _ensure_autofix_workspace_env,
)
from project_analysis.workspace import analysis_root
from services.autofix_chat_notify import (
    notify_autofix_completed_sync,
    notify_autofix_interactive_sync,
)
from services.autofix_run_service import (
    collect_merge_shas_from_report,
    collect_tier2_pending_ids,
    load_run_result,
    log_audit,
    mark_completed,
    mark_completed_merge_pending_ci,
    mark_failed,
    mark_running,
    mark_timeout_partial,
)

logger = logging.getLogger(__name__)

TASK_RUN_AUTOFIX_STANDALONE = "tasks.autofix_tasks.run_autofix_standalone"
TASK_APPLY_TIER2_AUTOFIX = "tasks.autofix_tasks.apply_tier2_autofix"
TASK_REVERT_AUTOFIX_MERGES = "tasks.autofix_tasks.revert_autofix_merges"
TASK_RETRY_QUEUED_MERGE = "tasks.autofix_tasks.retry_queued_merge"
TASK_CLEANUP_MERGE_QUEUE = "tasks.autofix_tasks.cleanup_merge_queue"

_REVERT_TTL_HOURS = 6


def _get_or_create_event_loop():
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError
        return loop
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop


def _load_baseline_findings(project_id: int) -> dict[str, Any]:
    with get_db_session() as db:
        baseline = (
            db.query(ThreatModelBaseline)
            .filter(ThreatModelBaseline.project_id == project_id)
            .order_by(ThreatModelBaseline.version.desc())
            .first()
        )
        if not baseline:
            raise ValueError("No threat model baseline found for project")
        tm = baseline.threat_model_json or {}
        findings = tm.get("findings") or []
        if not findings:
            inner = tm.get("validated_deduplicated_threat_model")
            if isinstance(inner, dict):
                findings = inner.get("findings") or []
        if not findings:
            raise ValueError("Baseline has no findings")
        return {"findings": findings, "baseline_version": baseline.version}


def _repos_for_project(project_id: int) -> list[dict[str, Any]]:
    with get_db_session() as db:
        from database.models.project_models import project_repositories

        rows = (
            db.query(OrgRepository)
            .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
            .filter(project_repositories.c.project_id == project_id)
            .all()
        )
        return [
            {
                "full_name": r.full_name,
                "branch": r.default_branch or "main",
                "default_branch": r.default_branch or "main",
            }
            for r in rows
        ]


def _brain_autofix_enabled() -> bool:
    try:
        from services.brain_bridge.flags import flags

        return bool(getattr(flags, "autofix", False))
    except Exception:
        return False


def _run_brain_coro_sync(coro):
    """Run a short Brain coroutine from sync task/worker code."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _build_autofix_brain_context_sync(
    loop,
    *,
    org_id: int,
    project_id: int,
    findings: list[dict[str, Any]],
    repos: list[dict[str, Any]],
) -> dict[str, dict]:
    if not _brain_autofix_enabled():
        return {}
    try:
        from services.brain_bridge.autofix_context import build_autofix_brain_context

        result = loop.run_until_complete(
            build_autofix_brain_context(
                org_id=org_id,
                project_id=project_id,
                findings=findings,
                repos=repos,
            )
        )
        return result if isinstance(result, dict) else {}
    except Exception as exc:
        logger.info(
            "AutoFix Brain context unavailable; continuing without it project_id=%s: %s",
            project_id,
            type(exc).__name__,
        )
        return {}


def _finding_key_candidates(finding: dict[str, Any], index: int) -> tuple[str, ...]:
    return tuple(
        candidate
        for candidate in (
            str(finding.get("id") or ""),
            str(finding.get("finding_id") or ""),
            f"finding_{index}",
            f"finding_{index + 1}",
        )
        if candidate
    )


def _has_source_hint(finding: dict[str, Any]) -> bool:
    if str(finding.get("file_path") or finding.get("affected_file") or finding.get("source_file") or "").strip():
        return True
    affected = finding.get("affected_files")
    if isinstance(affected, list) and any(str(item or "").strip() for item in affected):
        return True
    for loc in finding.get("locations") or []:
        if isinstance(loc, dict) and str(loc.get("file") or "").strip():
            return True
    return False


def _qualify_brain_related_file(path: Any, repo_full_names: list[str]) -> str:
    raw = str(path or "").replace("\\", "/").strip().strip("/")
    if not raw:
        return ""
    if "/codebase/" in raw:
        repo_hint, suffix = raw.split("/codebase/", 1)
        repo_hint = repo_hint.strip("/")
        suffix = suffix.strip("/")
        if repo_hint and suffix:
            for full_name in repo_full_names:
                if full_name.endswith(f"/{repo_hint}") or full_name.split("/")[-1] == repo_hint:
                    return f"{full_name}/codebase/{suffix}"
            if "/" in repo_hint:
                return raw
    parts = [part for part in raw.split("/") if part]
    if len(parts) >= 3 and parts[0] and parts[1] and raw.startswith(f"{parts[0]}/{parts[1]}/"):
        owner_repo = f"{parts[0]}/{parts[1]}"
        if any(full_name == owner_repo for full_name in repo_full_names):
            return raw
    if len(parts) >= 2:
        repo_hint = parts[0]
        suffix = "/".join(parts[1:])
        for full_name in repo_full_names:
            if full_name.endswith(f"/{repo_hint}") or full_name.split("/")[-1] == repo_hint:
                return f"{full_name}/codebase/{suffix}"
    return raw


def _augment_findings_with_brain_related_files(
    findings: list[dict[str, Any]],
    brain_context_by_finding: dict[str, dict[str, Any]],
    repos: list[dict[str, Any]],
) -> int:
    """Promote and qualify Brain/baseline source hints consumed by VFS materialization."""
    if not findings:
        return 0
    repo_full_names = [
        str(repo.get("full_name") or "").strip()
        for repo in repos
        if isinstance(repo, dict) and str(repo.get("full_name") or "").strip()
    ]
    augmented = 0
    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        existing_hints: list[Any] = []
        for key in ("file_path", "affected_file", "source_file"):
            if str(finding.get(key) or "").strip():
                existing_hints.append(finding.get(key))
        affected = finding.get("affected_files")
        if isinstance(affected, list):
            existing_hints.extend(affected)
        locations = finding.get("locations")
        if isinstance(locations, list):
            for loc in locations:
                if isinstance(loc, dict) and str(loc.get("file") or "").strip():
                    existing_hints.append(loc.get("file"))

        context = None
        if brain_context_by_finding:
            for candidate in _finding_key_candidates(finding, index):
                maybe = brain_context_by_finding.get(candidate)
                if isinstance(maybe, dict):
                    context = maybe
                    break
        prompt_context = context.get("prompt_context") if isinstance(context, dict) else {}
        related = prompt_context.get("related_files") if isinstance(prompt_context, dict) else []
        hints = existing_hints or (related if isinstance(related, list) else [])
        if not hints:
            continue
        qualified = [item for item in (_qualify_brain_related_file(path, repo_full_names) for path in hints) if item]
        if not qualified:
            continue
        primary = qualified[0]
        changed = finding.get("file_path") != primary
        finding["file_path"] = primary
        finding["affected_files"] = qualified[:3]
        if isinstance(locations, list) and locations:
            for loc in locations:
                if isinstance(loc, dict) and str(loc.get("file") or "").strip():
                    qualified_loc = _qualify_brain_related_file(loc.get("file"), repo_full_names)
                    if qualified_loc and loc.get("file") != qualified_loc:
                        loc["file"] = qualified_loc
                        changed = True
        else:
            finding["locations"] = [{"file": primary, "source": "brain_related_files"}]
            changed = True
        if changed:
            augmented += 1
    if augmented:
        logger.info("AutoFix source hints qualified/promoted for %s finding(s)", augmented)
    return augmented


def _finding_change_id(finding: dict[str, Any], metadata: dict[str, Any] | None = None) -> str:
    metadata = metadata or {}
    return str(
        finding.get("change_id")
        or finding.get("brain_change_id")
        or metadata.get("change_id")
        or metadata.get("brain_change_id")
        or ""
    ).strip()


def _make_autofix_verify_before_apply(
    *,
    org_id: int,
    project_id: int,
    run_id: str,
):
    if not _brain_autofix_enabled():
        return None

    def _verify(action: dict[str, Any]) -> dict[str, Any] | None:
        finding = action.get("finding") if isinstance(action.get("finding"), dict) else {}
        metadata = action.get("metadata") if isinstance(action.get("metadata"), dict) else {}
        change_id = _finding_change_id(finding, metadata)
        if not change_id:
            # Standalone baseline findings often have no Brain change atom yet.
            # In that case the governance verify gate cannot address /changes/{id},
            # so the task fails open and relies on the existing AutoFix gates.
            return None
        try:
            from services.brain_bridge.integrations import verify_agent_action

            result = _run_brain_coro_sync(
                verify_agent_action(
                    org_id=org_id,
                    change_id=change_id,
                    agent={
                        "id": "autofix",
                        "type": "autofix",
                        "run_id": run_id,
                        "project_id": project_id,
                    },
                    proposed_action={
                        "kind": "code_edit",
                        "diff_unified": str(action.get("diff_unified") or ""),
                        "finding_id": str(action.get("finding_id") or ""),
                        "pattern_id": str(action.get("pattern_id") or ""),
                    },
                )
            )
            return result if isinstance(result, dict) else None
        except Exception as exc:
            logger.info(
                "AutoFix Brain verify failed open project_id=%s finding_id=%s: %s",
                project_id,
                action.get("finding_id"),
                type(exc).__name__,
            )
            return None

    return _verify


def _autofix_feedback_items(report: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item in report.get("autofix_results") or []:
        if not isinstance(item, dict):
            continue
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        validation = item.get("validation_results") if isinstance(item.get("validation_results"), dict) else {}
        apply_status = str(metadata.get("apply_status") or "")
        merge_status = str(metadata.get("merge_status") or "")
        validation_passed = bool(validation.get("safe")) and str(validation.get("diff_consistency") or "pass") == "pass"
        applied = apply_status in {
            "applied_committed_pr_opened",
            "api_applied_pr_opened",
            "tier2_pr_opened",
            "tier2_pr_exists",
            "simulated",
            "already_applied",
        }
        if not (applied or merge_status in {"merged", "queued"} or validation_passed):
            continue
        audit = metadata.get("brain_context_audit") if isinstance(metadata.get("brain_context_audit"), dict) else {}
        items.append(
            {
                "finding_id": str(item.get("finding_id") or ""),
                "tier": str(item.get("tier") or ""),
                "strategy": str(item.get("strategy") or ""),
                "verdict": "true_positive",
                "outcome": {
                    "apply_status": apply_status,
                    "merge_status": merge_status,
                    "validation_passed": validation_passed,
                    "confidence": item.get("confidence"),
                },
                "cite_atom_ids": list(audit.get("cite_atom_ids") or []),
                "patch_hash": metadata.get("patch_hash"),
            }
        )
    return items


def _emit_autofix_brain_feedback_sync(
    loop,
    *,
    org_id: int,
    project_id: int,
    run_id: str,
    report: dict[str, Any],
) -> int:
    if not _brain_autofix_enabled():
        return 0
    feedback_items = _autofix_feedback_items(report)
    if not feedback_items:
        return 0

    async def _submit_all() -> int:
        from services.brain_bridge.integrations import submit_feedback

        sent = 0
        for feedback in feedback_items:
            try:
                await submit_feedback(
                    org_id=org_id,
                    feedback={
                        "source": "autofix",
                        "event": "patch_outcome",
                        "project_id": project_id,
                        "run_id": run_id,
                        **feedback,
                    },
                )
                sent += 1
            except Exception as exc:
                logger.info(
                    "AutoFix Brain feedback failed open project_id=%s finding_id=%s: %s",
                    project_id,
                    feedback.get("finding_id"),
                    type(exc).__name__,
                )
        return sent

    try:
        return int(loop.run_until_complete(_submit_all()))
    except Exception as exc:
        logger.info(
            "AutoFix Brain feedback unavailable; continuing project_id=%s: %s",
            project_id,
            type(exc).__name__,
        )
        return 0


async def _resolve_github_client(org_id: int, repos: list[dict[str, Any]]) -> GitHubClient | None:
    """Resolve a GitHubClient for the first repo in *repos* using the platform's GitHub App."""
    if not repos:
        return None
    repo = repos[0]
    full_name = repo.get("full_name", "")
    base_branch = repo.get("branch") or repo.get("default_branch") or "main"
    if not full_name:
        return None
    try:
        provider = GitHubCredentialProvider()
        credentials = await provider.get_credentials(org_id, full_name, base_branch)
        return GitHubClient(credentials)
    except Exception as exc:
        logger.warning("Could not resolve GitHub client for org_id=%s repo=%s: %s", org_id, full_name, exc)
        return None


async def _github_for_project(org_id: int, project_id: int):
    repos = _repos_for_project(project_id)
    return await _resolve_github_client(org_id, repos)


async def _setup_vfs_context(
    org_id: int,
    project_id: int,
    job_id: str,
    repos: list[dict[str, Any]],
) -> tuple[Any, Any]:
    """Create a VFS context so AutoFix can read source via zero-clone.

    Returns ``(vfs_manager, vfs_context)`` on success, or ``(None, None)``
    when no repos are configured or context creation fails.  Non-fatal:
    AutoFix falls back to local disk (materialized files) when the context
    is absent.
    """
    try:
        from project_analysis.vfs_session import get_vfs_session_manager

        vcs_repos = []
        for r in repos:
            full_name = r.get("full_name", "")
            if "/" not in full_name:
                continue
            owner, repo = full_name.split("/", 1)
            vcs_repos.append(
                {
                    "owner": owner,
                    "repo": repo,
                    "ref": r.get("branch") or r.get("default_branch") or "main",
                }
            )
        if not vcs_repos:
            logger.info("_setup_vfs_context: no repos for project_id=%s — skipping VFS", project_id)
            return None, None

        vfs_manager = get_vfs_session_manager()
        vfs_context = await vfs_manager.create_analysis_context(
            analysis_id=job_id,
            repos=vcs_repos,
            org_id=org_id,
            provider="github",
        )
        logger.info(
            "_setup_vfs_context: VFS context ready project_id=%s job_id=%s repos=%d",
            project_id,
            job_id,
            len(vcs_repos),
        )
        return vfs_manager, vfs_context
    except Exception as exc:
        logger.warning(
            "_setup_vfs_context: failed project_id=%s job_id=%s: %s — proceeding without VFS",
            project_id,
            job_id,
            exc,
        )
        return None, None


def _persist_run_result(job_id: str, report: dict[str, Any]) -> None:
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row:
                row.result_json = report
    except Exception as exc:
        logger.debug("Could not update run result_json: %s", exc)


def _autofix_soft_limit() -> int:
    return AutoFixSLAConfig.from_env().celery_soft_limit_seconds


def _autofix_hard_limit() -> int:
    return AutoFixSLAConfig.from_env().celery_hard_limit_seconds


@celery.task(
    name=TASK_RUN_AUTOFIX_STANDALONE,
    queue="analysis",
    bind=True,
    max_retries=0,
    soft_time_limit=570,
    time_limit=600,
)
def run_autofix_standalone(self, org_id: int, project_id: int, job_id: str):
    """Load baseline findings, run AutoFix with auto-merge, notify Slack.

    Task-specific Celery limits override global defaults:
    - soft_time_limit=570s  → SoftTimeLimitExceeded raised → partial save
    - time_limit=600s       → SIGKILL after hard limit
    Actual values are configurable via AUTOFIX_CELERY_SOFT/HARD_LIMIT_SECONDS.
    """
    sla_cfg = AutoFixSLAConfig.from_env()
    # Internal deadline: engine must finish within this budget.
    deadline_monotonic = time.monotonic() + sla_cfg.total_sla_seconds

    mark_running(job_id)
    report: dict[str, Any] = {}
    vfs_context = None
    vfs_manager = None

    try:
        payload = _load_baseline_findings(project_id)
        findings = payload.get("findings") or []
        _ensure_autofix_workspace_env(project_id, org_id=org_id)
        loop = _get_or_create_event_loop()
        repos = _repos_for_project(project_id)
        gh_client = loop.run_until_complete(_resolve_github_client(org_id, repos))
        brain_context_by_finding = _build_autofix_brain_context_sync(
            loop,
            org_id=org_id,
            project_id=project_id,
            findings=findings,
            repos=repos,
        )
        _augment_findings_with_brain_related_files(findings, brain_context_by_finding, repos)
        verify_before_apply = _make_autofix_verify_before_apply(
            org_id=org_id,
            project_id=project_id,
            run_id=job_id,
        )

        # Register VFS context so the engine can read source via zero-clone.
        # Without this, all findings fall back to source_unavailable (Tier 3).
        from project_analysis.vfs_tools import register_vfs_context, unregister_vfs_context

        vfs_manager, vfs_context = loop.run_until_complete(_setup_vfs_context(org_id, project_id, job_id, repos))
        if vfs_context is not None:
            register_vfs_context(project_id, vfs_context)
            try:
                from project_analysis.Auto.vfs_source_materializer import (
                    materialize_findings_sources_sync,
                )

                materialize_findings_sources_sync(project_id, findings, org_id=org_id)
            except Exception as exc:
                logger.warning(
                    "AutoFix VFS materialize failed for project_id=%s (continuing): %s",
                    project_id,
                    exc,
                )

        from project_analysis.Auto.engine import AutoFixEngine

        out_path = analysis_root(project_id) / "autofix_results.json"
        engine = AutoFixEngine(
            project_id=project_id,
            github_client=gh_client,
            auto_merge=True,
            run_id=job_id,
            brain_context_by_finding=brain_context_by_finding,
            verify_before_apply=verify_before_apply,
        )
        try:
            report = engine.run_and_save(
                payload,
                output_path=out_path,
                deadline_monotonic=deadline_monotonic,
                job_id=job_id,
            )
        finally:
            if vfs_context is not None:
                unregister_vfs_context(project_id)
                try:
                    vfs_manager.cleanup_context(job_id)
                except Exception as _ce:
                    logger.debug("VFS cleanup error (non-fatal): %s", _ce)
                vfs_context = None
        report["run_id"] = job_id
        report["project_id"] = project_id
        _emit_autofix_brain_feedback_sync(
            loop,
            org_id=org_id,
            project_id=project_id,
            run_id=job_id,
            report=report,
        )

        # Backfill run_id into autofix_rollback blocks (engine doesn't know job_id).
        for item in report.get("autofix_results") or []:
            rollback = (item.get("metadata") or {}).get("autofix_rollback")
            if isinstance(rollback, dict) and rollback.get("run_id") == "":
                rollback["run_id"] = job_id
                rollback["idempotency_key"] = (
                    f"autofix_revert:{job_id}:{rollback.get('finding_id', '')}:{rollback.get('merge_commit_sha', '')}"
                )

        merge_shas = collect_merge_shas_from_report(report)
        tier2_ids = collect_tier2_pending_ids(report)
        queued_count = 0
        for item in report.get("autofix_results") or []:
            meta = item.get("metadata") or {}
            status = meta.get("merge_status", "")
            if status == "merged":
                log_audit(
                    project_id=project_id,
                    run_id=job_id,
                    action="merge",
                    pr_number=meta.get("pr_number"),
                    sha=meta.get("merge_sha"),
                    actor="autofix_standalone",
                )
            elif status == "queued":
                queued_count += 1
                log_audit(
                    project_id=project_id,
                    run_id=job_id,
                    action="merge_queued",
                    pr_number=meta.get("pr_number"),
                    actor="autofix_standalone",
                    detail={"finding_id": item.get("finding_id")},
                )
        report["queued_merge_count"] = queued_count

        _persist_run_result(job_id, report)

        # Choose terminal DB status based on merge outcomes.
        if queued_count > 0:
            mark_completed_merge_pending_ci(job_id, report)
        else:
            mark_completed(job_id, report)

        try:
            notify_autofix_interactive_sync(
                project_id=project_id,
                report=report,
                run_id=job_id,
                merge_shas=merge_shas,
                tier2_finding_ids=tier2_ids,
                base_branch=getattr(gh_client, "base_branch", "main") if gh_client else "main",
            )
        except Exception as exc:
            logger.warning("Interactive Slack notify failed: %s", exc)
            notify_autofix_completed_sync(project_id, report)

        return {"ok": True, "job_id": job_id}

    except SoftTimeLimitExceeded:
        logger.warning(
            "run_autofix_standalone: SoftTimeLimitExceeded for project_id=%s job_id=%s — saving partial results",
            project_id,
            job_id,
        )
        # Save whatever partial results exist (written by checkpoint).
        partial = _load_partial_results(project_id, job_id)
        partial["run_id"] = job_id
        partial["project_id"] = project_id
        partial["_timeout"] = True
        _persist_run_result(job_id, partial)
        mark_timeout_partial(job_id, partial)
        return {"ok": False, "job_id": job_id, "reason": "soft_time_limit_exceeded"}

    except Exception as exc:
        logger.exception("run_autofix_standalone failed project_id=%s", project_id)
        mark_failed(job_id, str(exc))
        return {"ok": False, "error": str(exc)}

    finally:
        # Safety net: if DB status is still RUNNING after any exit path, mark failed.
        _ensure_not_stale_running(job_id)
        # Clean up VFS if the inner finally block didn't run (e.g. SoftTimeLimitExceeded
        # raised before the inner try block's finally).
        if vfs_context is not None:
            try:
                from project_analysis.vfs_tools import unregister_vfs_context

                unregister_vfs_context(project_id)
            except Exception:
                pass
            try:
                if vfs_manager is not None:
                    vfs_manager.cleanup_context(job_id)
            except Exception:
                pass


def _load_partial_results(project_id: int, job_id: str) -> dict[str, Any]:
    """Load partial autofix_results.json written by the checkpoint module."""
    try:
        out_path = analysis_root(project_id) / "autofix_results.json"
        if out_path.is_file():
            import json

            return json.loads(out_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.debug("_load_partial_results skip: %s", exc)
    return {"autofix_results": [], "total_findings": 0, "_partial": True}


def _ensure_not_stale_running(job_id: str) -> None:
    """If the DB row is still RUNNING, mark it failed to prevent stale state."""
    try:
        with get_db_session() as db:
            row = db.query(AutoFixRun).filter(AutoFixRun.job_id == job_id).first()
            if row and row.status == AutoFixRunStatus.RUNNING.value:
                row.status = AutoFixRunStatus.FAILED.value
                row.completed_at = datetime.now(timezone.utc)
                row.error_message = "Task exited without clean finalization"
                logger.warning("_ensure_not_stale_running: patched stale RUNNING row job_id=%s", job_id)
    except Exception as exc:
        logger.debug("_ensure_not_stale_running skip: %s", exc)


@celery.task(name=TASK_APPLY_TIER2_AUTOFIX, queue="analysis", bind=True, max_retries=0)
def apply_tier2_autofix(
    self,
    org_id: int,
    project_id: int,
    run_id: str,
    finding_ids: list[str] | None = None,
):
    """Apply approved Tier 2 patches, open PRs, and auto-merge."""
    try:
        report = load_run_result(run_id)
        if not report:
            raise ValueError(f"AutoFix run {run_id} not found")

        ids = {str(x) for x in (finding_ids or []) if str(x).strip()}
        if not ids:
            ids = set(collect_tier2_pending_ids(report))

        payload = _load_baseline_findings(project_id)
        findings = payload.get("findings") or []
        _ensure_autofix_workspace_env(project_id, org_id=org_id)
        loop = _get_or_create_event_loop()
        repos = _repos_for_project(project_id)
        gh_client = loop.run_until_complete(_resolve_github_client(org_id, repos))
        brain_context_by_finding = _build_autofix_brain_context_sync(
            loop,
            org_id=org_id,
            project_id=project_id,
            findings=findings,
            repos=repos,
        )
        _augment_findings_with_brain_related_files(findings, brain_context_by_finding, repos)
        verify_before_apply = _make_autofix_verify_before_apply(
            org_id=org_id,
            project_id=project_id,
            run_id=run_id,
        )

        from project_analysis.vfs_tools import register_vfs_context, unregister_vfs_context

        vfs_manager, vfs_context = loop.run_until_complete(_setup_vfs_context(org_id, project_id, run_id, repos))
        if vfs_context is not None:
            register_vfs_context(project_id, vfs_context)
            try:
                from project_analysis.Auto.vfs_source_materializer import (
                    materialize_findings_sources_sync,
                )

                materialize_findings_sources_sync(project_id, findings, org_id=org_id)
            except Exception as exc:
                logger.warning(
                    "AutoFix VFS materialize failed for project_id=%s (continuing): %s",
                    project_id,
                    exc,
                )

        from project_analysis.Auto.engine import AutoFixEngine

        out_path = analysis_root(project_id) / "autofix_results.json"
        engine = AutoFixEngine(
            project_id=project_id,
            github_client=gh_client,
            auto_merge=True,
            approved_tier2_finding_ids=ids,
            run_id=run_id,
            brain_context_by_finding=brain_context_by_finding,
            verify_before_apply=verify_before_apply,
        )
        try:
            new_report = engine.run_and_save(payload, output_path=out_path)
        finally:
            if vfs_context is not None:
                unregister_vfs_context(project_id)
                try:
                    vfs_manager.cleanup_context(run_id)
                except Exception as _ce:
                    logger.debug("VFS cleanup error (non-fatal): %s", _ce)
        new_report["run_id"] = run_id
        new_report["project_id"] = project_id
        _emit_autofix_brain_feedback_sync(
            loop,
            org_id=org_id,
            project_id=project_id,
            run_id=run_id,
            report=new_report,
        )

        merge_shas = collect_merge_shas_from_report(new_report)
        _persist_run_result(run_id, new_report)

        for item in new_report.get("autofix_results") or []:
            meta = item.get("metadata") or {}
            if meta.get("merge_status") == "merged" and str(item.get("finding_id") or "") in ids:
                log_audit(
                    project_id=project_id,
                    run_id=run_id,
                    action="merge_tier2",
                    pr_number=meta.get("pr_number"),
                    sha=meta.get("merge_sha"),
                    actor="slack_apply_all_tier2",
                )

        notify_autofix_interactive_sync(
            project_id=project_id,
            report=new_report,
            run_id=run_id,
            merge_shas=merge_shas,
            tier2_finding_ids=[],
            base_branch=getattr(gh_client, "base_branch", "main") if gh_client else "main",
            tier2_applied=True,
        )
        return {"ok": True, "merged_count": len(merge_shas)}
    except Exception as exc:
        logger.exception("apply_tier2_autofix failed run_id=%s", run_id)
        return {"ok": False, "error": str(exc)}


@celery.task(name=TASK_REVERT_AUTOFIX_MERGES, queue="analysis", bind=True, max_retries=0)
def revert_autofix_merges(
    self,
    org_id: int,
    project_id: int,
    run_id: str,
    merge_shas: list[str],
    branch: str,
    expires_at: str,
    actor: str = "slack_revert_all",
):
    """Revert all squash-merge commits from an AutoFix run (newest first)."""
    try:
        expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        if datetime.now(timezone.utc) > expiry:
            return {"ok": False, "error": "Revert window expired"}

        loop = _get_or_create_event_loop()
        gh_client = loop.run_until_complete(_github_for_project(org_id, project_id))
        if gh_client is None:
            raise ValueError("GitHub client unavailable")

        reverted = 0
        skipped = 0
        errors: list[str] = []
        for sha in reversed(list(merge_shas)):
            if not gh_client.is_commit_on_branch(sha, branch):
                skipped += 1
                errors.append(f"{sha[:7]} not on branch HEAD chain")
                continue
            result = gh_client.revert_merge(sha, branch)
            if result.get("revert_status") == "reverted":
                reverted += 1
                log_audit(
                    project_id=project_id,
                    run_id=run_id,
                    action="revert",
                    sha=sha,
                    revert_sha=result.get("revert_sha"),
                    actor=actor,
                )
            else:
                skipped += 1
                errors.append(result.get("revert_error") or f"revert failed for {sha[:7]}")

        return {"ok": True, "reverted": reverted, "skipped": skipped, "errors": errors}
    except Exception as exc:
        logger.exception("revert_autofix_merges failed run_id=%s", run_id)
        return {"ok": False, "error": str(exc)}


@celery.task(name=TASK_RETRY_QUEUED_MERGE, queue="analysis", bind=True, max_retries=0)
def retry_queued_merge(
    self,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
):
    """Re-attempt merge for a PR sitting in the deferred merge queue.

    Called when a webhook event (check_suite.completed,
    pull_request_review.submitted, status) indicates that blocking
    conditions *may* have been resolved.
    """
    from services.autofix_merge_queue_service import (
        bump_attempt,
        mark_failed,
        mark_merged,
        pending_for_repo_pr,
    )

    entry = pending_for_repo_pr(repo_full_name, pr_number)
    if entry is None:
        return {"ok": True, "detail": "no pending queue entry"}

    project_id = entry.project_id
    run_id = entry.run_id
    row_id = entry.id

    try:
        loop = _get_or_create_event_loop()
        gh_client = loop.run_until_complete(_github_for_project(org_id, project_id))
        if gh_client is None:
            bump_attempt(row_id, "GitHub client unavailable")
            return {"ok": False, "error": "GitHub client unavailable"}

        merge_result = gh_client.merge_pr(
            pr_number,
            merge_method=entry.merge_method or "squash",
            commit_title=entry.commit_title or f"fix(security): autofix {entry.finding_id}",
        )

        if merge_result.get("merged"):
            sha = merge_result.get("merge_sha", "")
            mark_merged(row_id, sha)
            log_audit(
                project_id=project_id,
                run_id=run_id,
                action="merge_deferred",
                pr_number=pr_number,
                sha=sha,
                actor="webhook_retry",
                detail={"attempt": entry.attempt_count + 1},
            )
            logger.info(
                "Deferred merge succeeded: repo=%s PR=#%s sha=%s",
                repo_full_name,
                pr_number,
                sha[:7] if sha else "",
            )
            try:
                from services.autofix_chat_notify import notify_autofix_completed_sync

                notify_autofix_completed_sync(
                    project_id,
                    {
                        "summary": f"Deferred merge completed for PR #{pr_number}",
                        "merge_sha": sha,
                        "pr_number": pr_number,
                        "repo": repo_full_name,
                    },
                )
            except Exception as exc:
                logger.debug("Deferred merge Slack notify failed: %s", exc)

            return {"ok": True, "merged": True, "merge_sha": sha}

        http_status = merge_result.get("http_status", 0)
        error_msg = merge_result.get("merge_error", "unknown")
        if http_status in (405, 409, 422):
            bump_attempt(row_id, error_msg)
            logger.info(
                "Deferred merge still blocked: repo=%s PR=#%s (%s)",
                repo_full_name,
                pr_number,
                error_msg,
            )
            return {"ok": True, "still_blocked": True, "error": error_msg}

        mark_failed(row_id, error_msg)
        return {"ok": False, "error": error_msg}

    except Exception as exc:
        logger.exception(
            "retry_queued_merge failed repo=%s PR=#%s",
            repo_full_name,
            pr_number,
        )
        bump_attempt(row_id, str(exc))
        return {"ok": False, "error": str(exc)}


@celery.task(name=TASK_CLEANUP_MERGE_QUEUE, queue="low_priority", bind=True, max_retries=0)
def cleanup_merge_queue(self):
    """Periodic task to expire stale merge queue entries."""
    from services.autofix_merge_queue_service import expire_stale, pending_count

    expired = expire_stale()
    remaining = pending_count()
    if expired:
        logger.info("Merge queue cleanup: expired=%d, remaining=%d", expired, remaining)
    return {"ok": True, "expired": expired, "remaining": remaining}


def slack_action_seen(action_ts: str) -> bool:
    """Return True if this Slack action was already processed (idempotency)."""
    if not action_ts:
        return False
    try:
        redis = get_redis()
        key = f"autofix:slack_action:{action_ts}"
        if redis.get(key):
            return True
        redis.setex(key, 86400, "1")
        return False
    except Exception:
        return False


def revert_expires_at() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=_REVERT_TTL_HOURS)).isoformat()


TASK_REVERT_TIER1_AUTOFIX = "tasks.autofix_tasks.revert_tier1_autofix"


@celery.task(name=TASK_REVERT_TIER1_AUTOFIX, queue="analysis", bind=True, max_retries=0)
def revert_tier1_autofix(
    self,
    *,
    org_id: int,
    project_id: int,
    run_id: str,
    finding_id: str,
    actor: str = "slack_user",
    reason: str | None = None,
):
    """Revert a Tier-1 auto-merged AutoFix finding by opening a revert PR.

    Called by the Slack ``autofix_revert_tier1`` button action.  Uses
    :class:`project_analysis.Auto.revert.service.AutoFixRevertService` so the
    full idempotency/audit path is exercised regardless of trigger source.
    After the service returns, sends a follow-up Slack notification.
    """
    try:
        from project_analysis.Auto.revert.service import AutoFixRevertService

        loop = _get_or_create_event_loop()
        gh_client = loop.run_until_complete(_github_for_project(org_id, project_id))

        result = AutoFixRevertService.revert_tier1_autofix(
            run_id=run_id,
            finding_id=finding_id,
            org_id=org_id,
            project_id=project_id,
            requested_by=actor,
            reason=reason,
            gh_client=gh_client,
        )

        # Send follow-up Slack notification with outcome.
        try:
            _notify_revert_outcome(project_id=project_id, finding_id=finding_id, result=result)
        except Exception as exc:
            logger.warning("revert_tier1_autofix: follow-up notify failed: %s", exc)

        return {"ok": result.ok, "status": result.status.value, "message": result.message}
    except Exception as exc:
        logger.exception("revert_tier1_autofix failed run_id=%s finding_id=%s", run_id, finding_id)
        return {"ok": False, "error": str(exc)}


def _notify_revert_outcome(*, project_id: int, finding_id: str, result: Any) -> None:
    """Send a brief Slack follow-up message with the revert outcome."""
    import asyncio as _asyncio

    try:
        from project_analysis.workspace import get_project_org_id
        from services.chat_integration_service import ChatIntegrationService

        org_id = get_project_org_id(project_id)
        if not org_id:
            return

        status = result.status.value if hasattr(result.status, "value") else str(result.status)
        if status == "revert_pr_opened":
            text = f":white_check_mark: Revert PR opened for finding `{finding_id}`: <{result.revert_pr_url}|view PR>"
        elif status == "already_reverted":
            text = f":information_source: Finding `{finding_id}` was already reverted."
        else:
            text = f":x: Revert failed for finding `{finding_id}`: {result.message[:200]}"

        _asyncio.run(
            ChatIntegrationService.send_notification(
                org_id,
                text=text,
            )
        )
    except Exception as exc:
        logger.debug("_notify_revert_outcome failed: %s", exc)


# ---------------------------------------------------------------------------
# CI Pending watcher task
# ---------------------------------------------------------------------------

TASK_CHECK_PENDING_CI = "tasks.autofix_tasks.check_pending_ci_and_merge"


@celery.task(
    name=TASK_CHECK_PENDING_CI,
    bind=True,
    max_retries=5,
    default_retry_delay=60,
    soft_time_limit=120,
    time_limit=150,
)
def check_pending_ci_and_merge(
    self,
    *,
    run_id: str,
    project_id: int,
    org_id: int,
    finding_id: str,
    pr_number: int,
    pr_url: str = "",
    branch: str = "",
    patch_source: str = "llm_v2",
):
    """Check GitHub CI status for a TIER_1_PENDING_CI PR and merge if green.

    Called by a periodic beat task or after PR creation when CI is still
    running.  When CI passes, auto-merges the PR and sends a Slack
    notification.  When CI fails, downgrades to Tier 2 and notifies Slack.
    On pending/unknown, reschedules itself with exponential backoff.
    """
    try:
        loop = _get_or_create_event_loop()
        gh_client: Any = loop.run_until_complete(_github_for_project(org_id, project_id))
        if gh_client is None:
            logger.warning("check_pending_ci: no GitHub client for org=%s project=%s", org_id, project_id)
            return {"ok": False, "reason": "no_github_client"}

        try:
            ci_status = gh_client.get_pr_ci_status(pr_number) or "unknown"
        except Exception as exc:
            logger.warning("check_pending_ci: get_pr_ci_status failed: %s", exc)
            ci_status = "unknown"

        logger.info(
            "check_pending_ci: run=%s finding=%s pr=%s ci_status=%s",
            run_id,
            finding_id,
            pr_number,
            ci_status,
        )

        if ci_status == "pass":
            # Attempt auto-merge
            try:
                from project_analysis.Auto.policy.defaults import auto_merge_enabled

                if not auto_merge_enabled():
                    logger.info("check_pending_ci: auto_merge disabled — leaving PR open")
                    return {"ok": True, "ci_status": "pass", "merged": False, "reason": "auto_merge_disabled"}

                merge_result = gh_client.merge_pr(pr_number, merge_method="squash")
                merged = bool(merge_result and merge_result.get("merged"))
                merge_sha = str(merge_result.get("sha") or "") if merge_result else ""

                if merged:
                    _update_run_result_ci_merged(
                        run_id=run_id, finding_id=finding_id, merge_sha=merge_sha, pr_url=pr_url
                    )
                    _notify_ci_merged(
                        org_id=org_id,
                        project_id=project_id,
                        finding_id=finding_id,
                        pr_number=pr_number,
                        pr_url=pr_url,
                        merge_sha=merge_sha,
                    )
                    logger.info(
                        "check_pending_ci: merged PR #%s finding=%s sha=%s",
                        pr_number,
                        finding_id,
                        merge_sha,
                    )
                    return {"ok": True, "ci_status": "pass", "merged": True, "merge_sha": merge_sha}
                else:
                    logger.warning("check_pending_ci: merge call returned merged=False for PR #%s", pr_number)
                    return {"ok": False, "ci_status": "pass", "merged": False, "reason": "merge_returned_false"}
            except Exception as exc:
                logger.exception("check_pending_ci: merge failed for PR #%s: %s", pr_number, exc)
                return {"ok": False, "ci_status": "pass", "merged": False, "error": str(exc)}

        elif ci_status == "fail":
            from project_analysis.Auto.policy.defaults import downgrade_failed_ci_to_tier2

            if downgrade_failed_ci_to_tier2():
                _update_run_result_ci_failed(run_id=run_id, finding_id=finding_id, pr_url=pr_url)
                _notify_ci_failed_downgrade(
                    org_id=org_id,
                    project_id=project_id,
                    finding_id=finding_id,
                    pr_number=pr_number,
                    pr_url=pr_url,
                )
                logger.warning(
                    "check_pending_ci: CI failed for PR #%s finding=%s — downgraded to Tier-2",
                    pr_number,
                    finding_id,
                )
                return {"ok": True, "ci_status": "fail", "downgraded": True}
            return {"ok": True, "ci_status": "fail", "downgraded": False}

        else:
            # still pending or unknown — retry with backoff
            retry_count = self.request.retries
            countdown = min(30 * (2**retry_count), 600)  # cap at 10 min
            logger.info(
                "check_pending_ci: ci_status=%s for PR #%s — retry #%d in %ds",
                ci_status,
                pr_number,
                retry_count + 1,
                countdown,
            )
            raise self.retry(countdown=countdown)

    except self.MaxRetriesExceededError:
        logger.warning(
            "check_pending_ci: max retries exceeded for PR #%s finding=%s — leaving as TIER_1_PENDING_CI",
            pr_number,
            finding_id,
        )
        return {"ok": True, "ci_status": "timeout", "merged": False}
    except SoftTimeLimitExceeded:
        logger.warning("check_pending_ci: soft time limit exceeded for PR #%s", pr_number)
        return {"ok": False, "reason": "soft_time_limit"}
    except Exception as exc:
        logger.exception("check_pending_ci failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _update_run_result_ci_merged(*, run_id: str, finding_id: str, merge_sha: str, pr_url: str) -> None:
    """Persist CI-merged state for a Tier-1 finding."""
    try:
        with get_db_session() as session:
            run = session.query(AutoFixRun).filter_by(run_id=run_id).first()
            if run is None:
                return
            result_json = run.result_json or {}
            items = result_json.get("autofix_results") or []
            for item in items:
                if str(item.get("finding_id") or "") == str(finding_id):
                    meta = item.setdefault("metadata", {})
                    meta["merge_status"] = "merged"
                    meta["merge_sha"] = merge_sha
                    meta["final_tier"] = "TIER_1"
                    meta["ci_status"] = "pass"
                    break
            run.result_json = result_json
            session.commit()
    except Exception as exc:
        logger.warning("_update_run_result_ci_merged failed: %s", exc)


def _update_run_result_ci_failed(*, run_id: str, finding_id: str, pr_url: str) -> None:
    """Persist CI-failed / downgraded-to-Tier-2 state."""
    try:
        with get_db_session() as session:
            run = session.query(AutoFixRun).filter_by(run_id=run_id).first()
            if run is None:
                return
            result_json = run.result_json or {}
            items = result_json.get("autofix_results") or []
            for item in items:
                if str(item.get("finding_id") or "") == str(finding_id):
                    item["tier"] = "TIER_2"
                    meta = item.setdefault("metadata", {})
                    meta["final_tier"] = "TIER_2"
                    meta["ci_status"] = "fail"
                    meta["downgrade_reason"] = "ci_failed_after_pending"
                    break
            run.result_json = result_json
            session.commit()
    except Exception as exc:
        logger.warning("_update_run_result_ci_failed failed: %s", exc)


def _notify_ci_merged(
    *,
    org_id: int,
    project_id: int,
    finding_id: str,
    pr_number: int,
    pr_url: str,
    merge_sha: str,
) -> None:
    import asyncio as _asyncio

    try:
        from services.chat_integration_service import ChatIntegrationService

        sha_short = merge_sha[:7] if merge_sha else "unknown"
        text = (
            f":white_check_mark: *AutoFix Tier-1 merged* — CI passed.\n"
            f"Finding: `{finding_id}` | PR: <{pr_url}|#{pr_number}> | Commit: `{sha_short}`"
        )
        _asyncio.run(ChatIntegrationService.send_notification(org_id, text=text))
    except Exception as exc:
        logger.debug("_notify_ci_merged failed: %s", exc)


def _notify_ci_failed_downgrade(
    *,
    org_id: int,
    project_id: int,
    finding_id: str,
    pr_number: int,
    pr_url: str,
) -> None:
    import asyncio as _asyncio

    try:
        from services.chat_integration_service import ChatIntegrationService

        text = (
            f":x: *AutoFix Tier-1 CI failed* — downgraded to Tier-2 (review required).\n"
            f"Finding: `{finding_id}` | PR: <{pr_url}|#{pr_number}> — please review and merge manually."
        )
        _asyncio.run(ChatIntegrationService.send_notification(org_id, text=text))
    except Exception as exc:
        logger.debug("_notify_ci_failed_downgrade failed: %s", exc)
