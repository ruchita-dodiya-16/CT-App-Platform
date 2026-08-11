"""PR analysis pipeline tasks — the central orchestration glue.

Chains: project resolution → baseline check → PR diff fetch →
PR analysis (PRAnalysisOrchestratorAgent) → Phase 3 (drift + risk) →
output delivery (PR comment via VCS facade, Slack alert via chat facade) →
threat model persistence.

All inputs come from UnifiedEventContract metadata (provider-agnostic).
All external calls use integration facades, never plugin implementations.
"""

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import tomllib

from celery_app import celery
from core.redis_pool import LockNotAcquired, get_redis, redis_lock
from database.db import get_db_session
from database.models.organization_models import OrgRepository
from services.threat_model_service import ThreatModelService
from tasks.chainable_task import ChainableTask

TASK_RUN_PR_ANALYSIS_PIPELINE = "tasks.pr_analysis_tasks.run_pr_analysis_pipeline"
TASK_RUN_BASELINE_ANALYSIS = "tasks.pr_analysis_tasks.run_baseline_analysis"
TASK_DISPATCH_PENDING_PR_ANALYSES = "tasks.pr_analysis_tasks.dispatch_pending_pr_analyses"
TASK_LINK_TRACES_TO_PR = "tasks.pr_analysis_tasks.link_traces_to_pr"

logger = logging.getLogger(__name__)

# Project baseline + PR pipeline invoke Claude Agent SDK orchestration; 10m was too low in practice.
_ANALYSIS_SOFT_LIMIT_SEC = 40 * 60  # 40 minutes
_ANALYSIS_HARD_LIMIT_SEC = _ANALYSIS_SOFT_LIMIT_SEC + 120  # allow cleanup after soft limit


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


# ══════════════════════════════════════════════════════
# Main pipeline
# ══════════════════════════════════════════════════════


@celery.task(
    name=TASK_RUN_PR_ANALYSIS_PIPELINE,
    queue="analysis",
    soft_time_limit=_ANALYSIS_SOFT_LIMIT_SEC,
    time_limit=_ANALYSIS_HARD_LIMIT_SEC,
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    base=ChainableTask,
)
def _maybe_brain_pr_review(*, org_id: int, pr_id: str, repo_full_name: str) -> Optional[Dict[str, Any]]:
    """Best-effort assembler call. Returns bundle or None on failure / disabled."""
    try:
        from services.brain_bridge import flags, pr_review_bundle

        if not flags.pr_analysis:
            return None
        return _get_or_create_event_loop().run_until_complete(
            asyncio.wait_for(
                pr_review_bundle(
                    org_id=org_id,
                    pr_id=pr_id,
                    change_id=None,
                    files=[],
                ),
                timeout=1.0,
            )
        )
    except Exception:
        logger.debug("brain pr_review_bundle failed; legacy fallback", exc_info=True)
        return None


def run_pr_analysis_pipeline(
    self,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    pr_url: str,
    base_branch: str,
    event_id: int = 0,
    head_sha: Optional[str] = None,
    project_id: Optional[int] = None,
):
    """Full PR analysis pipeline: baseline → PR analysis → Phase 3 → outputs.

    Uses a distributed lock to prevent concurrent runs for the same PR.
    If no baseline exists, dispatches ``run_baseline_analysis`` via
    ``ChainableTask`` with ``chain_next`` set back to this task so that
    once the baseline is ready the PR analysis re-runs automatically.
    Task bodies are chain-unaware; all chaining is handled by ``ChainableTask``.
    """
    # Optional Brain pre-fetch (shadow mode; result attached to result dict only).
    brain_bundle = _maybe_brain_pr_review(org_id=org_id, pr_id=str(pr_number), repo_full_name=repo_full_name)
    if brain_bundle:
        logger.info("brain.pr_review_bundle hit", extra={"pr": pr_number, "org_id": org_id})

    lock_key = f"pr_analysis:{org_id}:{repo_full_name}:{pr_number}"
    try:
        with redis_lock(lock_key, timeout=_ANALYSIS_HARD_LIMIT_SEC, blocking_timeout=0):
            result = _run_pr_analysis_pipeline_inner(
                self,
                org_id,
                repo_full_name,
                pr_number,
                pr_url,
                base_branch,
                event_id,
                head_sha=head_sha,
                project_id=project_id,
            )
            if brain_bundle and isinstance(result, dict):
                result.setdefault("brain_context", brain_bundle)
            return result
    except LockNotAcquired:
        logger.info(
            "PR analysis already running for org=%s repo=%s pr=#%s — skipping duplicate",
            org_id,
            repo_full_name,
            pr_number,
        )
        return {"ok": False, "status": "analysis_already_running"}


def _run_pr_analysis_pipeline_inner(
    task,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    pr_url: str,
    base_branch: str,
    event_id: int,
    head_sha: Optional[str] = None,
    project_id: Optional[int] = None,
):
    """Inner pipeline logic extracted to allow lock wrapping."""
    logger.info(
        "PR analysis pipeline starting: org=%s repo=%s pr=#%s event_id=%s head_sha=%s",
        org_id,
        repo_full_name,
        pr_number,
        event_id,
        head_sha or "unknown",
    )

    try:
        # 1. Resolve project — use caller-supplied project_id when available to
        #    avoid ambiguity when a repo is linked to multiple projects.
        if not project_id:
            project_id = _resolve_project_from_repo(org_id, repo_full_name)
        if not project_id:
            logger.warning("No project found for repo %s in org %s — skipping", repo_full_name, org_id)
            return {"ok": False, "error": "No project found for repository"}

        # 1a. Mark IN_PROGRESS in tracking table (idempotent — row may already be set by API)
        _update_run_status_in_progress(project_id, pr_number, task.request.id, head_sha)

        # 2. Ensure a branch-matched baseline exists.
        #    Baseline dispatch is owned by PRAnalysisService.dispatch_pr_analysis,
        #    so by the time we execute, a baseline should exist. The only valid
        #    recovery here is rebuilding from on-disk artifacts produced by a
        #    prior baseline task; otherwise fail loudly instead of re-queueing.
        baseline = ThreatModelService.get_current_baseline(project_id)
        baseline_version = baseline.version if _baseline_matches_branch(baseline, base_branch) else None
        if baseline_version is None:
            baseline_version = _create_baseline_from_disk(
                project_id,
                repo_full_name=repo_full_name,
                base_branch=base_branch,
                org_id=org_id,
            )
            baseline = ThreatModelService.get_current_baseline(project_id)

        if baseline_version is None:
            reason = (
                f"No matching baseline for project {project_id} branch={base_branch}. "
                "Expected dispatch_pr_analysis to have queued baseline-first."
            )
            logger.error(reason)
            _update_run_status_failed(project_id, pr_number, reason)
            return {"ok": False, "error": reason}

        baseline_version = baseline_version or 0

        # 3. Fetch PR diff
        pr_diff = _fetch_pr_diff_for_org(org_id, repo_full_name, pr_number)
        if not pr_diff:
            logger.warning("Empty PR diff for %s #%s — continuing with empty diff", repo_full_name, pr_number)

        sca_run = run_sca_for_pr_if_dependency_files_changed(
            org_id=org_id,
            project_id=project_id,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            pr_url=pr_url,
            pr_diff=pr_diff or "",
            head_sha=head_sha,
            baseline_sca_payload=getattr(baseline, "sca_result_json", None),
        )

        # 4. Load baseline artifacts
        baseline_artifacts = _load_baseline_artifacts(project_id, org_id=org_id)

        # 5. Run PR analysis agent
        pr_result = None
        try:
            loop = _get_or_create_event_loop()
            from project_analysis.pr_orchestrator_agent import PRAnalysisOrchestratorAgent

            pr_result = loop.run_until_complete(
                PRAnalysisOrchestratorAgent().run(
                    project_id=project_id,
                    pr_diff=pr_diff or "",
                    architecture_mermaid=baseline_artifacts.get("architecture_mermaid", ""),
                    threat_model=baseline_artifacts.get("threat_model", {}),
                    validated_threat_model=baseline_artifacts.get("validated_threat_model", {}),
                    repo_full_name=repo_full_name,
                    pr_number=pr_number,
                    base_branch=base_branch,
                )
            )
            logger.info(
                "PR analysis complete for project %s PR #%s — %d findings",
                project_id,
                pr_number,
                len((pr_result or {}).get("findings", [])),
            )
        except Exception as e:
            logger.exception("PR analysis agent failed for project %s PR #%s: %s", project_id, pr_number, e)

        # 6. Run Phase 3
        phase3_result = None
        try:
            from integrations.agent_runner import run_phase3_safe

            phase3_result = run_phase3_safe(
                project_id=project_id,
                repo_name=repo_full_name,
                pr_number=pr_number,
                pr_url=pr_url,
                base_branch=base_branch,
                timeout=120,
            )
            logger.info(
                "Phase 3 complete for project %s PR #%s — success=%s", project_id, pr_number, phase3_result.success
            )
        except Exception as e:
            logger.exception("Phase 3 failed for project %s PR #%s: %s", project_id, pr_number, e)

        # 7. Deliver outputs
        assessment_id = None
        if phase3_result and phase3_result.success:
            phase3_data = phase3_result.data
            _handle_phase3_outputs(
                org_id,
                repo_full_name,
                pr_number,
                pr_url,
                phase3_data,
                pr_diff=pr_diff or "",
            )
            sca_payload = sca_run.get("sca_payload") if isinstance(sca_run, dict) else None
            sca_findings = sca_run.get("sca_findings") if isinstance(sca_run, dict) else []
            persisted_pr_result = pr_result
            if sca_findings:
                from services.sca.project_analysis import merge_sca_findings_into_threat_model

                base_model = pr_result if isinstance(pr_result, dict) else {}
                persisted_pr_result = merge_sca_findings_into_threat_model(base_model, sca_findings)
            assessment_id = _store_pr_assessment(
                project_id,
                pr_number,
                pr_url,
                repo_full_name,
                base_branch,
                baseline_version or 0,
                persisted_pr_result,
                phase3_data,
                sca_result=sca_payload,
                head_sha=head_sha,
            )
        else:
            logger.warning("Phase 3 did not succeed for project %s PR #%s — skipping outputs", project_id, pr_number)

        # Mark run as COMPLETED (or OUTDATED if a new commit arrived during analysis)
        _update_run_status_completed(project_id, pr_number, assessment_id, head_sha)

        logger.info("PR analysis pipeline complete: project=%s pr=#%s", project_id, pr_number)
        return {"ok": True, "project_id": project_id, "phase3_success": bool(phase3_result and phase3_result.success)}

    except Exception as e:
        logger.exception("PR analysis pipeline failed: org=%s repo=%s pr=#%s", org_id, repo_full_name, pr_number)
        _pid = locals().get("project_id")
        _update_run_status_failed(_pid, pr_number, str(e))
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════════════════
# PR merge / close handlers
# ══════════════════════════════════════════════════════


