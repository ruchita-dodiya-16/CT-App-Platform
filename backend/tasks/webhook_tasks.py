"""Webhook processing tasks — dispatched from v1 plugin webhook handlers.

Primary entry point: ``process_webhook_event`` receives a
``UnifiedEventContract`` dict and routes by ``category`` /
``event_type``.  The legacy per-provider tasks below are kept for
backward compatibility but are no longer the primary dispatch path.
"""

import json
import logging
from datetime import datetime, timezone

from celery_app import celery
from database.db import get_db_session
from database.models.integration_models import WebhookEvent
from services.brain_bridge.identity import resolve_change_identity

logger = logging.getLogger(__name__)


def _mark_processed(
    event_id: int,
    status: str = "processed",
    error: str = None,
):
    with get_db_session() as session:
        event = session.query(WebhookEvent).filter(WebhookEvent.id == event_id).first()
        if event:
            event.status = status
            event.processed_at = datetime.now(timezone.utc)
            if error:
                event.error_message = error


@celery.task(name="tasks.webhook_tasks.process_github_webhook")
def process_github_webhook(event_id: int, raw_payload: str):
    """[DEPRECATED] Use process_webhook_event instead. Kept for backward compat."""
    try:
        payload = json.loads(raw_payload)
        event = payload.get("action", "unknown")
        event_type = "push"

        if "pull_request" in payload:
            event_type = "pull_request"
            pr = payload["pull_request"]
            logger.info(
                "GitHub PR event_id=%s #%s action=%s",
                event_id,
                pr.get("number"),
                event,
            )
        elif "commits" in payload:
            event_type = "push"
            ref = payload.get("ref", "")
            n = len(payload.get("commits", []))
            logger.info(
                "GitHub push event_id=%s ref=%s commits=%d",
                event_id,
                ref,
                n,
            )
        elif "workflow_run" in payload:
            event_type = "workflow_run"
            wf = payload["workflow_run"]
            logger.info(
                "GitHub workflow event_id=%s name=%s conclusion=%s",
                event_id,
                wf.get("name"),
                wf.get("conclusion"),
            )
        elif "check_run" in payload:
            event_type = "check_run"
        elif "release" in payload:
            event_type = "release"
        elif "deployment" in payload:
            event_type = "deployment"
        elif "alert" in payload:
            event_type = "security_alert"
        else:
            logger.info(
                "GitHub event_id=%s action=%s",
                event_id,
                event,
            )

        _mark_processed(event_id, "processed")
        return {
            "ok": True,
            "event_type": event_type,
            "action": event,
        }
    except Exception as e:
        logger.exception(
            "Failed to process GitHub webhook %s",
            event_id,
        )
        _mark_processed(event_id, "failed", str(e))
        return {"ok": False, "error": str(e)}


@celery.task(name="tasks.webhook_tasks.process_slack_webhook")
def process_slack_webhook(event_id: int, raw_payload: str):
    """[DEPRECATED] Use process_webhook_event instead. Kept for backward compat."""
    try:
        payload = json.loads(raw_payload)
        event = payload.get("event", {})
        event_type = event.get("type", "unknown")
        team_id = payload.get("team_id", "")

        if event_type == "message":
            subtype = event.get("subtype", "")
            channel = event.get("channel", "")
            logger.info(
                "Slack message event_id=%s channel=%s subtype=%s team=%s",
                event_id,
                channel,
                subtype or "normal",
                team_id,
            )
        elif event_type == "app_mention":
            logger.info(
                "Slack app_mention event_id=%s channel=%s team=%s",
                event_id,
                event.get("channel", ""),
                team_id,
            )
        elif event_type in (
            "channel_created",
            "channel_archive",
            "channel_unarchive",
        ):
            ch = event.get("channel", {})
            logger.info(
                "Slack %s event_id=%s channel=%s team=%s",
                event_type,
                event_id,
                ch.get("name", "") if isinstance(ch, dict) else ch,
                team_id,
            )
        elif event_type in (
            "member_joined_channel",
            "member_left_channel",
        ):
            logger.info(
                "Slack %s event_id=%s user=%s channel=%s",
                event_type,
                event_id,
                event.get("user", ""),
                event.get("channel", ""),
            )
        elif event_type == "team_join":
            u = event.get("user", {})
            logger.info(
                "Slack team_join event_id=%s user=%s",
                event_id,
                u.get("name", "") if isinstance(u, dict) else u,
            )
        else:
            logger.info(
                "Slack event_id=%s type=%s team=%s",
                event_id,
                event_type,
                team_id,
            )

        _mark_processed(event_id, "processed")
        return {
            "ok": True,
            "event_type": event_type,
        }
    except Exception as e:
        logger.exception(
            "Failed to process Slack webhook %s",
            event_id,
        )
        _mark_processed(event_id, "failed", str(e))
        return {"ok": False, "error": str(e)}


