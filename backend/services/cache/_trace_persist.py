"""Internal helper: bulk-insert buffered trace dicts into agent_traces table.

Called exclusively by ``trace_buffer.drain_to_db()``.  Not part of the public
services/cache API.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

_logger = logging.getLogger(__name__)

# All nullable AgentTrace columns that come through the buffer.
# Any key in the dict that is NOT in this set is silently ignored.
_ALLOWED_COLS = frozenset(
    [
        "org_id",
        "user_id",
        "policy_id",
        "event_type",
        "agent_name",
        "ide_source",
        "repo_name",
        "branch_name",
        "commit_sha",
        "working_directory",
        "user_email",
        "payload_hash",
        "payload_summary",
        "verdict",
        "reason",
        "token_usage",
        "latency_ms",
        "created_at",
        # Phase 1 metrics cols
        "conversation_id",
        "workspace_path",
        "model_id",
        "input_tokens",
        "output_tokens",
        "estimated_cost_usd",
        "generation_outcome",
        "prompt_hash",
        "retry_of_trace_id",
        "hook_latency_ms",
        "feature_tag",
        # Phase 1 Enhancement
        "generation_id",
        "composer_mode",
        "is_background_agent",
        "transcript_path",
        "cursor_version",
        "prompt_intent",
        "prompt_complexity",
        "intent_confidence",
        "tool_duration_ms",
        "tool_output_summary",
        "stop_status",
        "loop_count",
        "context_usage_pct",
        "context_tokens",
        "context_window_size",
        "attachments_count",
        "subagent_type",
        "modified_files_count",
        # Phase 2 decision trail
        "prompt_text",
        "code_snippet",
        "exit_code",
        "thought_summary",
        "pr_phase",
    ]
)


def _sanitize(row: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only known columns; guarantee required fields are present."""
    out = {k: v for k, v in row.items() if k in _ALLOWED_COLS}
    out.setdefault("event_type", "unknown")
    out.setdefault("verdict", "allow")
    return out


def persist_batch(
    db,
    items: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Bulk-insert *items* into ``agent_traces``.

    Returns the list of items that **failed** to insert (empty on full
    success).  Each failure is already rolled-back at the item level so the
    caller can route failures to the DLQ without re-processing successful rows.
    """
    from sqlalchemy import insert as sa_insert

    from database.models.governance_models import AgentTrace

    rows = [_sanitize(item) for item in items]
    failed: List[Dict[str, Any]] = []

    try:
        db.execute(sa_insert(AgentTrace), rows)
        db.commit()
        _logger.debug("trace_persist: inserted %s rows", len(rows))
    except Exception as bulk_exc:
        db.rollback()
        _logger.warning(
            "trace_persist: bulk insert failed (%s), retrying one-by-one: %s",
            len(rows),
            bulk_exc,
        )
        # Fall back to per-row insert so good rows still land in DB
        for item, row in zip(items, rows):
            try:
                db.execute(sa_insert(AgentTrace), [row])
                db.commit()
            except Exception as row_exc:
                db.rollback()
                _logger.error(
                    "trace_persist: row failed org=%s: %s",
                    row.get("org_id"),
                    row_exc,
                )
                failed.append(item)

    return failed
