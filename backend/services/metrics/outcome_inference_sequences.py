"""Sequence-based generation outcome inference (Phase 2).

Analyses multi-trace sessions to back-fill generation_outcome on
AgentTrace rows where event-level inference returned None.

Rules (all deterministic, no LLM):
1. afterFileEdit + commit on same branch within session = ACCEPTED
2. afterFileEdit + another afterFileEdit on same file = MODIFIED
3. afterFileEdit in session that ends with no commit = ABANDONED
4. beforeSubmitPrompt with no subsequent afterFileEdit = NO_OUTPUT
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import List, Optional, Tuple

from sqlalchemy import update
from sqlalchemy.orm import Session

from database.models.governance_models import AgentTrace
from database.models.metrics_models import DevSession

_logger = logging.getLogger(__name__)

OUTCOME_MODIFIED = "modified"
OUTCOME_NO_OUTPUT = "no_output"


def infer_outcomes_from_sequences(
    db: Session,
    org_id: int,
    since: datetime,
) -> int:
    """Analyse completed trace sequences, update generation_outcome on rows
    where it is still None. Returns number of traces updated.

    Only processes sessions that have ended (DevSession.ended_at is not None)
    to avoid partial-session false-positives.
    """
    completed_sessions = (
        db.query(DevSession.conversation_id)
        .filter(
            DevSession.org_id == org_id,
            DevSession.ended_at.isnot(None),
            DevSession.started_at >= since,
        )
        .all()
    )

    total_updated = 0
    for (conversation_id,) in completed_sessions:
        updates = _infer_for_session(db, org_id, conversation_id)
        for trace_id, outcome in updates:
            db.execute(
                update(AgentTrace)
                .where(
                    AgentTrace.id == trace_id,
                    AgentTrace.generation_outcome.is_(None),
                )
                .values(generation_outcome=outcome)
            )
            total_updated += 1

    if total_updated:
        db.flush()
        _logger.info(
            "outcome_sequences: org=%s since=%s updated=%s sessions=%s",
            org_id,
            since.isoformat(),
            total_updated,
            len(completed_sessions),
        )

    return total_updated


def _infer_for_session(
    db: Session,
    org_id: int,
    conversation_id: str,
) -> List[Tuple[int, str]]:
    """Return list of (trace_id, outcome) for one completed session."""
    traces = (
        db.query(AgentTrace)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.conversation_id == conversation_id,
            AgentTrace.generation_outcome.is_(None),
        )
        .order_by(AgentTrace.created_at)
        .all()
    )

    if not traces:
        return []

    has_commit = any(t.commit_sha is not None for t in traces)

    all_traces_in_session = (
        db.query(AgentTrace)
        .filter(
            AgentTrace.org_id == org_id,
            AgentTrace.conversation_id == conversation_id,
        )
        .order_by(AgentTrace.created_at)
        .all()
    )
    if not has_commit:
        has_commit = any(t.commit_sha is not None for t in all_traces_in_session)

    file_edits = {}
    results: List[Tuple[int, str]] = []

    for trace in traces:
        if trace.event_type in ("afterFileEdit", "PostToolUse"):
            file_path = _extract_file_path(trace)
            if file_path:
                if file_path in file_edits:
                    results.append((trace.id, OUTCOME_MODIFIED))
                elif has_commit:
                    results.append((trace.id, "accepted"))
                else:
                    results.append((trace.id, "abandoned"))
                file_edits[file_path] = trace.id

        elif trace.event_type in ("beforeSubmitPrompt", "UserPromptSubmit"):
            subsequent_edit = any(
                t.event_type in ("afterFileEdit", "PostToolUse") and t.created_at > trace.created_at
                for t in all_traces_in_session
            )
            if not subsequent_edit:
                results.append((trace.id, OUTCOME_NO_OUTPUT))

    return results


def _extract_file_path(trace: AgentTrace) -> Optional[str]:
    """Extract file path from trace metadata."""
    if hasattr(trace, "code_snippet") and trace.code_snippet:
        return trace.code_snippet[:200].split("\n")[0] if "\n" in trace.code_snippet else None

    payload = trace.payload_summary or {}
    return payload.get("file_path")