@celery.task(name="tasks.webhook_tasks.process_jira_webhook")
def process_jira_webhook(event_id: int, raw_payload: str):
    """[DEPRECATED] Use process_webhook_event instead. Kept for backward compat."""
    try:
        logger.info("Jira webhook event_id=%s", event_id)
        _mark_processed(event_id, "processed")
        return {"ok": True}
    except Exception as e:
        logger.exception(
            "Failed to process Jira webhook %s",
            event_id,
        )
        _mark_processed(event_id, "failed", str(e))
        return {"ok": False, "error": str(e)}


@celery.task(name="tasks.webhook_tasks.process_azure_devops_webhook")
def process_azure_devops_webhook(event_id: int, raw_payload: str):
    """[DEPRECATED] Use process_webhook_event instead. Kept for backward compat."""
    try:
        payload = json.loads(raw_payload)
        event_type = payload.get("eventType", "unknown")
        resource = payload.get("resource") or {}

        if event_type == "git.push":
            repo = resource.get("repository") or {}
            logger.info(
                "ADO push event_id=%s repo=%s commits=%d",
                event_id,
                repo.get("name"),
                len(resource.get("commits") or []),
            )
        elif event_type.startswith("git.pullrequest"):
            logger.info(
                "ADO PR event_id=%s #%s status=%s",
                event_id,
                resource.get("pullRequestId"),
                resource.get("status"),
            )
        elif event_type == "build.complete":
            logger.info(
                "ADO build event_id=%s #%s result=%s",
                event_id,
                resource.get("buildNumber"),
                resource.get("result"),
            )
        else:
            logger.info(
                "ADO event_id=%s type=%s",
                event_id,
                event_type,
            )

        _mark_processed(event_id, "processed")
        return {
            "ok": True,
            "event_type": event_type,
        }
    except Exception as e:
        logger.exception(
            "Failed to process Azure DevOps webhook %s",
            event_id,
        )
        _mark_processed(event_id, "failed", str(e))
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════════════════
# Unified category-driven webhook consumer (primary path)
# ══════════════════════════════════════════════════════