@celery.task(
    name="tasks.pr_analysis_tasks.handle_pr_merged",
    queue="analysis",
)
def handle_pr_merged(org_id: int, repo_full_name: str, pr_number: int):
    """On PR merge: version the baseline, pull latest code, re-queue open PRs.

    Iterates ALL projects linked to the repo so that whichever project
    has the pending PR assessment gets updated — avoids the ambiguity of
    _resolve_project_from_repo which only returns the lowest-id project.
    """
    project_ids = _resolve_all_projects_from_repo(org_id, repo_full_name)
    if not project_ids:
        logger.warning("handle_pr_merged: no projects for %s", repo_full_name)
        return

    from services.pr_analysis_service import PRAnalysisService

    git_pulled = False  # pull once — all projects share the same workspace repo

    for project_id in project_ids:
        logger.info("handle_pr_merged: processing project=%s pr=#%s", project_id, pr_number)

        # 1. Mark the PR analysis run as MERGED so the estimated post-merge count
        #    in the Current Risk Posture is calculated correctly.
        try:
            PRAnalysisService.set_merged(project_id, pr_number)
        except Exception as exc:
            logger.warning("handle_pr_merged: could not set_merged project=%s pr=#%s: %s", project_id, pr_number, exc)

        # 2. JSON-merge PR threats into the baseline (no full re-scan needed).
        result = ThreatModelService.merge_pr_into_baseline(project_id, pr_number)
        if not result.get("ok"):
            logger.warning(
                "Baseline merge skipped for project=%s PR #%s: %s",
                project_id,
                pr_number,
                result.get("error"),
            )
            continue

        new_version = result.get("new_version")
        merged_findings = result.get("merged_findings") or {}
        logger.info("Baseline updated to v%s for project=%s after PR #%s", new_version, project_id, pr_number)

        # 3. Persist the merged threat model JSON to disk.
        if merged_findings:
            ThreatModelService.write_baseline_to_disk(project_id, merged_findings)

        # 4. Git pull once (all projects share the cloned workspace for the same repo).
        if not git_pulled:
            _git_pull_project_repos(org_id, project_id)
            git_pulled = True

        # 5. Re-queue all other COMPLETED/OUTDATED PR analysis runs for this project.
        try:
            requeue_result = PRAnalysisService.requeue_open_prs_after_merge(
                org_id=org_id,
                project_id=project_id,
                merged_pr_number=pr_number,
            )
            logger.info(
                "handle_pr_merged: re-queued %d open PRs for project=%s after PR #%s",
                requeue_result.get("requeued", 0),
                project_id,
                pr_number,
            )
        except Exception as exc:
            logger.warning(
                "handle_pr_merged: could not re-queue open PRs for project=%s: %s",
                project_id,
                exc,
            )


@celery.task(
    name="tasks.pr_analysis_tasks.handle_pr_closed",
    queue="analysis",
)
def handle_pr_closed(org_id: int, repo_full_name: str, pr_number: int):
    """On PR close without merge: discard pending assessment."""
    project_id = _resolve_project_from_repo(org_id, repo_full_name)
    if not project_id:
        logger.warning("handle_pr_closed: no project for %s", repo_full_name)
        return
    ThreatModelService.discard_pr_assessment(project_id, pr_number)
    logger.info("Discarded assessment for PR #%s (closed without merge)", pr_number)


# ══════════════════════════════════════════════════════
# Helper functions
# ══════════════════════════════════════════════════════


def _git_pull_project_repos(org_id: int, project_id: int) -> None:
    """Pull latest commits for all cloned repositories of a project.

    Called after a PR merge so that subsequent PR analyses run against
    the updated main-branch code rather than the pre-merge snapshot.
    Uses subprocess with a 60-second timeout per repo so a slow/stale
    remote never blocks the whole post-merge pipeline.
    Errors are logged and swallowed — a stale workspace is better than
    blocking.
    """
    import subprocess

    try:
        from project_analysis.workspace import repos_root

        root = repos_root(project_id)
        if not root.is_dir():
            logger.info("_git_pull_project_repos: workspace not found for project=%s", project_id)
            return

        pulled = 0
        failed = 0
        for repo_dir in root.iterdir():
            codebase_dir = repo_dir / "codebase"
            if not (codebase_dir / ".git").exists():
                continue
            try:
                proc = subprocess.run(
                    ["git", "pull", "--ff-only"],
                    cwd=str(codebase_dir),
                    timeout=60,
                    capture_output=True,
                    text=True,
                )
                if proc.returncode == 0:
                    pulled += 1
                    logger.info(
                        "Pulled %s for project=%s: %s",
                        codebase_dir,
                        project_id,
                        proc.stdout.strip() or "ok",
                    )
                else:
                    failed += 1
                    logger.warning(
                        "git pull non-zero exit for %s (project=%s): %s",
                        codebase_dir,
                        project_id,
                        proc.stderr.strip(),
                    )
            except subprocess.TimeoutExpired:
                failed += 1
                logger.warning(
                    "git pull timed out (>60s) for %s (project=%s) — workspace may be stale",
                    codebase_dir,
                    project_id,
                )
            except Exception as exc:
                failed += 1
                logger.warning(
                    "git pull failed for %s (project=%s): %s",
                    codebase_dir,
                    project_id,
                    exc,
                )

        logger.info(
            "_git_pull_project_repos: project=%s pulled=%d failed=%d",
            project_id,
            pulled,
            failed,
        )
    except Exception as exc:
        logger.warning("_git_pull_project_repos: unexpected error for project=%s: %s", project_id, exc)


def _resolve_project_from_repo(org_id: int, repo_full_name: str) -> Optional[int]:
    """Find the first (lowest-id) project_id for a repo via the join table."""
    with get_db_session() as session:
        from database.models.project_models import project_repositories

        row = (
            session.query(project_repositories.c.project_id)
            .join(OrgRepository, OrgRepository.id == project_repositories.c.repo_id)
            .filter(
                OrgRepository.organization_id == org_id,
                OrgRepository.full_name == repo_full_name,
            )
            .order_by(project_repositories.c.project_id.asc())
            .first()
        )
        return row[0] if row else None


def _resolve_all_projects_from_repo(org_id: int, repo_full_name: str) -> list[int]:
    """Return ALL project_ids linked to a repo (for fan-out on PR merge/close)."""
    with get_db_session() as session:
        from database.models.project_models import project_repositories

        rows = (
            session.query(project_repositories.c.project_id)
            .join(OrgRepository, OrgRepository.id == project_repositories.c.repo_id)
            .filter(
                OrgRepository.organization_id == org_id,
                OrgRepository.full_name == repo_full_name,
            )
            .order_by(project_repositories.c.project_id.asc())
            .all()
        )
        return [r[0] for r in rows]


def _baseline_matches_branch(baseline: Any, base_branch: str) -> bool:
    """Mirrors ``_needs_baseline`` semantics: treat unknown/legacy branches
    as matching rather than forcing redundant rebuilds."""
    if baseline is None:
        return False
    expected = (base_branch or "").strip()
    actual = (getattr(baseline, "base_branch", "") or "").strip()
    if not expected or not actual:
        return True
    if actual == expected:
        return True
    logger.info(
        "Baseline v%s for project %s was created for branch=%s, requested branch=%s",
        getattr(baseline, "version", "?"),
        getattr(baseline, "project_id", "?"),
        actual,
        expected,
    )
    return False


def _repo_dir_name(full_name: str) -> str:
    return (full_name or "").strip().replace("/", "_") or "repo"


def _read_workspace_branch(
    project_id: int,
    repo_full_name: str,
    *,
    org_id: int | None = None,
) -> str:
    from project_analysis.workspace import repos_root

    if not repo_full_name:
        return ""

    info_path = repos_root(project_id, org_id=org_id) / _repo_dir_name(repo_full_name) / "branch_info.txt"
    if not info_path.is_file():
        return ""

    try:
        lines = info_path.read_text(encoding="utf-8").splitlines()
    except OSError as e:
        logger.warning("Failed to read workspace branch info %s: %s", info_path, e)
        return ""

    for line in lines:
        if line.startswith("branch:"):
            return line.split(":", 1)[1].strip()
    return ""


