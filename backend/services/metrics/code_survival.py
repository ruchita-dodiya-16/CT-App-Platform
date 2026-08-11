"""Code Survival Analysis (Phase 3).

Checks whether AI-generated lines of code are still present in the repository
at 30, 60, and 90-day intervals using VCS blame APIs.

Feeds into Category 9 (Code Turnover) of the metrics engine.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from database.models.metrics_models import CodeAttribution

_logger = logging.getLogger(__name__)

# Survival check thresholds in days
SURVIVAL_WINDOWS = {
    "survival_30d": 30,
    "survival_60d": 60,
    "survival_90d": 90,
}


def _check_line_survived_via_plugin(
    org_id: int,
    file_path: str,
    content_hash: Optional[str],
    branch_name: Optional[str],
) -> bool:
    """Use the VCS plugin blame API to check if a line still exists.

    Falls back to True (assume survived) when no plugin is configured
    or an error occurs, to avoid false negatives.
    """
    try:
        from plugins.registry import PluginRegistry

        plugins = PluginRegistry.list_active_for_org(org_id)
        vcs_plugin = next(
            (p for p in plugins if getattr(p, "plugin_type", "") in {"github", "azure_devops"}),
            None,
        )
        if not vcs_plugin:
            return True

        result = vcs_plugin.get_file_blame(
            file_path=file_path,
            ref=branch_name or "HEAD",
        )
        if result is None:
            return True

        # If content_hash provided, check hash is still present in blame result
        if content_hash and isinstance(result, dict):
            hashes = result.get("hashes", [])
            return content_hash in hashes

        # Fall back to file still existing (blame returned non-empty)
        return bool(result)

    except Exception as exc:
        _logger.debug(
            "code_survival._check_line: file=%s error=%s (assuming survived)",
            file_path,
            exc,
        )
        return True


def check_survival_batch(
    db: Session,
    org_id: int,
    age_days: int = 30,
) -> int:
    """Check survival for code_attributions older than ``age_days``.

    For each qualifying attribution:
    - Calls VCS blame to check if line still exists.
    - Updates the appropriate survival_Nd column.

    Returns the number of attribution records updated.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=age_days)

    # Determine which column to update based on age_days
    column_map = {30: "survival_30d", 60: "survival_60d", 90: "survival_90d"}
    survival_col = column_map.get(age_days, "survival_30d")

    # Load attributions that are old enough but haven't been checked yet
    rows = (
        db.query(CodeAttribution)
        .filter(
            CodeAttribution.org_id == org_id,
            CodeAttribution.created_at <= cutoff,
            getattr(CodeAttribution, survival_col).is_(None),
        )
        .limit(500)
        .all()
    )

    updated = 0
    for attr in rows:
        survived = _check_line_survived_via_plugin(
            org_id=org_id,
            file_path=attr.file_path,
            content_hash=attr.content_hash,
            branch_name=attr.branch_name,
        )
        setattr(attr, survival_col, survived)
        updated += 1

    if updated:
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            _logger.error(
                "check_survival_batch: commit failed org=%d age=%d: %s",
                org_id,
                age_days,
                exc,
            )
            return 0

    # Log survival summary
    survived_count = sum(1 for attr in rows if getattr(attr, survival_col, False))
    _logger.info(
        "survival.check.batch org_id=%d age_days=%d checked_count=%d survived_count=%d",
        org_id,
        age_days,
        updated,
        survived_count,
    )
    return updated
