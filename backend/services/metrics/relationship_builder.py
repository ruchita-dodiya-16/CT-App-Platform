"""
Context Graph seed: builds typed relationships between entities.

Populates the trace_relationships adjacency table with edges linking
sessions, traces, file edits, commits, and PRs. When the full Context
Graph arrives, these rows migrate directly into graph edges.

All operations are simple INSERTs -- no graph DB required.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from database.models.metrics_models import TraceRelationship

_logger = logging.getLogger(__name__)


def build_trace_relationship(
    db: Session,
    org_id: int,
    source_type: str,
    source_id: str,
    target_type: str,
    target_id: str,
    relationship: str,
    metadata: Optional[dict[str, Any]] = None,
) -> Optional[TraceRelationship]:
    """
    Insert a typed edge into the trace_relationships adjacency table.

    Args:
        db: SQLAlchemy session.
        org_id: Organisation ID for data isolation.
        source_type: Entity type of the source
            (trace, session, file_edit, commit, pr).
        source_id: ID of the source entity.
        target_type: Entity type of the target.
        target_id: ID of the target entity.
        relationship: Edge label
            (prompted, generated, modified, committed, reviewed, deployed).
        metadata: Optional JSON metadata for the relationship.

    Returns:
        The created TraceRelationship row, or None on error.
    """
    try:
        rel = TraceRelationship(
            org_id=org_id,
            source_type=source_type,
            source_id=str(source_id),
            target_type=target_type,
            target_id=str(target_id),
            relationship=relationship,
            metadata_json=metadata,
        )
        db.add(rel)
        return rel
    except Exception as exc:
        _logger.warning(
            "relationship_builder.insert_failed src=%s/%s tgt=%s/%s rel=%s error=%s",
            source_type,
            source_id,
            target_type,
            target_id,
            relationship,
            exc,
        )
        return None


def link_trace_to_session(
    db: Session,
    org_id: int,
    trace_id: int,
    conversation_id: str,
    event_type: Optional[str] = None,
) -> Optional[TraceRelationship]:
    """Create session --prompted--> trace edge."""
    return build_trace_relationship(
        db=db,
        org_id=org_id,
        source_type="session",
        source_id=conversation_id,
        target_type="trace",
        target_id=str(trace_id),
        relationship="prompted",
        metadata={"event_type": event_type} if event_type else None,
    )


def link_trace_to_file_edit(
    db: Session,
    org_id: int,
    trace_id: int,
    file_path: str,
) -> Optional[TraceRelationship]:
    """Create trace --generated--> file_edit edge (afterFileEdit events)."""
    return build_trace_relationship(
        db=db,
        org_id=org_id,
        source_type="trace",
        source_id=str(trace_id),
        target_type="file_edit",
        target_id=file_path,
        relationship="generated",
    )


def link_trace_to_commit(
    db: Session,
    org_id: int,
    trace_id: int,
    commit_sha: str,
    branch_name: Optional[str] = None,
) -> Optional[TraceRelationship]:
    """Create trace --led_to_commit--> commit edge.

    Called by PolicyEngine whenever commit_sha is present on the payload.
    This seeds the Context Graph commit node so the commit → PR edge (Layer 3
    link_traces_to_pr task) can join on it later.
    """
    return build_trace_relationship(
        db=db,
        org_id=org_id,
        source_type="trace",
        source_id=str(trace_id),
        target_type="commit",
        target_id=commit_sha,
        relationship="led_to_commit",
        metadata={"branch_name": branch_name} if branch_name else None,
    )


def link_trace_to_tool_use(
    db: Session,
    org_id: int,
    trace_id: int,
    tool_name: str,
    duration_ms: Optional[int] = None,
) -> Optional[TraceRelationship]:
    """Create trace --used--> tool edge (for postToolUse events)."""
    meta = {}
    if duration_ms is not None:
        meta["duration_ms"] = duration_ms
    return build_trace_relationship(
        db=db,
        org_id=org_id,
        source_type="trace",
        source_id=str(trace_id),
        target_type="tool",
        target_id=tool_name,
        relationship="used",
        metadata=meta or None,
    )