@celery.task(
    name="tasks.webhook_tasks.process_webhook_event",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
)
def process_webhook_event(self, event_id: int, contract_dict: dict):
    """Category-driven webhook processing — provider-agnostic.

    All downstream logic reads contract fields (category, event_type,
    metadata).  Never branches on ``source``.  Retries on transient failures.
    """
    try:
        with get_db_session() as session:
            webhook_event = session.query(WebhookEvent).filter(WebhookEvent.id == event_id).first()
        if webhook_event:
            identity = resolve_change_identity(webhook_event, contract_dict)
            metadata = dict(contract_dict.get("metadata") or {})
            metadata["project_resolution"] = identity.project_resolution
            if identity.change_id is not None:
                metadata["change_id"] = identity.change_id
            if identity.project_id is not None:
                metadata["project_id"] = identity.project_id
            if identity.repo_full_name is not None:
                metadata["repo_full_name"] = identity.repo_full_name
            if identity.pr_number is not None:
                metadata["pr_number"] = identity.pr_number
            if identity.branch is not None:
                metadata["branch"] = identity.branch
            if identity.head_sha is not None:
                metadata["head_sha"] = identity.head_sha
            if identity.change_status is not None:
                metadata["change_status"] = identity.change_status
            contract_dict = {**contract_dict, "metadata": metadata}
        category = contract_dict.get("category", "")
        event_type = contract_dict.get("event_type", "")
        metadata = contract_dict.get("metadata", {})

        logger.info(
            "process_webhook_event event_id=%s category=%s type=%s",
            event_id,
            category,
            event_type,
        )

        if category == "pull_request":
            _handle_pull_request_event(event_id, event_type, metadata)
            review_state = metadata.get("review_state", "")
            if event_type in ("pull_request.submitted", "pull_request.approved") and review_state == "approved":
                _maybe_retry_queued_merge(event_id, metadata)
        elif category == "ci":
            _maybe_retry_queued_merge(event_id, metadata)
        elif category == "commit":
            logger.info(
                "Push event_id=%s ref=%s",
                event_id,
                metadata.get("ref", ""),
            )
            _handle_commit_push(event_id, metadata)
        elif category == "deployment":
            _handle_deployment_event(
                event_id,
                event_type,
                metadata,
            )
        elif category == "security_alert":
            _handle_security_alert_event(
                event_id,
                event_type,
                metadata,
            )
        elif category == "message":
            logger.info(
                "Chat message event_id=%s",
                event_id,
            )
        else:
            logger.info(
                "Webhook event_id=%s cat=%s type=%s (no handler)",
                event_id,
                category,
                event_type,
            )

        _mark_processed(event_id, "processed")
        return {
            "ok": True,
            "category": category,
            "event_type": event_type,
        }
    except Exception as e:
        logger.exception(
            "Failed to process webhook event %s (attempt %d/%d)",
            event_id,
            self.request.retries + 1,
            self.max_retries + 1,
        )
        if self.request.retries < self.max_retries:
            _mark_processed(event_id, "retrying", str(e))
            raise self.retry(exc=e)
        _mark_processed(event_id, "failed", str(e))
        return {"ok": False, "error": str(e)}


def _maybe_retry_queued_merge(event_id: int, metadata: dict) -> None:
    """Check if any PRs in the deferred merge queue match this event and dispatch retry.

    Triggered by CI events (check_suite.completed, check_run.completed,
    workflow_run.completed) and review events (pull_request_review.submitted
    with state=approved). We look up pending queue entries by repo (and
    optionally by PR number) and dispatch ``retry_queued_merge`` for each.
    """
    repo_full_name = metadata.get("repo_full_name") or metadata.get("repository", "")
    if not repo_full_name:
        return

    from services.autofix_merge_queue_service import (
        pending_for_repo_pr,
        pending_prs_for_repo,
    )

    pr_number = metadata.get("pr_number")
    if pr_number:
        entry = pending_for_repo_pr(repo_full_name, int(pr_number))
        if not entry:
            return
        entries = [{"pr_number": entry.pr_number, "project_id": entry.project_id}]
    else:
        entries_raw = pending_prs_for_repo(repo_full_name)
        if not entries_raw:
            return
        entries = [{"pr_number": e["pr_number"], "project_id": e["project_id"]} for e in entries_raw]

    with get_db_session() as session:
        webhook_event = session.query(WebhookEvent).filter(WebhookEvent.id == event_id).first()
        org_id = webhook_event.org_id if webhook_event else None

    if not org_id:
        logger.debug("_maybe_retry_queued_merge: no org_id for event %s", event_id)
        return

    from tasks.autofix_tasks import TASK_RETRY_QUEUED_MERGE

    for entry in entries:
        logger.info(
            "Dispatching deferred merge retry: repo=%s PR=#%s (event_id=%s)",
            repo_full_name,
            entry["pr_number"],
            event_id,
        )
        celery.send_task(
            TASK_RETRY_QUEUED_MERGE,
            args=[org_id, repo_full_name, entry["pr_number"]],
            queue="analysis",
        )