def _workspace_matches_branch(
    project_id: int,
    repo_full_name: str,
    base_branch: str,
    *,
    org_id: int | None = None,
) -> bool:
    expected = (base_branch or "").strip()
    if not expected or not repo_full_name:
        return True

    workspace_branch = _read_workspace_branch(
        project_id,
        repo_full_name,
        org_id=org_id,
    )
    if not workspace_branch:
        logger.info(
            "Workspace branch info missing for project %s repo=%s; cannot reuse on-disk baseline for branch=%s",
            project_id,
            repo_full_name,
            expected,
        )
        return False
    if workspace_branch != expected:
        logger.info(
            "Workspace baseline branch mismatch for project %s repo=%s: workspace=%s requested=%s",
            project_id,
            repo_full_name,
            workspace_branch,
            expected,
        )
        return False
    return True


def _create_baseline_from_disk(
    project_id: int,
    *,
    repo_full_name: str = "",
    base_branch: str = "",
    org_id: int | None = None,
) -> Optional[int]:
    """Create a v1 baseline from existing disk artifacts (if any)."""
    if not _workspace_matches_branch(
        project_id,
        repo_full_name,
        base_branch,
        org_id=org_id,
    ):
        return None

    artifacts = _load_baseline_artifacts(project_id, org_id=org_id)
    threat_model = artifacts.get("validated_threat_model") or artifacts.get("threat_model")
    if not threat_model:
        return None
    sca_payload = _run_sca_for_baseline_snapshot(
        project_id=project_id,
        org_id=org_id,
        repo_full_name=repo_full_name,
        base_branch=base_branch,
    )
    if sca_payload:
        from services.sca.project_analysis import (
            build_project_analysis_sca_findings,
            merge_sca_findings_into_threat_model,
        )

        threat_model = merge_sca_findings_into_threat_model(
            threat_model,
            build_project_analysis_sca_findings(sca_payload),
        )
    return ThreatModelService.create_initial_baseline(
        project_id=project_id,
        architecture_mermaid=artifacts.get("architecture_mermaid", ""),
        threat_model=threat_model,
        sca_result=sca_payload,
        created_by="initial_analysis",
        base_branch=base_branch,
    )


def _load_baseline_artifacts(project_id: int, org_id: int | None = None) -> Dict[str, Any]:
    """Load architecture.mmd and threat model JSONs from disk."""
    from project_analysis.workspace import analysis_root

    root = analysis_root(project_id, org_id=org_id)
    result: Dict[str, Any] = {
        "architecture_mermaid": "",
        "threat_model": {},
        "validated_threat_model": {},
    }

    mmd_path = root / "architecture.mmd"
    if mmd_path.is_file():
        try:
            result["architecture_mermaid"] = mmd_path.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning("Failed to read %s: %s", mmd_path, e)

    for key, filename in [
        ("threat_model", "threat_model.json"),
        ("validated_threat_model", "validated_deduplicated_threat_model.json"),
    ]:
        path = root / filename
        if path.is_file():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    result[key] = json.load(f)
            except Exception as e:
                logger.warning("Failed to read %s: %s", path, e)

    return result


def _dependency_group(section: str) -> str:
    if "dev" in section.lower():
        return "dev"
    if "optional" in section.lower():
        return "optional"
    return "runtime"


def _dependency_entry(
    *,
    ecosystem: str,
    name: str,
    version_or_specifier: str | None,
    dependency_group: str,
    source_file: str,
) -> dict:
    from services.sca.versioning import normalize_name

    normalized = normalize_name(ecosystem=ecosystem, name=name) if ecosystem in {"npm", "pypi"} else name
    return {
        "ecosystem": ecosystem,
        "name": normalized,
        "version_or_specifier": version_or_specifier,
        "dependency_group": dependency_group,
        "source_file": source_file,
    }


def _baseline_deps_from_package_json(path: Path, source_file: str) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    deps: list[dict] = []
    for section in ("dependencies", "devDependencies", "optionalDependencies"):
        values = payload.get(section) or {}
        if not isinstance(values, dict):
            continue
        for name, specifier in values.items():
            deps.append(
                _dependency_entry(
                    ecosystem="npm",
                    name=str(name),
                    version_or_specifier=str(specifier),
                    dependency_group=_dependency_group(section),
                    source_file=source_file,
                )
            )
    return deps


def _baseline_deps_from_requirements(path: Path, source_file: str) -> list[dict]:
    deps: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cleaned = line.split("#", 1)[0].strip()
        if not cleaned or cleaned.startswith(("-", "--")):
            continue
        match = re.match(r"([A-Za-z0-9_.-]+)\s*(.*)$", cleaned)
        if not match:
            continue
        deps.append(
            _dependency_entry(
                ecosystem="pypi",
                name=match.group(1),
                version_or_specifier=match.group(2).strip() or None,
                dependency_group="runtime",
                source_file=source_file,
            )
        )
    return deps


def _baseline_deps_from_pyproject(path: Path, source_file: str) -> list[dict]:
    payload = tomllib.loads(path.read_text(encoding="utf-8"))
    deps: list[dict] = []
    for entry in (payload.get("project") or {}).get("dependencies") or []:
        match = re.match(r"([A-Za-z0-9_.-]+)\s*(.*)$", str(entry))
        if match:
            deps.append(
                _dependency_entry(
                    ecosystem="pypi",
                    name=match.group(1),
                    version_or_specifier=match.group(2).strip() or None,
                    dependency_group="runtime",
                    source_file=source_file,
                )
            )
    poetry = (payload.get("tool") or {}).get("poetry") or {}
    for section in ("dependencies", "dev-dependencies"):
        values = poetry.get(section) or {}
        if not isinstance(values, dict):
            continue
        for name, specifier in values.items():
            if str(name).lower() == "python":
                continue
            deps.append(
                _dependency_entry(
                    ecosystem="pypi",
                    name=str(name),
                    version_or_specifier=str(specifier) if isinstance(specifier, str) else None,
                    dependency_group=_dependency_group(section),
                    source_file=source_file,
                )
            )
    return deps


def _baseline_deps_from_pipfile(path: Path, source_file: str) -> list[dict]:
    payload = tomllib.loads(path.read_text(encoding="utf-8"))
    deps: list[dict] = []
    for section in ("packages", "dev-packages"):
        values = payload.get(section) or {}
        if not isinstance(values, dict):
            continue
        for name, specifier in values.items():
            deps.append(
                _dependency_entry(
                    ecosystem="pypi",
                    name=str(name),
                    version_or_specifier=str(specifier) if isinstance(specifier, str) else None,
                    dependency_group=_dependency_group(section),
                    source_file=source_file,
                )
            )
    return deps


def _baseline_deps_from_json_lock(path: Path, source_file: str, ecosystem: str) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    deps: list[dict] = []
    if ecosystem == "npm":
        for name, values in (payload.get("packages") or {}).items():
            if not name or not isinstance(values, dict):
                continue
            package_name = name.removeprefix("node_modules/")
            version = values.get("version")
            if package_name and version:
                deps.append(
                    _dependency_entry(
                        ecosystem="npm",
                        name=package_name,
                        version_or_specifier=str(version),
                        dependency_group="transitive",
                        source_file=source_file,
                    )
                )
    else:
        for section in ("default", "develop"):
            values = payload.get(section) or {}
            for name, metadata in values.items():
                specifier = metadata.get("version") if isinstance(metadata, dict) else None
                deps.append(
                    _dependency_entry(
                        ecosystem="pypi",
                        name=str(name),
                        version_or_specifier=str(specifier) if specifier else None,
                        dependency_group="dev" if section == "develop" else "runtime",
                        source_file=source_file,
                    )
                )
    return deps


def _baseline_deps_from_poetry_lock(path: Path, source_file: str) -> list[dict]:
    payload = tomllib.loads(path.read_text(encoding="utf-8"))
    deps: list[dict] = []
    for package in payload.get("package") or []:
        name = package.get("name")
        version = package.get("version")
        if name:
            deps.append(
                _dependency_entry(
                    ecosystem="pypi",
                    name=str(name),
                    version_or_specifier=str(version) if version else None,
                    dependency_group="transitive",
                    source_file=source_file,
                )
            )
    return deps


def _dependency_manifest_files(cloned_repos: list[dict]) -> dict[str, Path]:
    basenames = {
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "Pipfile",
        "package-lock.json",
        "poetry.lock",
        "Pipfile.lock",
    }
    excluded = {".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__"}
    result: dict[str, Path] = {}
    for repo in cloned_repos or []:
        root_value = repo.get("codebase_path") or repo.get("workspace_path")
        if not root_value:
            continue
        root = Path(root_value)
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.name not in basenames or excluded.intersection(path.parts):
                continue
            try:
                source_file = path.relative_to(root).as_posix()
            except ValueError:
                source_file = path.name
            result[source_file] = path
    return dict(sorted(result.items()))


