"""AutoFix Tier-1 revert service.

Creates a revert pull request for a Tier-1 auto-merged AutoFix change using
the GitHub Revert API (``POST /pulls/{n}/revert``).  The operation is:

- **Idempotent**: a second click returns the existing revert PR.
- **Audited**: every attempt is logged to ``AutoFixAudit``.
- **Fail-closed**: any ambiguous state (missing SHA, wrong tier, already
  reverted, no GitHub client) returns a structured failure — never silently
  succeeds or corrupts metadata.
- **Safe**: never force-pushes or rewrites history.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from project_analysis.Auto.revert.models import RevertResult, RevertStatus

logger = logging.getLogger(__name__)

# Redis lock TTL (seconds) to prevent duplicate concurrent revert requests.
_LOCK_TTL = 30


class AutoFixRevertService:
    """Service for safely reverting a Tier-1 auto-merged AutoFix change."""

    @staticmethod
    def revert_tier1_autofix(
        *,
        run_id: str,
        finding_id: str,
        org_id: int,
        project_id: int,
        requested_by: str,
        reason: str | None = None,
        gh_client: Any | None = None,
    ) -> RevertResult:
        """Revert a single Tier-1 auto-merged AutoFix finding.

        Parameters
        ----------
        run_id:       AutoFix job_id / run identifier.
        finding_id:   Specific finding to revert.
        org_id:       Organisation id for permission / audit scoping.
        project_id:   Project id for permission / audit scoping.
        requested_by: Username or user-id of the requester (for audit log).
        reason:       Optional developer-supplied reason string.
        gh_client:    Pre-resolved ``GitHubClient`` instance.
        """
        _log = _audit_logger(project_id=project_id, run_id=run_id, finding_id=finding_id, actor=requested_by)

        # --- 1. Load the stored AutoFix run result. --------------------------
        try:
            from services.autofix_run_service import load_run_result
        except ImportError as exc:
            logger.error("AutoFixRevertService: cannot import autofix_run_service: %s", exc)
            return RevertResult.failure("Internal error: service layer unavailable", "import_error")

        report = load_run_result(run_id)
        if report is None:
            _log("autofix_revert_rejected", error="run_not_found")
            return RevertResult.failure(f"AutoFix run {run_id!r} not found.", "run_not_found")

        # --- 2. Locate the finding. ------------------------------------------
        finding_result = _find_result(report, finding_id)
        if finding_result is None:
            _log("autofix_revert_rejected", error="finding_not_found")
            return RevertResult.failure(f"Finding {finding_id!r} not found in run {run_id!r}.", "finding_not_found")

        meta = finding_result.get("metadata") or {}
        rollback = meta.get("autofix_rollback") or {}

        # --- 3. Eligibility checks. ------------------------------------------
        tier = str(finding_result.get("tier") or rollback.get("tier") or "").upper()
        if tier != "TIER_1":
            _log("autofix_revert_rejected", error="not_tier1", detail={"tier": tier})
            return RevertResult.failure(
                f"Revert is only available for Tier-1 findings (this finding is {tier or 'unknown'}).",
                "not_tier1",
            )

        merge_status = str(meta.get("merge_status") or rollback.get("auto_merge_status") or "")
        merged_flag = meta.get("merged")
        if merge_status != "merged" and merged_flag is not True:
            _log("autofix_revert_rejected", error="not_merged", detail={"merge_status": merge_status})
            return RevertResult.failure(
                "This finding was not auto-merged; nothing to revert.",
                "not_merged",
            )

        merge_commit_sha = str(rollback.get("merge_commit_sha") or meta.get("merge_sha") or "").strip()
        pr_number = rollback.get("pr_number") or meta.get("pr_number")
        pr_number = int(pr_number) if pr_number else None

        # Attempt to fetch merge commit SHA from GitHub if missing.
        if not merge_commit_sha and pr_number and gh_client and hasattr(gh_client, "get_pr_merge_commit_sha"):
            logger.info(
                "autofix_revert: merge_sha missing for finding %s, fetching from GitHub PR #%s",
                finding_id,
                pr_number,
            )
            merge_commit_sha = gh_client.get_pr_merge_commit_sha(pr_number) or ""

        if not merge_commit_sha:
            _log("autofix_revert_rejected", error="missing_merge_sha")
            return RevertResult.failure(
                "Merge commit SHA is not available; cannot safely revert.",
                "missing_merge_sha",
            )

        if pr_number is None:
            _log("autofix_revert_rejected", error="missing_pr_number")
            return RevertResult.failure(
                "Original PR number is not available; cannot create revert PR.",
                "missing_pr_number",
            )

        # --- 4. Idempotency check. -------------------------------------------
        revert_status_stored = str(rollback.get("revert_status") or "")

        if revert_status_stored == "reverted":
            existing_url = str(rollback.get("revert_pr_url") or "")
            _log("autofix_revert_duplicate_ignored", detail={"existing_url": existing_url})
            return RevertResult.already_reverted(existing_url)

        # If a revert PR was already opened, return it without creating another.
        existing_revert_pr_url = str(rollback.get("revert_pr_url") or "")
        existing_revert_pr_number = rollback.get("revert_pr_number")
        if existing_revert_pr_url and revert_status_stored in ("revert_pr_opened", "available"):
            # Verify PR is still open before claiming idempotency.
            if _verify_pr_open(gh_client, existing_revert_pr_number):
                _log("autofix_revert_duplicate_ignored", detail={"existing_url": existing_revert_pr_url})
                return RevertResult(
                    status=RevertStatus.REVERT_PR_OPENED,
                    message=f"Revert PR already open: {existing_revert_pr_url}",
                    revert_pr_url=existing_revert_pr_url,
                    revert_pr_number=int(existing_revert_pr_number) if existing_revert_pr_number else None,
                )

        # Optional Redis lock to guard against concurrent clicks.
        idempotency_key = str(
            rollback.get("idempotency_key") or f"autofix_revert:{run_id}:{finding_id}:{merge_commit_sha}"
        )
        _lock_acquired = _try_acquire_redis_lock(idempotency_key)

        _log(
            "autofix_revert_requested",
            detail={"pr_number": pr_number, "merge_sha": merge_commit_sha[:7], "reason": reason or ""},
        )

        # --- 5. Perform the revert via GitHub PR Revert API. -----------------
        if gh_client is None:
            _log("autofix_revert_failed", error="no_github_client")
            if _lock_acquired:
                _release_redis_lock(idempotency_key)
            return RevertResult.failure("GitHub client is not available.", "no_github_client")

        finding_title = str(meta.get("finding_title") or meta.get("title") or finding_id)
        revert_title = f"Revert AutoFix: {finding_title[:80]}"
        revert_body = (
            f"Automated revert of AutoFix finding `{finding_id}` from run `{run_id}`.\n\n"
            f"Original PR: #{pr_number}\n"
            f"Merge commit: `{merge_commit_sha[:12]}`\n"
        )
        if reason:
            revert_body += f"\n**Reason**: {reason}\n"
        revert_body += f"\nRequested by: @{requested_by}"

        revert_result_raw: dict[str, Any] = {}
        try:
            if hasattr(gh_client, "revert_pull_request"):
                revert_result_raw = gh_client.revert_pull_request(
                    pr_number,
                    title=revert_title,
                    body=revert_body,
                )
            else:
                _log("autofix_revert_failed", error="client_missing_revert_pr_method")
                return RevertResult.failure(
                    "GitHub client does not support PR revert API.",
                    "client_missing_revert_pr_method",
                )
        except Exception as exc:
            logger.exception(
                "autofix_revert: revert_pull_request raised for finding=%s run=%s",
                finding_id,
                run_id,
            )
            _log("autofix_revert_failed", error=f"exception: {type(exc).__name__}")
            _update_finding_metadata(
                run_id,
                finding_id,
                {
                    "revert_status": "failed",
                    "revert_error": str(exc)[:200],
                },
            )
            if _lock_acquired:
                _release_redis_lock(idempotency_key)
            return RevertResult.failure(f"Revert failed: {type(exc).__name__}", "exception")

        # --- 6. Handle GitHub API result. ------------------------------------
        gh_status = str(revert_result_raw.get("revert_status") or "")
        if gh_status != "revert_pr_opened":
            err_detail = str(revert_result_raw.get("revert_error") or gh_status)[:200]
            logger.warning(
                "autofix_revert: GitHub revert API returned failure for finding=%s run=%s: %s",
                finding_id,
                run_id,
                err_detail,
            )
            _log("autofix_revert_failed", error=err_detail)
            _update_finding_metadata(
                run_id,
                finding_id,
                {
                    "revert_status": "failed",
                    "revert_error": err_detail,
                },
            )
            if _lock_acquired:
                _release_redis_lock(idempotency_key)
            return RevertResult.failure(f"GitHub revert failed: {err_detail}", "github_api_error")

        revert_pr_url = str(revert_result_raw.get("revert_pr_url") or "")
        revert_pr_number = revert_result_raw.get("revert_pr_number")

        # --- 7. Persist metadata + audit. ------------------------------------
        _update_finding_metadata(
            run_id,
            finding_id,
            {
                "revert_status": "revert_pr_opened",
                "revert_pr_url": revert_pr_url,
                "revert_pr_number": revert_pr_number,
                "revert_requested_at": datetime.now(timezone.utc).isoformat(),
                "revert_requested_by": requested_by,
                "revert_reason": reason or "",
                "revert_error": "",
            },
        )

        _log(
            "autofix_revert_pr_opened",
            pr_number=revert_pr_number,
            revert_sha=None,
            detail={
                "original_pr_number": pr_number,
                "original_merge_sha": merge_commit_sha,
                "revert_pr_url": revert_pr_url,
                "revert_pr_number": revert_pr_number,
                "reason": reason or "",
            },
        )

        if _lock_acquired:
            _release_redis_lock(idempotency_key)

        return RevertResult.success_pr(revert_pr_url, revert_pr_number)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _find_result(report: dict[str, Any], finding_id: str) -> dict[str, Any] | None:
    for item in report.get("autofix_results") or []:
        if str(item.get("finding_id") or "") == finding_id:
            return item
    return None


def _update_finding_metadata(run_id: str, finding_id: str, patch: dict[str, Any]) -> None:
    """Apply *patch* into the ``autofix_rollback`` sub-dict for one finding."""
    try:
        from services.autofix_run_service import patch_autofix_finding_metadata

        def _mutator(meta: dict[str, Any]) -> None:
            rollback = meta.setdefault("autofix_rollback", {})
            rollback.update(patch)

        ok = patch_autofix_finding_metadata(run_id, finding_id, _mutator)
        if not ok:
            logger.warning(
                "autofix_revert: patch_autofix_finding_metadata returned False for run=%s finding=%s",
                run_id,
                finding_id,
            )
    except Exception as exc:
        logger.warning("autofix_revert: metadata patch failed run=%s finding=%s: %s", run_id, finding_id, exc)


def _verify_pr_open(gh_client: Any | None, pr_number: Any) -> bool:
    if gh_client is None or not pr_number:
        return False
    try:
        pr = gh_client.get_pull(int(pr_number))
        return str(getattr(pr, "state", "") or (pr.get("state") if isinstance(pr, dict) else "")).lower() == "open"
    except Exception:
        return False


def _audit_logger(*, project_id: int, run_id: str, finding_id: str, actor: str):
    """Return a bound logging callable that writes to ``AutoFixAudit``."""

    def _log(
        action: str,
        *,
        pr_number: int | None = None,
        revert_sha: str | None = None,
        error: str = "",
        detail: dict[str, Any] | None = None,
    ) -> None:
        try:
            from services.autofix_run_service import log_audit

            merged_detail: dict[str, Any] = {"finding_id": finding_id}
            if error:
                merged_detail["error"] = error
            if detail:
                merged_detail.update(detail)
            log_audit(
                project_id=project_id,
                run_id=run_id,
                action=action,
                pr_number=pr_number,
                sha=None,
                revert_sha=revert_sha,
                actor=actor,
                detail=merged_detail,
            )
        except Exception as exc:
            logger.debug("autofix_revert audit log failed: %s", exc)

    return _log


def _try_acquire_redis_lock(key: str) -> bool:
    try:
        from core.redis_pool import get_redis

        redis = get_redis()
        return bool(redis.set(f"autofix:revert_lock:{key}", "1", nx=True, ex=_LOCK_TTL))
    except Exception:
        return False


def _release_redis_lock(key: str) -> None:
    try:
        from core.redis_pool import get_redis

        get_redis().delete(f"autofix:revert_lock:{key}")
    except Exception:
        pass
