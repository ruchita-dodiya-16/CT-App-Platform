"""Auto-revert service — closes PR and reverts autofix branch (D1-T4)."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from project_analysis.Auto.watchdog.models import (
    WatchdogIncident,
    WatchdogVerdict,
    WatchdogWindow,
)
from project_analysis.Auto.watchdog.persistence import WatchdogPersistence

if TYPE_CHECKING:
    from project_analysis.Auto.github.client import GitHubClient

logger = logging.getLogger(__name__)

# In-memory idempotency store for Slack-triggered reverts.
# Format: {idempotency_key: revert_result_dict}
_REVERT_IDEMPOTENCY_CACHE: dict[str, dict[str, Any]] = {}


async def trigger_revert(
    *,
    org_id: int,
    project_id: str,
    run_id: str,
    finding_id: str,
    merge_sha: str,
    pr_number: int | None,
    branch: str,
    idempotency_key: str = "",
) -> dict[str, Any]:
    """Idempotent Slack-triggered revert for a Tier-1 auto-merged fix.

    Checks an in-memory idempotency cache (keyed by ``idempotency_key``)
    before creating a new revert PR.  Also checks the AutoFix DB for existing
    revert records when a DB session is available.

    Returns a result dict:
      success   : bool
      pr_url    : str (revert PR URL) or ""
      error     : str or ""
      idempotent: bool (True if the revert was already done before)
    """
    if not idempotency_key:
        idempotency_key = f"revert:{finding_id}:{merge_sha}:{pr_number}"

    # Fast path: already processed.
    if idempotency_key in _REVERT_IDEMPOTENCY_CACHE:
        cached = _REVERT_IDEMPOTENCY_CACHE[idempotency_key]
        logger.info("Revert already processed for key %s (idempotent)", idempotency_key)
        return {**cached, "idempotent": True}

    # Check DB for an existing revert record for this finding/run.
    _existing_pr_url: str | None = None
    try:
        from database.db import get_db_session
        from database.models.autofix_run_models import AutoFixAudit

        with get_db_session() as session:
            existing = (
                session.query(AutoFixAudit)
                .filter(
                    AutoFixAudit.run_id == run_id,
                    AutoFixAudit.action == "revert_pr_opened",
                )
                .order_by(AutoFixAudit.created_at.desc())
                .first()
            )
            if existing:
                _existing_pr_url = (existing.detail_json or {}).get("revert_pr_url", "")
    except Exception:
        pass

    if _existing_pr_url:
        result: dict[str, Any] = {
            "success": True,
            "pr_url": _existing_pr_url,
            "error": "",
            "idempotent": True,
        }
        _REVERT_IDEMPOTENCY_CACHE[idempotency_key] = {k: v for k, v in result.items() if k != "idempotent"}
        return result

    # Resolve GitHub client for the org/project.
    github_client: GitHubClient | None = None
    try:
        from project_analysis.Auto.github.client_factory import build_github_client_for_project

        github_client = build_github_client_for_project(org_id=org_id, project_id=project_id)
    except Exception as exc:
        logger.warning("trigger_revert: could not build GitHub client: %s", exc)

    if github_client is None or pr_number is None:
        result = {
            "success": False,
            "pr_url": "",
            "error": "no_github_client_or_pr_number",
            "idempotent": False,
        }
        _REVERT_IDEMPOTENCY_CACHE[idempotency_key] = {k: v for k, v in result.items() if k != "idempotent"}
        return result

    revert_meta = github_client.revert_pull_request(
        pr_number,
        title=f"Revert autofix for finding {finding_id}",
        body=(
            f"This PR reverts the AutoFix Tier-1 auto-merge for finding `{finding_id}`.\n\n"
            f"Original PR: #{pr_number} (merge SHA: `{merge_sha}`)\n"
            f"Run: `{run_id}`\n\nOpened via Slack Revert button."
        ),
    )

    success = revert_meta.get("revert_status") == "revert_pr_opened"
    revert_pr_url = revert_meta.get("revert_pr_url", "")

    result = {
        "success": success,
        "pr_url": revert_pr_url,
        "error": revert_meta.get("revert_error", "") if not success else "",
        "idempotent": False,
    }

    # Persist to DB for future idempotency checks.
    if success:
        try:
            from database.db import get_db_session
            from database.models.autofix_run_models import AutoFixAudit

            with get_db_session() as session:
                audit = AutoFixAudit(
                    run_id=run_id,
                    action="revert_pr_opened",
                    pr_number=pr_number,
                    sha=merge_sha,
                    revert_sha=revert_meta.get("revert_branch", ""),
                    detail_json={
                        "revert_pr_url": revert_pr_url,
                        "revert_pr_number": revert_meta.get("revert_pr_number"),
                        "original_pr_number": pr_number,
                        "merge_sha": merge_sha,
                        "finding_id": finding_id,
                        "project_id": project_id,
                        "idempotency_key": idempotency_key,
                        "triggered_by": "slack_revert_button",
                    },
                )
                session.add(audit)
                session.commit()
        except Exception as exc:
            logger.warning("trigger_revert: DB audit write failed: %s", exc)

    _REVERT_IDEMPOTENCY_CACHE[idempotency_key] = {k: v for k, v in result.items() if k != "idempotent"}
    return result

_AUTOFIX_BRANCH_RE = re.compile(r"^autofix/")


class AutoRevert:
    """Reverts an autofix PR when the watchdog detects a red signal.

    Safety rules:
    - Only operates on branches matching ``autofix/*``
    - Never touches the base/default branch
    - Persists an incident regardless of revert success/failure
    """

    def __init__(
        self,
        github_client: GitHubClient | None,
        persistence: WatchdogPersistence,
        dry_run: bool = False,
    ) -> None:
        self._client = github_client
        self._persistence = persistence
        self._dry_run = dry_run

    def revert(
        self,
        window: WatchdogWindow,
        verdict: WatchdogVerdict,
    ) -> WatchdogIncident:
        """Close the PR and record an incident.

        Returns the persisted ``WatchdogIncident`` with ``revert_status``
        set to ``"completed"`` on success or ``"revert_failed"`` on error.
        """
        incident = WatchdogIncident(
            window_id=window.window_id,
            pr_number=window.pr_number,
            head_sha=window.head_sha,
            branch=window.branch,
            finding_id=window.finding_id,
            project_id=window.project_id,
            verdict=verdict,
            revert_status="pending",
        )

        if not _AUTOFIX_BRANCH_RE.match(window.branch):
            incident.revert_status = "revert_failed"
            incident.revert_error = f"Branch {window.branch!r} does not match autofix/* pattern"
            logger.error("Refusing to revert non-autofix branch: %s", window.branch)
            self._persistence.save_incident(incident)
            return incident

        if self._dry_run:
            logger.info(
                "Watchdog dry-run: would revert PR #%s (window %s) but skipping actual close",
                window.pr_number,
                window.window_id,
            )
            incident.revert_status = "dry_run_skipped"
            self._persistence.save_incident(incident)
            return incident

        if self._client is None:
            incident.revert_status = "revert_failed"
            incident.revert_error = "GitHub client not available"
            self._persistence.save_incident(incident)
            return incident

        try:
            self._comment_and_close(window, verdict)
            incident.revert_status = "completed"
        except Exception as exc:
            incident.revert_status = "revert_failed"
            incident.revert_error = f"{type(exc).__name__}: {str(exc)[:300]}"
            logger.warning(
                "Auto-revert failed for PR #%s (window %s): %s",
                window.pr_number,
                window.window_id,
                exc,
            )

        self._persistence.save_incident(incident)
        return incident

    def _comment_and_close(
        self,
        window: WatchdogWindow,
        verdict: WatchdogVerdict,
    ) -> None:
        assert self._client is not None

        reason_lines = [
            "**AutoFix Watchdog — Auto-Revert**",
            "",
            f"Window `{window.window_id}` detected a red signal and is closing this PR.",
            "",
            f"**Decision:** `{verdict.decision.value}`",
            f"**Reason:** {verdict.reason}",
            "",
            "Monitor results:",
        ]
        for r in verdict.results:
            reason_lines.append(f"- **{r.monitor_name}**: `{r.status.value}` — {r.detail}")
        reason_lines.extend(
            [
                "",
                f"*Timestamp: {datetime.now(timezone.utc).isoformat()}*",
            ]
        )
        body = "\n".join(reason_lines)

        self._client.add_comment(window.pr_number, body)
        self._client.add_labels(window.pr_number, ["autofix:reverted"])
        self._client.close_pr(window.pr_number)