def _write_dependencies_baseline_artifact(project_id: int, org_id: int, cloned_repos: list[dict]) -> None:
    try:
        from project_analysis.workspace import analysis_root
        from services.mcp_security._io import atomic_write_text

        dependencies: list[dict] = []
        files = _dependency_manifest_files(cloned_repos)
        for source_file, path in files.items():
            try:
                if path.name == "package.json":
                    dependencies.extend(_baseline_deps_from_package_json(path, source_file))
                elif path.name == "requirements.txt":
                    dependencies.extend(_baseline_deps_from_requirements(path, source_file))
                elif path.name == "pyproject.toml":
                    dependencies.extend(_baseline_deps_from_pyproject(path, source_file))
                elif path.name == "Pipfile":
                    dependencies.extend(_baseline_deps_from_pipfile(path, source_file))
                elif path.name == "package-lock.json":
                    dependencies.extend(_baseline_deps_from_json_lock(path, source_file, "npm"))
                elif path.name == "Pipfile.lock":
                    dependencies.extend(_baseline_deps_from_json_lock(path, source_file, "pypi"))
                elif path.name == "poetry.lock":
                    dependencies.extend(_baseline_deps_from_poetry_lock(path, source_file))
            except Exception as exc:
                logger.warning("Failed to parse dependency manifest %s: %s", source_file, exc)
        payload = {
            "schema_version": 1,
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "files": list(files.keys()),
            "dependencies": dependencies,
        }
        atomic_write_text(
            analysis_root(project_id, org_id=org_id) / "dependencies.json",
            json.dumps(payload, indent=2, sort_keys=True),
        )
    except Exception as exc:
        logger.warning("Failed to write dependencies.json for project %s: %s", project_id, exc)


def _fetch_pr_diff_for_org(org_id: int, repo_full_name: str, pr_number: int) -> str:
    """Fetch PR diff using VCS facade for token + GitHub PR service for diff."""
    try:
        from services.vcs_integration_service import VCSIntegrationService

        loop = _get_or_create_event_loop()
        token = loop.run_until_complete(VCSIntegrationService.get_valid_token(org_id))
        if not token:
            logger.warning("No VCS token for org %s — cannot fetch PR diff", org_id)
            return ""

        parts = repo_full_name.split("/", 1)
        if len(parts) != 2:
            logger.warning("Invalid repo_full_name: %s", repo_full_name)
            return ""
        owner, repo = parts

        from project_analysis.github_pr_service import fetch_pr_diff

        diff = loop.run_until_complete(fetch_pr_diff(owner, repo, pr_number, token=token))
        logger.info(
            "Fetched PR diff for %s #%s (%d chars)",
            repo_full_name,
            pr_number,
            len(diff),
        )
        return diff

    except Exception as e:
        logger.exception(
            "Failed to fetch PR diff for %s #%s: %s",
            repo_full_name,
            pr_number,
            e,
        )
        return ""


def _sca_pr_context_enabled() -> bool:
    return any(
        os.getenv(flag, "").strip().lower() == "true"
        for flag in ("MCP_SECURITY_SCA_TRANSITIVE_ENABLED", "MCP_SECURITY_SCA_REACHABILITY_ENABLED")
    )


def _candidate_sca_paths_from_diff(pr_diff: str) -> list[str]:
    from services.sca.pr_extractors import is_dependency_file_path, is_sca_source_path
    from shared.diff_utils import parse_unified_diff

    paths: set[str] = set()
    for file_diff in parse_unified_diff(pr_diff or ""):
        path = file_diff.new_path or file_diff.old_path
        if not path or path == "/dev/null":
            continue
        if is_dependency_file_path(path) or is_sca_source_path(path):
            paths.add(path)
    return sorted(paths)


def _fetch_sca_head_files_for_pr(
    *,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    head_sha: str | None,
    candidate_paths: list[str],
) -> dict[str, str]:
    if not candidate_paths:
        return {}
    try:
        from services.sca.pr_extractors import is_dependency_file_path
        from services.vcs_integration_service import VCSIntegrationService

        max_files = int(os.getenv("SCA_REACHABILITY_MAX_FILES", "500"))
        max_total_bytes = int(os.getenv("SCA_REACHABILITY_MAX_TOTAL_BYTES", "5000000"))
        dependency_paths = [path for path in candidate_paths if is_dependency_file_path(path)]
        dependency_path_set = set(dependency_paths)
        source_paths = [path for path in candidate_paths if path not in dependency_path_set]
        ordered_paths = dependency_paths + source_paths
        if len(ordered_paths) > max_files:
            ordered_paths = ordered_paths[:max_files]

        loop = _get_or_create_event_loop()
        token = loop.run_until_complete(VCSIntegrationService.get_valid_token(org_id))
        if not token:
            logger.warning("No VCS token for org %s — cannot fetch PR head files", org_id)
            return {}

        parts = repo_full_name.split("/", 1)
        if len(parts) != 2:
            logger.warning("Invalid repo_full_name: %s", repo_full_name)
            return {}
        owner, repo = parts

        from project_analysis.github_pr_service import fetch_pr_head_files

        fetched = loop.run_until_complete(
            fetch_pr_head_files(
                owner,
                repo,
                pr_number,
                token=token,
                head_sha=head_sha,
                candidate_paths=ordered_paths,
            )
        )
        bounded: dict[str, str] = {}
        total_bytes = 0
        for path in ordered_paths:
            if path not in fetched:
                continue
            content = fetched[path]
            size = len(content.encode("utf-8", errors="replace"))
            if len(bounded) >= max_files:
                break
            if total_bytes + size > max_total_bytes:
                break
            bounded[path] = content
            total_bytes += size
        return bounded
    except Exception as exc:
        logger.warning(
            "Failed to fetch SCA PR head files for %s #%s: %s",
            repo_full_name,
            pr_number,
            exc.__class__.__name__,
        )
        return {}


def _load_dependency_baseline_snapshot(project_id: int, org_id: int | None = None) -> dict | None:
    try:
        from project_analysis.workspace import analysis_root

        path = analysis_root(project_id, org_id=org_id) / "dependencies.json"
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to read dependency baseline for project %s: %s", project_id, exc)
        return None


def _run_sca_for_baseline_snapshot(
    *,
    project_id: int,
    org_id: int | None,
    repo_full_name: str,
    base_branch: str,
    run_id: int | None = None,
) -> dict | None:
    try:
        from services.sca.engine import verify_dependencies
        from services.sca.models import ProjectContext
        from services.sca.project_analysis import (
            build_sca_persistence_payload,
            dependency_requests_from_snapshot,
        )

        snapshot = _load_dependency_baseline_snapshot(project_id, org_id=org_id)
        packages = dependency_requests_from_snapshot(snapshot)
        if not packages:
            return None

        result = verify_dependencies(
            org_id=org_id or 0,
            user_id=None,
            source="mcp",
            install_command=None,
            package_manager=_package_manager_for_sca(packages),
            packages=packages,
            project_context=ProjectContext(
                repo_full_name=repo_full_name,
                base_branch=base_branch,
            ),
            redis_client=get_redis(),
            source_files=None,
        )
        return build_sca_persistence_payload(
            result,
            project_id=project_id,
            source="baseline",
            run_id=run_id,
            repo_full_name=repo_full_name,
        )
    except Exception as exc:
        logger.warning("Baseline SCA persistence skipped for project %s: %s", project_id, exc)
        return None


def _package_manager_for_sca(packages: list) -> str:
    ecosystems = {getattr(package, "ecosystem", "") for package in packages}
    if ecosystems == {"npm"}:
        return "npm"
    if ecosystems == {"pypi"}:
        return "pip"
    return "unknown"


def _log_sca_pr_notify(
    *,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    head_sha: str | None,
    inline_count: int,
    summary_sent: bool,
    slack_sent: bool,
    dedupe_key: str,
) -> None:
    logger.info(
        "sca.pr_notify org_id=%s repo=%s pr_number=%s head_sha=%s inline_count=%s summary_sent=%s slack_sent=%s dedupe_key=%s",
        org_id,
        repo_full_name,
        pr_number,
        head_sha or "",
        inline_count,
        summary_sent,
        slack_sent,
        dedupe_key,
    )


def _no_dependency_changes_pr_result(
    *,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    head_sha: str | None,
) -> dict:
    _log_sca_pr_notify(
        org_id=org_id,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
        head_sha=head_sha,
        inline_count=0,
        summary_sent=False,
        slack_sent=False,
        dedupe_key="",
    )
    return {
        "ok": True,
        "ran": False,
        "verdict": None,
        "inline_count": 0,
        "summary_sent": False,
        "slack_sent": False,
        "dedupe_key": None,
        "sca_payload": None,
        "sca_findings": [],
        "reason": "no_dependency_changes",
    }