def _handle_pull_request_event(
    event_id: int,
    event_type: str,
    metadata: dict,
):
    """Route pull_request events to the PR analysis pipeline.

    ``synchronize`` (new commit pushed to PR) has special handling:
    - If analysis is IN_PROGRESS or PENDING_BASELINE → revoke + restart with new SHA
    - If analysis is COMPLETED → mark OUTDATED
    - Otherwise → just update latest_head_sha and dispatch fresh run
    """
    with get_db_session() as session:
        webhook_event = session.query(WebhookEvent).filter(WebhookEvent.id == event_id).first()
        org_id = webhook_event.org_id if webhook_event else None

    if not org_id:
        logger.warning("No org_id for webhook event %s", event_id)
        return

    repo_full_name = metadata.get("repo_full_name", "")
    pr_number = metadata.get("pr_number", 0)
    pr_url = metadata.get("pr_url", "")
    base_branch = metadata.get("target_branch", "main")
    head_sha = metadata.get("head_sha") or metadata.get("after") or metadata.get("sha")

    if event_type in ("pull_request.opened", "pull_request.reopened"):
        # New / reopened PR — resolve project and create tracking row, then dispatch
        _handle_pr_opened(
            org_id=org_id,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            pr_url=pr_url,
            base_branch=base_branch,
            head_sha=head_sha,
            metadata=metadata,
            event_id=event_id,
        )

    elif event_type == "pull_request.synchronize":
        # New commit pushed to existing PR — handle according to current state
        _handle_pr_synchronize(
            org_id=org_id,
            repo_full_name=repo_full_name,
            pr_number=pr_number,
            pr_url=pr_url,
            base_branch=base_branch,
            new_head_sha=head_sha or "",
            metadata=metadata,
            event_id=event_id,
        )

    elif event_type == "pull_request.closed":
        merged = metadata.get("merged", False)
        from tasks.pr_analysis_tasks import handle_pr_closed, handle_pr_merged

        if merged:
            logger.info("PR merged: org=%s repo=%s pr=#%s", org_id, repo_full_name, pr_number)
            handle_pr_merged.delay(org_id, repo_full_name, pr_number)
            # Update tracking row
            _set_run_merged_or_discarded(org_id, repo_full_name, pr_number, merged=True)
        else:
            logger.info("PR closed (no merge): org=%s repo=%s pr=#%s", org_id, repo_full_name, pr_number)
            handle_pr_closed.delay(org_id, repo_full_name, pr_number)
            _set_run_merged_or_discarded(org_id, repo_full_name, pr_number, merged=False)

    else:
        logger.info("PR event_id=%s type=%s (no action)", event_id, event_type)


def _resolve_project_for_webhook(org_id: int, repo_full_name: str) -> int | None:
    """Look up the first project_id for a repo via the join table."""
    with get_db_session() as session:
        from database.models.organization_models import OrgRepository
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


def _handle_pr_opened(
    *,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    pr_url: str,
    base_branch: str,
    head_sha: str | None,
    metadata: dict,
    event_id: int,
) -> None:
    """Handle PR opened/reopened — create tracking row and dispatch analysis."""
    from services.pr_analysis_service import PRAnalysisService

    project_id = _resolve_project_for_webhook(org_id, repo_full_name)
    if not project_id:
        # Repository isn't linked to a platform project — nothing to analyze.
        logger.info(
            "webhook: no project for repo=%s org=%s event=%s — skipping PR analysis dispatch",
            repo_full_name,
            org_id,
            event_id,
        )
        return

    # Create or refresh the tracking row
    PRAnalysisService.get_or_create_run(
        project_id=project_id,
        pr_number=pr_number,
        pr_url=pr_url,
        pr_title=metadata.get("pr_title") or metadata.get("title"),
        pr_author=metadata.get("pr_author") or metadata.get("user"),
        repo_full_name=repo_full_name,
        base_branch=base_branch,
        latest_head_sha=head_sha,
    )

    logger.info(
        "Dispatching PR analysis (opened): org=%s repo=%s pr=#%s",
        org_id,
        repo_full_name,
        pr_number,
    )
    PRAnalysisService.dispatch_pr_analysis(
        project_id=project_id,
        pr_number=pr_number,
        org_id=org_id,
        pr_url=pr_url,
        pr_title=metadata.get("pr_title") or metadata.get("title"),
        pr_author=metadata.get("pr_author") or metadata.get("user"),
        repo_full_name=repo_full_name,
        base_branch=base_branch,
        head_sha=head_sha,
    )

    _dispatch_advisory_verify_safe(
        org_id=org_id,
        project_id=project_id,
        pr_number=pr_number,
        repo_full_name=repo_full_name,
        head_sha=head_sha,
    )


