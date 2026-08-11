"""
Developer session lifecycle management.

Creates and updates DevSession rows keyed on conversation_id.
Called from PolicyEngine on every AgentTrace insert.

Session states:
  active    — receiving traces, no end event yet
  completed — stop/SessionEnd event received
  stale     — no activity for > STALE_THRESHOLD_HOURS, set by Celery cleanup task
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func as sa_func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models.metrics_models import DevSession

_logger = logging.getLogger(__name__)

# Sessions with no activity for this many hours are marked stale by the cleanup task
STALE_THRESHOLD_HOURS = 2


# Events that increment specific counters
_TOOL_USE_EVENTS = frozenset(["postToolUse", "PostToolUse", "afterShellExecution", "afterMCPExecution"])
_FILE_EDIT_EVENTS = frozenset(["afterFileEdit"])
_SUBAGENT_EVENTS = frozenset(["subagentStart", "SubagentStart"])
_COMPACT_EVENTS = frozenset(["preCompact", "PreCompact"])


def upsert_session(
    *,
    db: Session,
    org_id: int,
    user_id: Optional[int],
    conversation_id: str,
    workspace_path: Optional[str] = None,
    ide_source: Optional[str] = None,
    input_tokens: Optional[int] = None,
    output_tokens: Optional[int] = None,
    cost_usd: Optional[float] = None,
    composer_mode: Optional[str] = None,
    is_background_agent: Optional[bool] = None,
    event_type: Optional[str] = None,
    prompt_intent: Optional[str] = None,
    modified_files_count: int = 0,
) -> Optional[DevSession]:
    """
    Create a new DevSession or update counters on an existing one.

    On first trace for a conversation_id -> insert new session row.
    On subsequent traces -> increment counters and update last_activity_at.
    Also increments event-specific counters (tool_calls, file_edits, etc.).

    Returns the session row (new or updated), or None on error (non-fatal).
    """
    if not conversation_id:
        return None

    now = datetime.now(timezone.utc)

    try:
        session = db.query(DevSession).filter(DevSession.conversation_id == conversation_id).first()

        if session is None:
            session = DevSession(
                org_id=org_id,
                user_id=user_id,
                conversation_id=conversation_id,
                workspace_path=workspace_path,
                ide_source=ide_source,
                started_at=now,
                last_activity_at=now,
                total_traces=1,
                total_input_tokens=input_tokens or 0,
                total_output_tokens=output_tokens or 0,
                total_cost_usd=cost_usd or 0.0,
                status="active",
                composer_mode=composer_mode,
                is_background_agent=is_background_agent,
            )
            db.add(session)
            db.flush()
            _logger.debug("session_manager.created conversation_id=%s org_id=%s", conversation_id, org_id)
        else:
            session.total_traces += 1
            session.last_activity_at = now
            if input_tokens:
                session.total_input_tokens = (session.total_input_tokens or 0) + input_tokens
            if output_tokens:
                session.total_output_tokens = (session.total_output_tokens or 0) + output_tokens
            if cost_usd:
                session.total_cost_usd = float(session.total_cost_usd or 0) + cost_usd
            if session.status == "stale":
                session.status = "active"
            if composer_mode and not session.composer_mode:
                session.composer_mode = composer_mode
            if is_background_agent is not None and session.is_background_agent is None:
                session.is_background_agent = is_background_agent

        # Increment event-specific counters
        if event_type:
            if event_type in _TOOL_USE_EVENTS:
                session.total_tool_calls = (session.total_tool_calls or 0) + 1
            if event_type in _FILE_EDIT_EVENTS:
                session.total_file_edits = (session.total_file_edits or 0) + 1
            if event_type in _SUBAGENT_EVENTS:
                session.subagent_count = (session.subagent_count or 0) + 1
            if event_type in _COMPACT_EVENTS:
                session.context_compactions = (session.context_compactions or 0) + 1

        # For subagentStop events, add all modified files to the session counter.
        # modified_files_count is the len() of the modified_files array from the hook.
        if modified_files_count > 0:
            session.total_file_edits = (session.total_file_edits or 0) + modified_files_count

        _logger.debug(
            "session_manager.updated conversation_id=%s traces=%s",
            conversation_id,
            session.total_traces,
        )

        return session

    except IntegrityError:
        db.rollback()
        _logger.debug("session_manager.race_condition conversation_id=%s", conversation_id)
        return None
    except Exception as exc:
        _logger.warning(
            "session_manager.upsert_failed conversation_id=%s error=%s",
            conversation_id,
            exc,
        )
        return None


def finalize_session(
    *,
    db: Session,
    conversation_id: str,
    status: str = "completed",
    end_reason: Optional[str] = None,
    session_duration_ms: Optional[int] = None,
) -> bool:
    """
    Mark a session as completed or stale.

    Called when a stop/SessionEnd hook event is received.
    Computes dominant_intent from session traces if not already set.
    Returns True if session was found and updated.
    """
    if not conversation_id:
        return False

    try:
        session = db.query(DevSession).filter(DevSession.conversation_id == conversation_id).first()
        if session and session.status == "active":
            session.status = status
            session.ended_at = datetime.now(timezone.utc)
            if end_reason:
                session.end_reason = end_reason
            if session_duration_ms is not None:
                session.session_duration_ms = session_duration_ms

            # Compute dominant_intent from traces in this session
            if not session.dominant_intent:
                try:
                    from database.models.governance_models import AgentTrace

                    intent_rows = (
                        db.query(AgentTrace.prompt_intent, sa_func.count(AgentTrace.id))
                        .filter(
                            AgentTrace.conversation_id == conversation_id,
                            AgentTrace.prompt_intent.isnot(None),
                        )
                        .group_by(AgentTrace.prompt_intent)
                        .order_by(sa_func.count(AgentTrace.id).desc())
                        .first()
                    )
                    if intent_rows:
                        session.dominant_intent = intent_rows[0]
                except Exception:
                    pass

            _logger.debug(
                "session_manager.finalized conversation_id=%s status=%s end_reason=%s",
                conversation_id,
                status,
                end_reason,
            )
            return True
    except Exception as exc:
        _logger.warning(
            "session_manager.finalize_failed conversation_id=%s error=%s",
            conversation_id,
            exc,
        )
    return False


def mark_stale_sessions(*, db: Session, threshold_hours: int = STALE_THRESHOLD_HOURS) -> int:
    """
    Mark sessions with no recent activity as stale.

    Called by the Celery periodic cleanup task.
    Returns the number of sessions marked stale.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=threshold_hours)
    try:
        count = (
            db.query(DevSession)
            .filter(DevSession.status == "active", DevSession.last_activity_at < cutoff)
            .update(
                {"status": "stale", "ended_at": datetime.now(timezone.utc)},
                synchronize_session="fetch",
            )
        )
        db.commit()
        _logger.info("session_manager.stale_cleanup marked=%s threshold_hours=%s", count, threshold_hours)
        return count
    except Exception as exc:
        db.rollback()
        _logger.error("session_manager.stale_cleanup_failed error=%s", exc)
        return 0