def run_sca_for_pr_if_dependency_files_changed(
    *,
    org_id: int,
    project_id: int,
    repo_full_name: str,
    pr_number: int,
    pr_url: str,
    pr_diff: str,
    head_sha: str | None,
    baseline_sca_payload: dict | None = None,
) -> dict:
    dedupe_key = ""
    inline_count = 0
    summary_sent = False
    slack_sent = False
    try:
        from services.chat_integration_service import ChatIntegrationService
        from services.sca.engine import verify_dependencies
        from services.sca.models import ProjectContext
        from services.sca.pr_comments import (
            build_sca_inline_comments,
            build_sca_summary_comment,
            should_send_sca_slack_alert,
        )
        from services.sca.pr_extractors import extract_dependency_changes, select_sca_source_files
        from services.sca.project_analysis import (
            build_project_analysis_sca_findings,
            build_sca_persistence_payload,
            changed_package_keys_from_requests,
        )
        from shared.diff_utils import commentable_line_map, filter_comments_to_diff

        if not pr_diff:
            return _no_dependency_changes_pr_result(
                org_id=org_id,
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                head_sha=head_sha,
            )

        head_files: dict[str, str] | None = None
        if _sca_pr_context_enabled():
            head_files = _fetch_sca_head_files_for_pr(
                org_id=org_id,
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                head_sha=head_sha,
                candidate_paths=_candidate_sca_paths_from_diff(pr_diff),
            )
        extracted = extract_dependency_changes(
            pr_diff=pr_diff,
            head_files=head_files,
            baseline_snapshot=_load_dependency_baseline_snapshot(project_id, org_id=org_id),
        )
        if not extracted.had_supported_dependency_file or not extracted.packages:
            return _no_dependency_changes_pr_result(
                org_id=org_id,
                repo_full_name=repo_full_name,
                pr_number=pr_number,
                head_sha=head_sha,
            )

        source_files = select_sca_source_files(
            head_files=head_files,
            max_files=int(os.getenv("SCA_REACHABILITY_MAX_FILES", "500")),
            max_total_bytes=int(os.getenv("SCA_REACHABILITY_MAX_TOTAL_BYTES", "5000000")),
        )
        result = verify_dependencies(
            org_id=org_id,
            user_id=None,
            source="pr",
            install_command=None,
            package_manager=_package_manager_for_sca(extracted.packages),
            packages=extracted.packages,
            project_context=ProjectContext(repo_full_name=repo_full_name),
            redis_client=get_redis(),
            source_files=source_files or None,
        )
        sca_payload = build_sca_persistence_payload(
            result,
            project_id=project_id,
            source="pr",
            pr_number=pr_number,
            changed_package_keys=changed_package_keys_from_requests(extracted.packages),
            repo_full_name=repo_full_name,
        )
        sca_findings = build_project_analysis_sca_findings(
            sca_payload,
            baseline_payload=baseline_sca_payload,
        )

        line_map = commentable_line_map(pr_diff)
        inline_comments = build_sca_inline_comments(
            result=result,
            changed_files=extracted.changed_files,
            commentable_lines=line_map,
        )
        inline_comments, orphaned_comments = filter_comments_to_diff(
            inline_comments,
            pr_diff,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
        )
        inline_count = len(inline_comments)
        summary = build_sca_summary_comment(result=result, lockfile_only=extracted.lockfile_only)
        if (
            summary
            and os.getenv("MCP_SECURITY_SCA_AI_PR_COMMENT_ENABLED", "").strip().lower() == "true"
            and os.getenv("MCP_SECURITY_SCA_AI_KILL_SWITCH", "").strip().lower() != "true"
        ):
            try:
                from ai_engine.sca_intelligence.agents.pr_comment_agent import build_ai_summary_block_sync

                ai_block = build_ai_summary_block_sync(result=result, org_id=org_id)
                if ai_block:
                    summary = (summary or "") + "\n\n" + ai_block
            except Exception:
                logger.exception("sca_ai.pr_comment_failed")
        review_body = summary or result.summary
        if inline_comments:
            _post_pr_review(
                org_id,
                repo_full_name,
                pr_number,
                {
                    "body": review_body,
                    "verdict": "REQUEST_CHANGES" if result.verdict == "block" else "COMMENT",
                    "comments": inline_comments,
                },
                pr_diff=pr_diff,
            )
        if orphaned_comments:
            _post_pr_issue_comment(
                org_id,
                repo_full_name,
                pr_number,
                _format_orphaned_comments(orphaned_comments),
                label="SCA orphaned comment",
            )
        if summary:
            _post_pr_issue_comment(
                org_id,
                repo_full_name,
                pr_number,
                summary,
                label="SCA summary comment",
            )
            summary_sent = True

        redis_client = get_redis()
        alerts = should_send_sca_slack_alert(
            result=result,
            redis_client=redis_client,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            head_sha=head_sha or "",
        )
        loop = _get_or_create_event_loop()
        for alert in alerts:
            dedupe_key = dedupe_key or alert.dedupe_key
            sent = loop.run_until_complete(
                ChatIntegrationService.notify_security_alert(
                    org_id=org_id,
                    title=alert.title,
                    severity=alert.severity,
                    rule=alert.rule,
                    repo=alert.repo,
                    pr_number=alert.pr_number,
                    pr_url=alert.pr_url or pr_url,
                    verdict=alert.verdict,
                    body=alert.body,
                    fields=alert.fields,
                )
            )
            slack_sent = slack_sent or bool(sent.get("ok"))

        _log_sca_pr_notify(
            org_id=org_id,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            head_sha=head_sha,
            inline_count=inline_count,
            summary_sent=summary_sent,
            slack_sent=slack_sent,
            dedupe_key=dedupe_key,
        )
        return {
            "ok": True,
            "ran": True,
            "verdict": result.verdict,
            "inline_count": inline_count,
            "summary_sent": summary_sent,
            "slack_sent": slack_sent,
            "dedupe_key": dedupe_key or None,
            "sca_payload": sca_payload,
            "sca_findings": sca_findings,
            "reason": None,
        }
    except Exception as e:
        logger.warning(
            "sca.pr_runner_failed repo=%s pr_number=%s error_class=%s",
            repo_full_name,
            pr_number,
            e.__class__.__name__,
        )
        _log_sca_pr_notify(
            org_id=org_id,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            head_sha=head_sha,
            inline_count=inline_count,
            summary_sent=summary_sent,
            slack_sent=slack_sent,
            dedupe_key=dedupe_key,
        )
        return {"ok": False, "ran": True, "error": str(e), "sca_payload": None, "sca_findings": []}


def _handle_phase3_outputs(
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    pr_url: str,
    phase3_data: dict,
    *,
    pr_diff: str = "",
):
    """Deliver Phase 3 outputs: PR review (inline comments) + PR comment + Slack alert."""
    recommendation = phase3_data.get("recommendation", {})
    action = recommendation.get("action", "review")

    logger.info(
        "Phase 3 action=%s for %s PR #%s",
        action,
        repo_full_name,
        pr_number,
    )

    review_payload = phase3_data.get("review_payload", {})
    if review_payload:
        _post_pr_review(org_id, repo_full_name, pr_number, review_payload, pr_diff=pr_diff)
    else:
        _post_pr_comment(org_id, repo_full_name, pr_number, phase3_data)

    _send_chat_alert(
        org_id,
        phase3_data,
        pr_url,
        action,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
    )


def _snap_to_nearest_diff_line(allowed: set[int], target: int) -> int:
    """Return the commentable line number closest to *target*.

    Prefers the closest line with a bias toward lines *before* the target
    (i.e. same-or-earlier) so the comment appears near the code that was
    actually changed rather than after it.
    """
    if target in allowed:
        return target
    before = [line for line in allowed if line <= target]
    after = [line for line in allowed if line > target]
    best = None
    if before:
        best = max(before)
    if after:
        candidate = min(after)
        if best is None or (candidate - target) < (target - best):
            best = candidate
    return best if best is not None else min(allowed)


def _filter_comments_to_diff(
    comments: list[dict],
    pr_diff: str,
    *,
    repo_full_name: str,
    pr_number: int,
) -> tuple[list[dict], list[dict]]:
    from shared.diff_utils import filter_comments_to_diff

    return filter_comments_to_diff(
        comments,
        pr_diff,
        repo_full_name=repo_full_name,
        pr_number=pr_number,
    )


def _format_orphaned_comments(orphaned: list[dict]) -> str:
    """Format orphaned (non-diff-file) findings as a markdown PR issue comment."""
    lines = [
        "### Additional Security Findings",
        "",
        "The following findings are in files not directly modified by this PR "
        "but were flagged during analysis and may be relevant to these changes.",
        "",
    ]
    for c in orphaned:
        path = c.get("path", "")
        line = c.get("line", "")
        severity = c.get("severity", "")
        body = (c.get("body") or "").strip()

        header = f"**`{path}`** (line {line})"
        if severity:
            header += f" · {severity.upper()}"
        lines.append(header)
        lines.append("")
        for text_line in body.splitlines():
            lines.append(text_line)
        lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _post_pr_issue_comment(
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    body: str,
    *,
    label: str = "PR comment",
) -> None:
    """Post a plain issue comment on a PR (the GitHub Issues comments endpoint).

    This is the fallback path used both for Phase-3 prose comments and for
    security findings on files that are not part of the PR diff.
    """
    try:
        import httpx

        from services.vcs_integration_service import VCSIntegrationService

        parts = repo_full_name.split("/", 1)
        if len(parts) != 2:
            logger.warning("Invalid repo_full_name for %s: %s", label, repo_full_name)
            return

        owner, repo = parts
        loop = _get_or_create_event_loop()
        token = loop.run_until_complete(VCSIntegrationService.get_valid_token(org_id))
        if not token:
            logger.warning("No VCS token for org %s — cannot post %s", org_id, label)
            return

        async def _post():
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(
                    f"https://api.github.com/repos/{owner}/{repo}/issues/{pr_number}/comments",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                    json={"body": body},
                )
                if response.status_code in (200, 201):
                    logger.info(
                        "Posted %s to %s #%s",
                        label,
                        repo_full_name,
                        pr_number,
                    )
                else:
                    logger.warning(
                        "Failed to post %s to %s #%s: %s %s",
                        label,
                        repo_full_name,
                        pr_number,
                        response.status_code,
                        response.text[:200],
                    )

        loop.run_until_complete(_post())

    except Exception:
        logger.exception("Error posting %s for %s #%s", label, repo_full_name, pr_number)