def _dispatch_advisory_verify_safe(
    *,
    org_id: int,
    project_id: int,
    pr_number: int,
    repo_full_name: str,
    head_sha: str | None,
) -> None:
    """Fire the advisory verify Celery task (best-effort).

    Looks up the matching :class:`PRAnalysisRun` to attach the run id;
    advisory rows are still useful without it but the dashboard correlates
    on ``pr_run_id`` to dedupe re-fires from synchronize events.
    """
    try:
        from services.pr_analysis_service import PRAnalysisService

        run = PRAnalysisService.get_run(project_id, pr_number, repo_full_name=repo_full_name)
        pr_run_id = run.id if run else 0
        if pr_run_id == 0:
            logger.debug(
                "advisory verify: no pr_run row yet for project=%s pr=#%s — skipping",
                project_id,
                pr_number,
            )
            return
        from tasks.pr_analysis_tasks import verify_pr_advisory

        verify_pr_advisory.apply_async(
            kwargs={
                "org_id": org_id,
                "pr_run_id": pr_run_id,
                "repo_full_name": repo_full_name,
                "pr_number": pr_number,
                "head_sha": head_sha,
            }
        )
    except Exception:  # pragma: no cover - defensive
        logger.debug("advisory verify dispatch failed", exc_info=True)


