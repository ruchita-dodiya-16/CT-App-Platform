"""CodeAttribution ingestion service.

Single source of truth for inserting AI attribution rows and wiring the
session → commit edge in the TraceRelationship graph.

Consumed by:
  - api/v1/routes/metrics.py   (REST endpoint)
  - api/v1/routes/mcp_security.py  (MCP tool shim)

Keeping this logic in a service (not a route) means both callers share the
exact same validation, bulk-insert, and graph-edge behaviour.
"""

from __future__ import annotations

import logging
import re
from typing import List, Optional

from sqlalchemy import insert as sa_insert
from sqlalchemy.orm import Session

from database.models.metrics_models import CodeAttribution
from services.metrics.relationship_builder import build_trace_relationship

_logger = logging.getLogger(__name__)

# Maximum files allowed per single ingestion call.
# Prevents memory exhaustion on both client and server.
MAX_FILES_PER_REQUEST: int = 500

# Allowed values for contributor_type — anything else is rejected at the
# service layer so callers cannot store arbitrary strings.
ALLOWED_CONTRIBUTOR_TYPES: frozenset[str] = frozenset(["ai", "human", "mixed"])

# Validated commit SHA patterns: 40-char hex OR "sha256:..." content hash
_COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$", re.IGNORECASE)


class AttributionValidationError(ValueError):
    """Raised when an attribution payload fails business-rule validation."""


def _validate_commit_sha(commit_sha: Optional[str]) -> None:
    """Raise AttributionValidationError if commit_sha has an invalid format."""
    if commit_sha is None:
        return
    if not _COMMIT_SHA_RE.match(commit_sha):
        raise AttributionValidationError(f"commit_sha '{commit_sha[:20]}' must be a 7–64 char hex SHA.")


def _validate_contributor_type(contributor_type: str) -> None:
    """Raise AttributionValidationError if contributor_type is not allowed."""
    if contributor_type not in ALLOWED_CONTRIBUTOR_TYPES:
        raise AttributionValidationError(
            f"contributor_type '{contributor_type}' is not valid. Allowed: {sorted(ALLOWED_CONTRIBUTOR_TYPES)}"
        )


def ingest_attribution(
    db: Session,
    org_id: int,
    user_id: Optional[int],
    conversation_id: Optional[str],
    repo_name: Optional[str],
    commit_sha: Optional[str],
    pr_number: Optional[int],
    files: List[dict],
) -> int:
    """Bulk-insert CodeAttribution rows and wire a session → commit edge.

    Args:
        db:              SQLAlchemy session (caller is responsible for commit).
        org_id:          Organisation ID — enforced on every inserted row.
        user_id:         User ID (may be None for API-key callers).
        conversation_id: IDE conversation/session identifier for back-linking.
        repo_name:       Full repository name (e.g. ``org/repo``).
        commit_sha:      Git SHA of the commit containing the attributed code.
        pr_number:       PR number the commit belongs to (optional).
        files:           List of dicts, each with keys from ``AttributionFile``.

    Returns:
        Number of ``CodeAttribution`` rows inserted.

    Raises:
        AttributionValidationError: On invalid commit_sha, contributor_type, or
            file count exceeding MAX_FILES_PER_REQUEST.
    """
    if not files:
        return 0

    if len(files) > MAX_FILES_PER_REQUEST:
        raise AttributionValidationError(
            f"files list exceeds maximum of {MAX_FILES_PER_REQUEST} entries (got {len(files)})."
        )

    _validate_commit_sha(commit_sha)

    # Validate all contributor_types upfront so we fail-fast before any insert
    for entry in files:
        _validate_contributor_type(entry.get("contributor_type", "ai"))

    # Build value dicts for bulk INSERT — avoids N round-trips to the DB
    rows = [
        {
            "org_id": org_id,
            "user_id": user_id,
            "conversation_id": conversation_id,
            "repo_name": repo_name,
            "file_path": entry["file_path"],
            "start_line": entry.get("start_line"),
            "end_line": entry.get("end_line"),
            "contributor_type": entry.get("contributor_type", "ai"),
            "model_id": entry.get("model_id"),
            "content_hash": entry.get("content_hash"),
            "commit_sha": commit_sha,
            "pr_number": pr_number,
            "survival_30d": entry.get("survival_30d"),
            "ai_line_count": entry.get("ai_line_count"),
            "total_line_count": entry.get("total_line_count"),
        }
        for entry in files
    ]

    db.execute(sa_insert(CodeAttribution), rows)

    # Wire session → commit edge in the Context Graph seed table
    if conversation_id and commit_sha:
        build_trace_relationship(
            db=db,
            org_id=org_id,
            source_type="session",
            source_id=conversation_id,
            target_type="commit",
            target_id=commit_sha,
            relationship="produced_attribution",
            metadata={
                "repo_name": repo_name,
                "pr_number": pr_number,
                "file_count": len(files),
            },
        )

    return len(rows)