def _post_pr_comment(
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    phase3_data: dict,
):
    """Post Phase 3 PR comment using VCS facade for token."""
    pr_comment = phase3_data.get("pr_comment", {})
    full_comment = pr_comment.get("full_comment", "")
    if not full_comment:
        logger.info("No PR comment text generated — skipping post")
        return
    _post_pr_issue_comment(
        org_id,
        repo_full_name,
        pr_number,
        full_comment,
        label="PR comment",
    )


def _post_pr_review(
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    review_payload: dict,
    *,
    pr_diff: str = "",
):
    """Post a PR review with inline comments using the VCS facade.

    The plugin handles all retry/downgrade logic internally
    (REQUEST_CHANGES → COMMENT, strip inline comments, etc.).
    If the plugin still returns failure, fall back to a plain
    issue comment so the review body is never lost.
    """
    try:
        from services.vcs_integration_service import (
            VCSIntegrationService,
        )

        body = review_payload.get("body", "")
        verdict = review_payload.get("verdict", "comment")
        raw_comments = review_payload.get("comments", []) or []
        inline_comments, orphaned_comments = _filter_comments_to_diff(
            raw_comments,
            pr_diff,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
        )

        if not body:
            logger.info("No review body generated — skipping PR review post")
            return

        parts = repo_full_name.split("/", 1)
        if len(parts) != 2:
            logger.warning(
                "Invalid repo_full_name for PR review: %s",
                repo_full_name,
            )
            return
        owner, repo = parts

        logger.info(
            "Posting PR review to %s #%s (verdict=%s, inline=%d orphaned=%d total=%d)",
            repo_full_name,
            pr_number,
            verdict,
            len(inline_comments),
            len(orphaned_comments),
            len(raw_comments),
        )

        # Post findings on un-diffed files as a separate PR issue comment so
        # they are still visible even though GitHub doesn't allow inline review
        # comments outside the diff.
        if orphaned_comments:
            orphaned_body = _format_orphaned_comments(orphaned_comments)
            _post_pr_issue_comment(
                org_id,
                repo_full_name,
                pr_number,
                orphaned_body,
                label="orphaned findings comment",
            )

        loop = _get_or_create_event_loop()
        result = loop.run_until_complete(
            VCSIntegrationService.create_pr_review(
                org_id=org_id,
                owner=owner,
                repo=repo,
                pr_number=pr_number,
                body=body,
                event=verdict,
                comments=inline_comments,
            )
        )

        if result.get("ok"):
            logger.info(
                "Posted PR review to %s #%s (verdict=%s, inline_comments=%d, review_id=%s%s%s)",
                repo_full_name,
                pr_number,
                verdict,
                len(inline_comments),
                result.get("review_id"),
                (f", downgraded={result['event_downgraded']}" if result.get("event_downgraded") else ""),
                (", inline_comments_dropped=True" if result.get("inline_comments_dropped") else ""),
            )
        else:
            logger.warning(
                "Failed to post PR review to %s #%s: %s — falling back to PR comment",
                repo_full_name,
                pr_number,
                result.get("error"),
            )
            _post_pr_comment(
                org_id,
                repo_full_name,
                pr_number,
                {"pr_comment": {"full_comment": body}},
            )

    except Exception as e:
        logger.exception(
            "Error posting PR review for %s #%s: %s",
            repo_full_name,
            pr_number,
            e,
        )


_VERDICT_SEVERITY = {
    "escalate": "critical",
    "review": "high",
    "approve": "info",
}

_VERDICT_FALLBACK_HEADLINE = {
    "escalate": "🚨 Security Risk — Merge Blocked",
    "review": "⚠️ PR Analysis Complete — Review Required",
    "approve": "✅ PR Analysis Complete — Safe to Merge",
}


def _send_chat_alert(
    org_id: int,
    phase3_data: dict,
    pr_url: str,
    action: str,
    *,
    repo_full_name: str = "",
    pr_number: int = 0,
):
    """Send PR analysis result to the configured notification channel.

    Fires for every verdict (approve / review / escalate) so the configured
    channel always receives analysis results. Verdict drives severity and the
    CTA language inside the Block Kit formatter.
    """
    try:
        from services.chat_integration_service import ChatIntegrationService

        slack_alert = phase3_data.get("slack_alert", {}) or {}

        # Build headline + body — prefer Phase 3-generated content, fall back
        # to structured defaults so every verdict produces a real message.
        headline = slack_alert.get("headline") or _VERDICT_FALLBACK_HEADLINE.get(action, "PR Analysis Complete")
        body = slack_alert.get("findings_summary", "")
        repo = slack_alert.get("repo_name", "") or repo_full_name

        severity = _VERDICT_SEVERITY.get(action, "medium")

        loop = _get_or_create_event_loop()
        result = loop.run_until_complete(
            ChatIntegrationService.notify_security_alert(
                org_id=org_id,
                title=headline,
                severity=severity,
                repo=repo,
                pr_number=pr_number,
                pr_url=pr_url,
                verdict=action,
                body=body,
            )
        )

        if result.get("ok"):
            logger.info(
                "PR analysis notification sent: org=%s pr=#%s action=%s severity=%s",
                org_id,
                pr_number,
                action,
                severity,
            )
        else:
            logger.warning(
                "PR analysis notification not delivered: org=%s pr=#%s action=%s error=%s",
                org_id,
                pr_number,
                action,
                result.get("error"),
            )

    except Exception as e:
        logger.exception(
            "Error sending PR analysis notification for org=%s pr=#%s: %s",
            org_id,
            pr_number,
            e,
        )


def _store_pr_assessment(
    project_id: int,
    pr_number: int,
    pr_url: str,
    repo_full_name: str,
    base_branch: str,
    baseline_version: int,
    pr_result: Optional[dict],
    phase3_data: dict,
    sca_result: Optional[dict] = None,
    head_sha: Optional[str] = None,
) -> Optional[int]:
    """Persist PR analysis results to the threat model versioning system.

    Returns the assessment_id on success, None on failure.
    """
    try:
        recommendation = phase3_data.get("recommendation", {})
        assessment_id = ThreatModelService.store_pr_assessment(
            project_id=project_id,
            pr_number=pr_number,
            pr_url=pr_url,
            repo_full_name=repo_full_name,
            base_branch=base_branch,
            baseline_version=baseline_version,
            pr_threat_model=pr_result,
            sca_result=sca_result,
            drift=phase3_data.get("drift"),
            recommendation=recommendation,
            recommendation_action=recommendation.get("action", "review"),
            head_sha=head_sha,
        )
        return assessment_id
    except Exception as e:
        logger.exception(
            "Failed to store PR assessment for project %s PR #%s: %s",
            project_id,
            pr_number,
            e,
        )
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Status tracking helpers (call PRAnalysisService safely from Celery workers)
# ─────────────────────────────────────────────────────────────────────────────


def _update_run_status_in_progress(
    project_id: Optional[int],
    pr_number: int,
    celery_task_id: Optional[str],
    head_sha: Optional[str],
) -> None:
    """Set PRAnalysisRun to IN_PROGRESS — called at pipeline start."""
    if not project_id:
        return
    try:
        from services.pr_analysis_service import PRAnalysisService

        # Centralize run lifecycle tracking here so direct/requeued task executions
        # always have an auditable PRAnalysisRun row.
        PRAnalysisService.get_or_create_run(
            project_id=project_id,
            pr_number=pr_number,
            latest_head_sha=head_sha,
        )
        PRAnalysisService.set_in_progress(project_id, pr_number, celery_task_id or "", head_sha=head_sha)
    except Exception as exc:
        logger.warning(
            "_update_run_status_in_progress failed project=%s pr=#%s: %s",
            project_id,
            pr_number,
            exc,
        )


def _update_run_status_completed(
    project_id: Optional[int],
    pr_number: int,
    assessment_id: Optional[int],
    head_sha: Optional[str],
) -> None:
    """Set PRAnalysisRun to COMPLETED (or OUTDATED if commit moved)."""
    if not project_id:
        return
    try:
        from services.pr_analysis_service import PRAnalysisService

        PRAnalysisService.set_completed(project_id, pr_number, assessment_id, head_sha=head_sha)
    except Exception as exc:
        logger.warning(
            "_update_run_status_completed failed project=%s pr=#%s: %s",
            project_id,
            pr_number,
            exc,
        )


def _update_run_status_failed(
    project_id: Optional[int],
    pr_number: int,
    error: str,
) -> None:
    """Set PRAnalysisRun to FAILED."""
    if not project_id:
        return
    try:
        from services.pr_analysis_service import PRAnalysisService

        PRAnalysisService.set_failed(project_id, pr_number, error)
    except Exception as exc:
        logger.warning(
            "_update_run_status_failed failed project=%s pr=#%s: %s",
            project_id,
            pr_number,
            exc,
        )


# ══════════════════════════════════════════════════════
# Baseline analysis task (dispatched from project run route)
# ══════════════════════════════════════════════════════