def _handle_pr_synchronize(
    *,
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    pr_url: str,
    base_branch: str,
    new_head_sha: str,
    metadata: dict,
    event_id: int,
) -> None:
    """Handle PR synchronize (new commit pushed).

    Routing:
    - IN_PROGRESS or PENDING_BASELINE → revoke + restart with new SHA
    - COMPLETED → mark OUTDATED and re-dispatch fresh analysis
    - NOT_RUN / FAILED / OUTDATED → update SHA and dispatch fresh run
    """
    from database.models.pr_analysis_models import ACTIVE_STATUSES, PRAnalysisRunStatus
    from services.pr_analysis_service import PRAnalysisService

    project_id = _resolve_project_for_webhook(org_id, repo_full_name)
    if not project_id:
        # Repository isn't linked to a platform project — nothing to analyze.
        logger.info(
            "synchronize: no project for repo=%s org=%s event=%s — skipping",
            repo_full_name,
            org_id,
            event_id,
        )
        return

    run = PRAnalysisService.get_run(project_id, pr_number, repo_full_name=repo_full_name)

    if run is None:
        # First time we're seeing this PR — create row and dispatch
        logger.info(
            "synchronize: no run found for project=%s pr=#%s — treating as new",
            project_id,
            pr_number,
        )
        PRAnalysisService.get_or_create_run(
            project_id=project_id,
            pr_number=pr_number,
            pr_url=pr_url,
            repo_full_name=repo_full_name,
            base_branch=base_branch,
            latest_head_sha=new_head_sha,
        )
        PRAnalysisService.dispatch_pr_analysis(
            project_id=project_id,
            pr_number=pr_number,
            org_id=org_id,
            pr_url=pr_url,
            repo_full_name=repo_full_name,
            base_branch=base_branch,
            head_sha=new_head_sha,
        )
        return

    status = run.status

    if status in (s.value for s in ACTIVE_STATUSES):
        # Analysis is running — revoke + restart immediately with new SHA
        logger.info(
            "synchronize: analysis %s for project=%s pr=#%s new_sha=%s — revoking + restarting",
            status,
            project_id,
            pr_number,
            new_head_sha,
        )
        PRAnalysisService.revoke_and_restart(
            project_id=project_id,
            pr_number=pr_number,
            new_head_sha=new_head_sha,
            org_id=org_id,
            repo_full_name=repo_full_name,
        )

    elif status == PRAnalysisRunStatus.COMPLETED.value:
        # New commit on an already-analysed PR — mark OUTDATED then re-run
        logger.info(
            "synchronize: re-dispatching analysis for project=%s pr=#%s new_sha=%s (was COMPLETED)",
            project_id,
            pr_number,
            new_head_sha,
        )
        PRAnalysisService.set_outdated(
            project_id, pr_number, new_head_sha, repo_full_name=repo_full_name
        )
        PRAnalysisService.dispatch_pr_analysis(
            project_id=project_id,
            pr_number=pr_number,
            org_id=org_id,
            pr_url=pr_url,
            repo_full_name=repo_full_name,
            base_branch=base_branch,
            head_sha=new_head_sha,
        )

    else:
        # NOT_RUN, FAILED, OUTDATED — update SHA and dispatch fresh run
        logger.info(
            "synchronize: dispatching analysis for project=%s pr=#%s new_sha=%s (status=%s)",
            project_id,
            pr_number,
            new_head_sha,
            status,
        )
        PRAnalysisService.update_latest_sha(
            project_id, pr_number, new_head_sha, repo_full_name=repo_full_name
        )
        PRAnalysisService.dispatch_pr_analysis(
            project_id=project_id,
            pr_number=pr_number,
            org_id=org_id,
            pr_url=pr_url,
            repo_full_name=repo_full_name,
            base_branch=base_branch,
            head_sha=new_head_sha,
        )

    _dispatch_advisory_verify_safe(
        org_id=org_id,
        project_id=project_id,
        pr_number=pr_number,
        repo_full_name=repo_full_name,
        head_sha=new_head_sha,
    )


def _handle_commit_push(
    event_id: int,
    metadata: dict,
) -> None:
    """Handle a push to any branch.

    When the pushed branch matches a project's current baseline branch:
    1. Dispatches a fresh standalone baseline analysis so the threat model
       stays in sync with the latest code on the base branch.
    2. Marks all COMPLETED PR runs targeting that base branch as OUTDATED so
       the UI correctly signals they need re-analysis against the new baseline.

    Push events to feature branches (non-base branches) are ignored.
    """
    from services.pr_analysis_service import PRAnalysisService
    from services.threat_model_service import ThreatModelService

    with get_db_session() as session:
        webhook_event = session.query(WebhookEvent).filter(WebhookEvent.id == event_id).first()
        org_id = webhook_event.org_id if webhook_event else None

    if not org_id:
        logger.warning("commit push: no org_id for event_id=%s — skipping", event_id)
        return

    repo_full_name = metadata.get("repo_full_name") or metadata.get("repository", "")
    ref = metadata.get("ref", "")  # "refs/heads/main"

    # Only react to branch pushes, not tags
    if not ref.startswith("refs/heads/"):
        logger.debug("commit push event_id=%s: ignoring non-branch ref=%s", event_id, ref)
        return

    branch = ref[len("refs/heads/") :]

    project_id = _resolve_project_for_webhook(org_id, repo_full_name)
    if not project_id:
        logger.info(
            "commit push: no project for repo=%s org=%s event=%s — skipping",
            repo_full_name,
            org_id,
            event_id,
        )
        return

    baseline = ThreatModelService.get_current_baseline(project_id)
    baseline_branch = (getattr(baseline, "base_branch", "") or "").strip() if baseline else ""

    if not baseline or not baseline_branch or baseline_branch != branch:
        logger.debug(
            "commit push event_id=%s: branch=%s doesn't match baseline_branch=%s "
            "for project=%s — skipping baseline rebuild",
            event_id,
            branch,
            baseline_branch,
            project_id,
        )
        return

    logger.info(
        "commit push event_id=%s: base branch=%s updated for project=%s "
        "— dispatching baseline rebuild and marking open PRs OUTDATED",
        event_id,
        branch,
        project_id,
    )

    # Rebuild the baseline so subsequent PR analyses use the latest code
    PRAnalysisService.dispatch_baseline_analysis(
        org_id=org_id,
        project_id=project_id,
        repo_full_name=repo_full_name,
        base_branch=branch,
    )

    # Invalidate completed PR analyses based on old baseline (scoped to the repo
    # that was pushed so sibling repos with same-named branches are untouched).
    PRAnalysisService.mark_branch_prs_outdated(
        project_id,
        branch,
        repo_full_name=repo_full_name,
    )

    # Phase 2: Detect revert commits in this push
    reverts = _detect_revert_in_commits(metadata)
    if reverts:
        _mark_reverted_prs(org_id, reverts)


