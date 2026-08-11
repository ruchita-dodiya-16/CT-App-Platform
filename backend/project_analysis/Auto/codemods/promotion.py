"""Codemode promotion pipelines.

Two pipelines:
  1. ``promote_tier1_after_stabilization`` — called after the stabilization
     window (configurable, default 24h) following a Tier-1 auto-merge.  If no
     revert has occurred, extracts the pattern and registers it with the registry.

  2. ``promote_tier2_after_approval`` — called when a Tier-2 PR is approved and
     merged, and CI confirms the merge is stable.  Registers immediately.

Both pipelines:
  - Check the revert status via DB before promoting.
  - Update confidence on re-registration.
  - Quarantine if a revert is found.
  - Emit audit logs.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from project_analysis.Auto.codemods.learned_registry import (
    CodemodeRegistry,
    extract_codemode_from_result,
    get_global_registry,
)

logger = logging.getLogger(__name__)

_DEFAULT_STABILIZATION_HOURS = 24


def promote_tier1_after_stabilization(
    *,
    finding: dict[str, Any],
    patch_diff: str,
    language: str,
    framework: str = "",
    pr_number: int | None = None,
    merge_sha: str = "",
    run_id: str = "",
    merged_at: str = "",
    analysis_root: str | Path | None = None,
    registry: CodemodeRegistry | None = None,
) -> dict[str, Any]:
    """Promote a Tier-1 auto-merged fix to a learned codemode after stabilization.

    Should be called by a background Celery task AFTER the stabilization window
    (default 24h) has elapsed from the merge time.  Checks for reverts before
    registering.

    Returns a result dict with keys:
      ``promoted``       : bool
      ``codemode_id``    : str (if promoted)
      ``reason``         : str (why not promoted, if applicable)
    """
    finding_id = str(finding.get("finding_id") or finding.get("id") or "")

    # Check stabilization window.
    hours = _stabilization_hours()
    if merged_at:
        try:
            merged_dt = datetime.fromisoformat(merged_at.replace("Z", "+00:00"))
            window_end = merged_dt + timedelta(hours=hours)
            if datetime.now(timezone.utc) < window_end:
                remaining = (window_end - datetime.now(timezone.utc)).total_seconds() / 3600
                return {
                    "promoted": False,
                    "reason": f"stabilization_window_not_elapsed ({remaining:.1f}h remaining)",
                }
        except Exception as exc:
            logger.debug("promote_tier1: merged_at parse failed: %s", exc)

    # Check for revert in the DB.
    if _check_finding_reverted(finding_id=finding_id, run_id=run_id, pr_number=pr_number):
        logger.info(
            "promote_tier1: skipping — finding %s was reverted (run=%s)", finding_id, run_id
        )
        return {
            "promoted": False,
            "reason": "finding_was_reverted",
        }

    codemode = extract_codemode_from_result(
        finding=finding,
        patch_diff=patch_diff,
        language=language,
        framework=framework,
        origin="tier1_automerge",
        pr_number=pr_number,
        merge_sha=merge_sha,
        run_id=run_id,
    )
    if codemode is None:
        return {
            "promoted": False,
            "reason": "extraction_failed_insufficient_metadata",
        }

    reg = registry or get_global_registry(analysis_root)
    registered = reg.register(codemode)

    _write_audit_log(
        action="codemode_registered",
        codemode_id=registered.id,
        finding_id=finding_id,
        run_id=run_id,
        origin="tier1_automerge",
        metadata={"merge_sha": merge_sha, "pr_number": pr_number},
    )

    logger.info(
        "promote_tier1: registered codemode %s for finding %s (lang=%s threat=%s)",
        registered.id,
        finding_id,
        language,
        codemode.threat_type,
    )
    return {
        "promoted": True,
        "codemode_id": registered.id,
    }


def promote_tier2_after_approval(
    *,
    finding: dict[str, Any],
    patch_diff: str,
    language: str,
    framework: str = "",
    pr_number: int | None = None,
    merge_sha: str = "",
    run_id: str = "",
    analysis_root: str | Path | None = None,
    registry: CodemodeRegistry | None = None,
) -> dict[str, Any]:
    """Register a codemode immediately after a Tier-2 PR is approved and merged.

    Called from the Tier-2 approval webhook handler or merge event handler
    after CI confirms the merge is stable.

    Returns a result dict with the same shape as ``promote_tier1_after_stabilization``.
    """
    finding_id = str(finding.get("finding_id") or finding.get("id") or "")

    # Check for revert (unlikely so soon, but apply same guard).
    if _check_finding_reverted(finding_id=finding_id, run_id=run_id, pr_number=pr_number):
        return {"promoted": False, "reason": "finding_was_reverted"}

    codemode = extract_codemode_from_result(
        finding=finding,
        patch_diff=patch_diff,
        language=language,
        framework=framework,
        origin="tier2_approved",
        pr_number=pr_number,
        merge_sha=merge_sha,
        run_id=run_id,
        confidence=0.65,  # Slightly lower than Tier-1 initial confidence.
    )
    if codemode is None:
        return {"promoted": False, "reason": "extraction_failed_insufficient_metadata"}

    reg = registry or get_global_registry(analysis_root)
    registered = reg.register(codemode)

    _write_audit_log(
        action="codemode_registered",
        codemode_id=registered.id,
        finding_id=finding_id,
        run_id=run_id,
        origin="tier2_approved",
        metadata={"merge_sha": merge_sha, "pr_number": pr_number},
    )

    logger.info(
        "promote_tier2: registered codemode %s for finding %s (lang=%s threat=%s)",
        registered.id,
        finding_id,
        language,
        codemode.threat_type,
    )
    return {"promoted": True, "codemode_id": registered.id}


def quarantine_after_revert(
    *,
    finding_id: str,
    run_id: str = "",
    analysis_root: str | Path | None = None,
    registry: CodemodeRegistry | None = None,
) -> list[str]:
    """Quarantine all codemodes associated with a reverted finding.

    Returns a list of quarantined codemode IDs.
    """
    reg = registry or get_global_registry(analysis_root)
    quarantined: list[str] = []
    for cm in reg.all_active():
        if cm.originating_finding_id == finding_id or cm.originating_run_id == run_id:
            reg.record_revert(cm.id)
            quarantined.append(cm.id)
            _write_audit_log(
                action="codemode_quarantined",
                codemode_id=cm.id,
                finding_id=finding_id,
                run_id=run_id,
                origin=cm.origin,
                metadata={"reason": "revert"},
            )
    if quarantined:
        logger.warning(
            "quarantine_after_revert: quarantined %d codemode(s) for finding %s",
            len(quarantined),
            finding_id,
        )
    return quarantined


# ── Internal helpers ──────────────────────────────────────────────────────────


def _stabilization_hours() -> float:
    try:
        return max(0, float(os.getenv("AUTOFIX_CODEMODE_STABILIZATION_HOURS", "24")))
    except ValueError:
        return 24.0


def _check_finding_reverted(*, finding_id: str, run_id: str, pr_number: int | None) -> bool:
    """Return True if a revert is recorded for this finding in the DB."""
    try:
        from database.db import get_db_session
        from database.models.autofix_run_models import AutoFixAudit

        with get_db_session() as session:
            q = session.query(AutoFixAudit).filter(
                AutoFixAudit.run_id == run_id,
                AutoFixAudit.action == "revert_pr_opened",
            )
            if pr_number is not None:
                q = q.filter(AutoFixAudit.pr_number == pr_number)
            return q.first() is not None
    except Exception as exc:
        logger.debug("_check_finding_reverted: DB query failed: %s", exc)
        return False


def _write_audit_log(
    *,
    action: str,
    codemode_id: str,
    finding_id: str,
    run_id: str,
    origin: str,
    metadata: dict[str, Any],
) -> None:
    """Write a codemode lifecycle event to the AutoFix audit log."""
    try:
        from database.db import get_db_session
        from database.models.autofix_run_models import AutoFixAudit

        with get_db_session() as session:
            audit = AutoFixAudit(
                run_id=run_id or "codemode_promotion",
                action=action,
                detail_json={
                    "codemode_id": codemode_id,
                    "finding_id": finding_id,
                    "origin": origin,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    **metadata,
                },
            )
            session.add(audit)
            session.commit()
    except Exception as exc:
        logger.debug("_write_audit_log: DB write failed: %s", exc)