def _resolve_baseline_context(
    project_id: int,
    repo_full_name: str,
    base_branch: str,
) -> tuple[str, str]:
    """Ensure baseline runs always have a concrete repo + branch.

    Callers like the project "Run Analysis" button don't supply repo or
    branch; without this, ``base_branch`` ends up NULL in both
    ``baseline_analysis_runs`` and ``threat_model_baselines``, which in turn
    makes future PR analyses incorrectly treat the baseline as
    "branch-mismatched" and redundantly rebuild it.

    Resolution rules:
    - If ``repo_full_name`` is given, use that repo's ``default_branch``
      when ``base_branch`` is missing.
    - Otherwise fall back to the project's first ``OrgRepository``
      (stable ordering by id) and use its full_name + default_branch.
    - Branch defaults to ``"main"`` only when the repo has no
      ``default_branch`` recorded.
    """
    resolved_repo = (repo_full_name or "").strip()
    resolved_branch = (base_branch or "").strip()
    if resolved_repo and resolved_branch:
        return resolved_repo, resolved_branch

    try:
        with get_db_session() as session:
            from database.models.project_models import project_repositories

            query = (
                session.query(OrgRepository)
                .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
                .filter(project_repositories.c.project_id == project_id)
                .order_by(OrgRepository.id.asc())
            )
            repo = None
            if resolved_repo:
                repo = query.filter(OrgRepository.full_name == resolved_repo).first()
            if repo is None:
                repo = query.first()
            if repo is None:
                return resolved_repo, resolved_branch
            if not resolved_repo:
                resolved_repo = repo.full_name or ""
            if not resolved_branch:
                resolved_branch = (repo.default_branch or "main").strip()
    except Exception as exc:
        logger.warning(
            "Could not resolve baseline context for project %s: %s",
            project_id,
            exc,
        )
    return resolved_repo, resolved_branch


def _persist_baseline_run_start(
    project_id: int,
    job_id: str,
    repo_full_name: str,
    base_branch: str,
) -> int:
    """Transition the PENDING BaselineAnalysisRun row to IN_PROGRESS.

    ``dispatch_baseline_analysis`` creates the row (PENDING) before handing
    off to Celery so the dedup gate is sealed from dispatch time.  This
    function promotes that row to IN_PROGRESS when the task actually begins.

    If no PENDING row exists (older workers / direct dispatch paths), a new
    IN_PROGRESS row is inserted as a fallback so the run is still tracked.

    Returns the row id (0 on error).
    """
    from datetime import datetime as _dt
    from datetime import timezone as _tz

    from database.models.baseline_run_models import (
        BaselineAnalysisRun,
        BaselineRunStatus,
    )

    try:
        with get_db_session() as session:
            # Prefer updating the PENDING row created at dispatch time.
            existing = (
                session.query(BaselineAnalysisRun)
                .filter(
                    BaselineAnalysisRun.project_id == project_id,
                    BaselineAnalysisRun.job_id == job_id,
                    BaselineAnalysisRun.status == BaselineRunStatus.PENDING.value,
                )
                .first()
            )
            if existing:
                existing.status = BaselineRunStatus.IN_PROGRESS.value
                existing.started_at = _dt.now(_tz.utc)
                if repo_full_name:
                    existing.repo_full_name = repo_full_name
                if base_branch:
                    existing.base_branch = base_branch
                session.flush()
                return existing.id

            # Fallback: no PENDING row found — create one (backwards compat).
            run = BaselineAnalysisRun(
                project_id=project_id,
                job_id=job_id,
                status=BaselineRunStatus.IN_PROGRESS.value,
                started_at=_dt.now(_tz.utc),
                repo_full_name=repo_full_name or None,
                base_branch=base_branch or None,
            )
            session.add(run)
            session.flush()
            return run.id
    except Exception as exc:
        logger.warning("Could not persist baseline run start: %s", exc)
        return 0


def _persist_baseline_run_end(
    run_id: int,
    *,
    success: bool,
    error_message: str = "",
    baseline_id: int = 0,
    severity_counts: dict = None,
    total_findings: int = 0,
    risk_direction: str = "stable",
) -> None:
    """Update a BaselineAnalysisRun row at task completion/failure."""
    if not run_id:
        return
    from datetime import datetime as _dt
    from datetime import timezone as _tz

    from database.models.baseline_run_models import BaselineAnalysisRun, BaselineRunStatus

    try:
        with get_db_session() as session:
            run = session.get(BaselineAnalysisRun, run_id)
            if not run:
                return
            run.completed_at = _dt.now(_tz.utc)
            run.status = BaselineRunStatus.COMPLETED.value if success else BaselineRunStatus.FAILED.value
            if error_message:
                run.error_message = error_message
            if baseline_id:
                run.baseline_id = baseline_id
            if success:
                run.summary_json = {
                    "severity_counts": severity_counts or {},
                    "total_findings": total_findings,
                    "risk_direction": risk_direction,
                }
            session.flush()
    except Exception as exc:
        logger.warning("Could not persist baseline run end (id=%s): %s", run_id, exc)


def _fail_pending_pr_runs(project_id: int, reason: str) -> None:
    """Best-effort: mark all PENDING_BASELINE PR runs for the project as FAILED.

    Called from baseline failure paths so waiting PRs are unblocked.
    Exceptions are swallowed to avoid masking the original baseline error.
    """
    try:
        from services.pr_analysis_service import PRAnalysisService

        count = PRAnalysisService.fail_pending_baseline_runs(project_id, reason)
        if count:
            logger.info(
                "_fail_pending_pr_runs: failed %d PENDING_BASELINE runs for project=%s",
                count,
                project_id,
            )
    except Exception as exc:
        logger.warning(
            "_fail_pending_pr_runs: could not fail pending PR runs for project=%s: %s",
            project_id,
            exc,
        )


def _run_baseline_analysis_impl(
    org_id: int,
    project_id: int,
    job_id: str,
    repo_full_name: str = "",
    base_branch: str = "",
):
    """Run baseline analysis and create initial threat model version.

    Uses MetaOrchestratorAgent to analyze the project's repos and
    produce architecture diagram + threat model, then stores the
    result as a versioned baseline.
    """
    repo_full_name, base_branch = _resolve_baseline_context(project_id, repo_full_name, base_branch)
    logger.info(
        "Baseline analysis starting: org=%s project=%s job=%s repo=%s branch=%s",
        org_id,
        project_id,
        job_id,
        repo_full_name or "(unresolved)",
        base_branch or "(unresolved)",
    )
    run_id = _persist_baseline_run_start(project_id, job_id, repo_full_name, base_branch)
    try:
        with get_db_session() as session:
            from database.models.project_models import project_repositories

            repos = (
                session.query(OrgRepository)
                .join(project_repositories, project_repositories.c.repo_id == OrgRepository.id)
                .filter(project_repositories.c.project_id == project_id)
                .all()
            )
            repo_payloads = [
                {
                    "full_name": r.full_name,
                    "owner": r.owner,
                    "name": r.name,
                    "provider": r.provider,
                    "default_branch": r.default_branch or "main",
                    "selected_branch": (
                        base_branch if base_branch and r.full_name == repo_full_name else (r.default_branch or "main")
                    ),
                    "id": r.id,
                    "project_repo_id": r.id,
                    "org_repository_id": r.id,
                }
                for r in repos
            ]

        if not repo_payloads:
            error_msg = "No repositories"
            logger.warning("No repos for project %s — cannot run baseline", project_id)
            _persist_baseline_run_end(run_id, success=False, error_message=error_msg)
            _fail_pending_pr_runs(project_id, f"Baseline failed: {error_msg}")
            return {"ok": False, "error": error_msg}

        from project_analysis.meta_orchestrator_agent import MetaOrchestratorAgent
        from project_analysis.project_git_helper import clone_project_repositories_for_org
        from project_analysis.workspace import ensure_workspace_dirs, write_repo_connections_file

        ensure_workspace_dirs(project_id, org_id=org_id)

        loop = _get_or_create_event_loop()
        try:
            cloned_repos = loop.run_until_complete(
                clone_project_repositories_for_org(org_id, project_id, repo_payloads)
            )
        except Exception as e:
            error_msg = f"Repository clone failed: {e}"
            logger.exception(
                "Repository clone failed for baseline project %s: %s",
                project_id,
                e,
            )
            _persist_baseline_run_end(run_id, success=False, error_message=error_msg)
            _fail_pending_pr_runs(project_id, f"Baseline failed: {error_msg}")
            return {"ok": False, "error": error_msg}

        write_repo_connections_file(project_id, cloned_repos, [], org_id=org_id)

        loop.run_until_complete(
            MetaOrchestratorAgent().run(
                project_id=project_id,
                cloned_repos=cloned_repos,
                org_id=org_id,
            )
        )
        _write_dependencies_baseline_artifact(project_id, org_id, cloned_repos)

        artifacts = _load_baseline_artifacts(project_id, org_id=org_id)
        threat_model = artifacts.get("validated_threat_model") or artifacts.get("threat_model")
        persisted_baseline_id = 0
        if threat_model:
            sca_payload = _run_sca_for_baseline_snapshot(
                project_id=project_id,
                org_id=org_id,
                repo_full_name=repo_full_name,
                base_branch=base_branch,
                run_id=run_id,
            )
            if sca_payload:
                from services.sca.project_analysis import (
                    build_project_analysis_sca_findings,
                    merge_sca_findings_into_threat_model,
                )

                threat_model = merge_sca_findings_into_threat_model(
                    threat_model,
                    build_project_analysis_sca_findings(sca_payload),
                )
            version = ThreatModelService.create_initial_baseline(
                project_id=project_id,
                architecture_mermaid=artifacts.get("architecture_mermaid", ""),
                threat_model=threat_model,
                sca_result=sca_payload,
                created_by="baseline_analysis",
                base_branch=base_branch,
            )
            logger.info(
                "Baseline v%s created for project %s (job %s branch=%s)",
                version,
                project_id,
                job_id,
                base_branch or "default",
            )
            # Fetch the baseline id for the run record
            try:
                with get_db_session() as _s:
                    from database.models.threat_model_models import ThreatModelBaseline

                    bl = (
                        _s.query(ThreatModelBaseline)
                        .filter(ThreatModelBaseline.project_id == project_id)
                        .order_by(ThreatModelBaseline.version.desc())
                        .first()
                    )
                    if bl:
                        persisted_baseline_id = bl.id
            except Exception:
                pass

            # Extract severity summary from threat model for the run record
            severity_counts: dict = {}
            total_findings = 0
            try:
                findings = threat_model.get("findings") or []
                total_findings = len(findings)
                for f in findings:
                    sev = (f.get("severity") or "low").lower()
                    severity_counts[sev] = severity_counts.get(sev, 0) + 1
            except Exception:
                pass

            _persist_baseline_run_end(
                run_id,
                success=True,
                baseline_id=persisted_baseline_id,
                severity_counts=severity_counts,
                total_findings=total_findings,
                risk_direction="stable",
            )
        else:
            error_msg = "No threat model produced"
            logger.warning(
                "Baseline analysis produced no threat model for project %s",
                project_id,
            )
            _persist_baseline_run_end(run_id, success=False, error_message=error_msg)
            _fail_pending_pr_runs(project_id, f"Baseline failed: {error_msg}")
            return {"ok": False, "error": error_msg}

        return {"ok": True, "project_id": project_id, "job_id": job_id}

    except Exception as e:
        logger.exception(
            "Baseline analysis failed for project %s: %s",
            project_id,
            e,
        )
        _persist_baseline_run_end(run_id, success=False, error_message=str(e))
        _fail_pending_pr_runs(project_id, f"Baseline analysis exception: {e}")
        return {"ok": False, "error": str(e)}