def _mark_reverted_prs(
    org_id: int,
    reverts: list[dict],
) -> None:
    """Mark PRs as reverted based on revert commit detection."""
    from database.models.pr_analysis_models import PRAnalysisRun

    with get_db_session() as session:
        for revert in reverts:
            reverted_sha = revert["reverted_sha"]
            run = (
                session.query(PRAnalysisRun)
                .filter(
                    PRAnalysisRun.org_id == org_id,
                    PRAnalysisRun.latest_head_sha.startswith(
                        reverted_sha[:7],
                    ),
                )
                .first()
            )
            if run and not run.was_reverted:
                run.was_reverted = True
                run.reverted_at = datetime.now(timezone.utc)
                logger.warning(
                    "revert_detected: pr=%s sha=%s reverting_sha=%s",
                    run.pr_number,
                    reverted_sha[:8],
                    revert["reverting_sha"][:8],
                )


def _set_run_merged_or_discarded(
    org_id: int,
    repo_full_name: str,
    pr_number: int,
    merged: bool,
) -> None:
    """Update PRAnalysisRun to MERGED or DISCARDED on PR close."""
    from services.pr_analysis_service import PRAnalysisService

    project_id = _resolve_project_for_webhook(
        org_id,
        repo_full_name,
    )
    if not project_id:
        return
    if merged:
        PRAnalysisService.set_merged(project_id, pr_number, repo_full_name=repo_full_name)
    else:
        PRAnalysisService.set_discarded(
            project_id,
            pr_number,
            repo_full_name=repo_full_name,
        )


# ── Phase 2: Deployment, Revert, Security, Lineage ──────────


def _handle_deployment_event(
    event_id: int,
    event_type: str,
    metadata: dict,
) -> None:
    """Track deployment status on PRAnalysisRun.

    When a deployment succeeds, sets deployed_at and
    deployment_environment on the matching PR tracking row.
    """
    from database.models.pr_analysis_models import PRAnalysisRun

    env = metadata.get("environment", "unknown")
    state = metadata.get("state", "")
    sha = metadata.get("sha") or metadata.get("ref", "")

    if state != "success":
        logger.info(
            "deployment event_id=%s state=%s (not success)",
            event_id,
            state,
        )
        return

    with get_db_session() as session:
        evt = session.query(WebhookEvent).filter(WebhookEvent.id == event_id).first()
        org_id = evt.org_id if evt else None

    if not org_id:
        return

    with get_db_session() as session:
        run = (
            session.query(PRAnalysisRun)
            .filter(
                PRAnalysisRun.org_id == org_id,
                PRAnalysisRun.latest_head_sha == sha,
            )
            .first()
        )
        if run:
            run.deployed_at = datetime.now(timezone.utc)
            run.deployment_environment = env
            logger.info(
                "deployment: pr=%s env=%s sha=%s",
                run.pr_number,
                env,
                sha[:8],
            )


def _detect_revert_in_commits(
    metadata: dict,
) -> list[dict]:
    """Scan commit messages for revert patterns.

    Returns list of dicts with reverted SHA info.
    """
    import re

    revert_re = re.compile(
        r'[Rr]evert\s+"?.*"?\s*'
        r"(?:This reverts commit\s+)?([0-9a-f]{7,40})",
    )

    reverts = []
    for commit in metadata.get("commits", []):
        msg = commit.get("message", "")
        match = revert_re.search(msg)
        if match:
            reverts.append(
                {
                    "reverting_sha": commit.get("id", ""),
                    "reverted_sha": match.group(1),
                    "message": msg[:200],
                }
            )
    return reverts


def _handle_security_alert_event(
    event_id: int,
    event_type: str,
    metadata: dict,
) -> None:
    """Normalise and log security alerts.

    Security alerts are correlated with code attributions to
    determine if the vulnerability was in AI-generated code.
    """
    with get_db_session() as session:
        evt = session.query(WebhookEvent).filter(WebhookEvent.id == event_id).first()
        org_id = evt.org_id if evt else None

    if not org_id:
        return

    alert_type = metadata.get("alert_type", "unknown")
    severity = metadata.get("severity", "unknown")
    file_path = metadata.get("file_path")
    state = metadata.get("state", "open")

    logger.info(
        "security_alert: org=%s type=%s sev=%s file=%s state=%s",
        org_id,
        alert_type,
        severity,
        file_path,
        state,
    )

    if file_path and state == "open":
        _correlate_alert_with_attribution(
            org_id,
            file_path,
            alert_type,
            severity,
        )


def _correlate_alert_with_attribution(
    org_id: int,
    file_path: str,
    alert_type: str,
    severity: str,
) -> None:
    """Check if a security alert is in AI-generated code.

    Phase 3: delegates full defect correlation to defect_correlation service
    which logs a structured ``defect.correlation.result`` event.
    """
    try:
        from services.metrics.defect_correlation import correlate_security_alert

        with get_db_session() as session:
            result = correlate_security_alert(
                session,
                org_id,
                file_path,
                alert_type,
                severity,
            )
            if result.get("origin") == "ai":
                logger.warning(
                    "security_alert_in_ai_code: org=%s file=%s type=%s severity=%s origin=ai confidence=%.2f model=%s",
                    org_id,
                    file_path,
                    alert_type,
                    severity,
                    result.get("confidence", 0.0),
                    result.get("model_id"),
                )
            return
    except Exception as exc:
        logger.debug("_correlate_alert_with_attribution: defect_correlation failed: %s", exc)

    # Legacy fallback: direct attribution lookup
    from database.models.metrics_models import CodeAttribution

    with get_db_session() as session:
        attr = (
            session.query(CodeAttribution)
            .filter(
                CodeAttribution.org_id == org_id,
                CodeAttribution.file_path == file_path,
                CodeAttribution.contributor_type == "ai",
            )
            .order_by(CodeAttribution.created_at.desc())
            .first()
        )
        if attr:
            logger.warning(
                "security_alert_in_ai_code: org=%s file=%s type=%s severity=%s model=%s",
                org_id,
                file_path,
                alert_type,
                severity,
                attr.model_id,
            )


def _try_build_pr_lineage(
    org_id: int,
    pr_run,
    metadata: dict,
) -> None:
    """Attempt to build lineage link for a PR."""
    try:
        from services.metrics.pr_lineage_service import (
            build_lineage,
        )

        with get_db_session() as session:
            build_lineage(
                db=session,
                org_id=org_id,
                child_pr_id=pr_run.id,
                pr_title=(metadata.get("pr_title") or metadata.get("title", "")),
                pr_body=metadata.get("body", ""),
                branch_name=(metadata.get("head_branch") or metadata.get("source_branch", "")),
                commit_messages=metadata.get(
                    "commit_messages",
                    [],
                ),
                files_changed=metadata.get(
                    "files_changed",
                    [],
                ),
            )
    except Exception as exc:
        logger.warning(
            "pr_lineage: org=%s pr=%s failed: %s",
            org_id,
            pr_run.id,
            exc,
        )