@celery.task(
    name=TASK_RUN_BASELINE_ANALYSIS,
    queue="analysis",
    soft_time_limit=_ANALYSIS_SOFT_LIMIT_SEC,
    time_limit=_ANALYSIS_HARD_LIMIT_SEC,
    bind=True,
    max_retries=2,
    default_retry_delay=120,
    base=ChainableTask,
)
def run_baseline_analysis(
    self,
    org_id: int,
    project_id: int,
    job_id: str,
    repo_full_name: str = "",
    base_branch: str = "",
):
    """Run baseline analysis and create initial threat model version.

    Uses MetaOrchestratorAgent to analyse the project's repos and produce
    an architecture diagram + threat model, then stores the result as a
    versioned baseline.

    Any follow-up task (e.g. re-running PR analysis) is driven entirely by
    ``chain_next`` / ``chain_if_key`` kwargs passed at dispatch time —
    ``ChainableTask`` handles the re-queue; this body is chain-unaware.
    """
    logger.info(
        "Baseline analysis starting: org=%s project=%s job=%s repo=%s branch=%s",
        org_id,
        project_id,
        job_id,
        repo_full_name or "-",
        base_branch or "default",
    )
    return _run_baseline_analysis_impl(
        org_id,
        project_id,
        job_id,
        repo_full_name=repo_full_name,
        base_branch=base_branch,
    )


@celery.task(
    name=TASK_DISPATCH_PENDING_PR_ANALYSES,
    queue="analysis",
    bind=True,
    max_retries=1,
    default_retry_delay=30,
    base=ChainableTask,
)
def dispatch_pending_pr_analyses(
    self,
    org_id: int,
    project_id: int,
    **kwargs,
):
    """Fan-out task: dispatch run_pr_analysis_pipeline for all PENDING_BASELINE PRs.

    Called as chain_next after baseline analysis completes successfully.
    Picks up every PRAnalysisRun in PENDING_BASELINE state for the project
    and dispatches individual analysis tasks, transitioning each to IN_PROGRESS.

    Extra kwargs (forwarded by ChainableTask from the baseline result) are
    accepted but ignored — the fan-out reads DB state, not inline args.
    """
    logger.info(
        "dispatch_pending_pr_analyses: org=%s project=%s",
        org_id,
        project_id,
    )
    try:
        from services.pr_analysis_service import PRAnalysisService

        result = PRAnalysisService.dispatch_pending_pr_analyses(
            org_id=org_id,
            project_id=project_id,
        )
        logger.info(
            "dispatch_pending_pr_analyses: project=%s dispatched=%d failed=%d",
            project_id,
            result.get("dispatched", 0),
            result.get("failed", 0),
        )
        return {"ok": True, **result}
    except Exception as exc:
        logger.exception(
            "dispatch_pending_pr_analyses failed for project=%s: %s",
            project_id,
            exc,
        )
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Layer 3 — PR & Commit Lineage (Agent Decision Trail)
# ---------------------------------------------------------------------------


def _link_traces_to_pr_impl(self_task, pr_run_id: int) -> dict:
    """Core implementation for link_traces_to_pr — extracted for testability.

    Algorithm
    ---------
    1. Load the PRAnalysisRun row and resolve org_id via the Project model.
    2. Load existing ``contributed_to_pr`` edge source_ids to ensure
       idempotency — safe to re-run without creating duplicate edges.
    3. Process traces in batches of BATCH_SIZE to bound memory usage.
    4. Bulk-insert ``trace → "contributed_to_pr" → pr_number`` edges.
    5. Back-fill agent_traces.pr_phase = "pre_pr" for all matching traces.

    Args:
        self_task: The Celery task instance (used for .retry()).
        pr_run_id: Primary key of the PRAnalysisRun to process.
    """
    from datetime import timedelta

    from sqlalchemy import and_, select

    from database.models.governance_models import AgentTrace
    from database.models.metrics_models import TraceRelationship
    from database.models.pr_analysis_models import PRAnalysisRun
    from database.models.project_models import Project
    from services.metrics.relationship_builder import build_trace_relationship

    BATCH_SIZE = 200

    logger.info("link_traces_to_pr: pr_run_id=%s", pr_run_id)

    try:
        with get_db_session() as db:
            pr_run = db.get(PRAnalysisRun, pr_run_id)
            if not pr_run:
                logger.warning("link_traces_to_pr: PRAnalysisRun %s not found", pr_run_id)
                return {"ok": False, "error": "pr_run not found"}

            if not pr_run.source_branch:
                logger.info(
                    "link_traces_to_pr: pr_run %s has no source_branch — skipping",
                    pr_run_id,
                )
                return {"ok": True, "linked": 0, "skipped": "no_source_branch"}

            # Resolve org_id via Project model (correct FK path)
            project = db.get(Project, pr_run.project_id)
            org_id: Optional[int] = project.org_id if project else None

            lookback_start = pr_run.created_at - timedelta(days=30)
            lookback_end = pr_run.created_at
            pr_number_str = str(pr_run.pr_number)

            # Idempotency: load trace_ids already linked to this PR
            existing_linked: set[str] = set(
                row[0]
                for row in db.execute(
                    select(TraceRelationship.source_id).where(
                        and_(
                            TraceRelationship.target_id == pr_number_str,
                            TraceRelationship.relationship == "contributed_to_pr",
                        )
                    )
                ).fetchall()
            )

            # Paginate the trace query to avoid loading unbounded rows into memory
            offset = 0
            total_linked = 0

            while True:
                batch = (
                    db.query(AgentTrace)
                    .filter(
                        AgentTrace.branch_name == pr_run.source_branch,
                        AgentTrace.created_at >= lookback_start,
                        AgentTrace.created_at <= lookback_end,
                    )
                    .order_by(AgentTrace.id)
                    .offset(offset)
                    .limit(BATCH_SIZE)
                    .all()
                )
                if not batch:
                    break

                for trace in batch:
                    effective_org = org_id or trace.org_id
                    trace_id_str = str(trace.id)

                    # Skip traces already wired (idempotency)
                    if trace_id_str not in existing_linked and effective_org:
                        build_trace_relationship(
                            db=db,
                            org_id=effective_org,
                            source_type="trace",
                            source_id=trace_id_str,
                            target_type="pr",
                            target_id=pr_number_str,
                            relationship="contributed_to_pr",
                            metadata={
                                "pr_run_id": pr_run_id,
                                "source_branch": pr_run.source_branch,
                                "repo": pr_run.repo_full_name,
                            },
                        )
                        existing_linked.add(trace_id_str)

                    # Back-fill pr_phase label — only if not yet set
                    if trace.pr_phase is None:
                        trace.pr_phase = "pre_pr"

                    total_linked += 1

                db.commit()
                offset += BATCH_SIZE

            logger.info(
                "link_traces_to_pr: pr_run=%s source_branch=%s linked=%s",
                pr_run_id,
                pr_run.source_branch,
                total_linked,
            )
            return {"ok": True, "linked": total_linked}

    except Exception as exc:
        logger.exception(
            "link_traces_to_pr failed for pr_run=%s: %s",
            pr_run_id,
            exc,
        )
        raise self_task.retry(exc=exc)


@celery.task(
    name=TASK_LINK_TRACES_TO_PR,
    queue="low_priority",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    base=ChainableTask,
)
def link_traces_to_pr(self, pr_run_id: int, **kwargs):
    """Wire agent_traces → TraceRelationship edges for a completed PR.

    Thin Celery wrapper — delegates to ``_link_traces_to_pr_impl``.
    """
    return _link_traces_to_pr_impl(self, pr_run_id)
