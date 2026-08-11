"""Unit tests for relationship_builder.link_trace_to_commit().

Verifies the correct edge type, metadata, and error-safe behaviour of the
new Layer 3 function added to the Context Graph seed.
"""

from unittest.mock import MagicMock, patch

import pytest

from database.models.metrics_models import TraceRelationship
from services.metrics.relationship_builder import (
    build_trace_relationship,
    link_trace_to_commit,
    link_trace_to_session,
    link_trace_to_tool_use,
)


def _mock_db():
    db = MagicMock()
    db.add = MagicMock()
    return db


# ── link_trace_to_commit ──────────────────────────────────────────────────────


class TestLinkTraceToCommit:
    def test_creates_led_to_commit_edge(self):
        db = _mock_db()
        result = link_trace_to_commit(
            db=db,
            org_id=1,
            trace_id=42,
            commit_sha="abc1234def",
            branch_name="feature/auth",
        )
        assert result is not None
        db.add.assert_called_once()
        edge = db.add.call_args[0][0]
        assert isinstance(edge, TraceRelationship)
        assert edge.source_type == "trace"
        assert edge.source_id == "42"
        assert edge.target_type == "commit"
        assert edge.target_id == "abc1234def"
        assert edge.relationship == "led_to_commit"
        assert edge.org_id == 1

    def test_branch_name_stored_in_metadata(self):
        db = _mock_db()
        link_trace_to_commit(
            db=db,
            org_id=1,
            trace_id=5,
            commit_sha="deadbeef",
            branch_name="main",
        )
        edge = db.add.call_args[0][0]
        assert edge.metadata_json == {"branch_name": "main"}

    def test_no_metadata_when_branch_name_none(self):
        db = _mock_db()
        link_trace_to_commit(
            db=db,
            org_id=1,
            trace_id=5,
            commit_sha="deadbeef",
            branch_name=None,
        )
        edge = db.add.call_args[0][0]
        assert edge.metadata_json is None

    def test_returns_none_on_db_error(self):
        db = _mock_db()
        db.add.side_effect = Exception("db error")
        result = link_trace_to_commit(
            db=db,
            org_id=1,
            trace_id=5,
            commit_sha="deadbeef",
            branch_name=None,
        )
        assert result is None

    def test_trace_id_coerced_to_string(self):
        """source_id must always be a string for graph consistency."""
        db = _mock_db()
        link_trace_to_commit(
            db=db,
            org_id=1,
            trace_id=999,
            commit_sha="abc",
            branch_name=None,
        )
        edge = db.add.call_args[0][0]
        assert edge.source_id == "999"
        assert isinstance(edge.source_id, str)

    def test_commit_sha_coerced_to_string(self):
        db = _mock_db()
        link_trace_to_commit(
            db=db,
            org_id=1,
            trace_id=1,
            commit_sha="abc123",
            branch_name=None,
        )
        edge = db.add.call_args[0][0]
        assert edge.target_id == "abc123"
        assert isinstance(edge.target_id, str)


# ── build_trace_relationship (shared base) ───────────────────────────────────


class TestBuildTraceRelationship:
    def test_happy_path_returns_relationship(self):
        db = _mock_db()
        result = build_trace_relationship(
            db=db,
            org_id=1,
            source_type="session",
            source_id="conv-1",
            target_type="trace",
            target_id="10",
            relationship="prompted",
        )
        assert result is not None
        assert isinstance(result, TraceRelationship)

    def test_metadata_stored(self):
        db = _mock_db()
        build_trace_relationship(
            db=db,
            org_id=1,
            source_type="trace",
            source_id="1",
            target_type="file_edit",
            target_id="/src/auth.py",
            relationship="generated",
            metadata={"extra": "value"},
        )
        edge = db.add.call_args[0][0]
        assert edge.metadata_json == {"extra": "value"}

    def test_no_metadata_by_default(self):
        db = _mock_db()
        build_trace_relationship(
            db=db,
            org_id=1,
            source_type="trace",
            source_id="1",
            target_type="tool",
            target_id="read_file",
            relationship="used",
        )
        edge = db.add.call_args[0][0]
        assert edge.metadata_json is None

    def test_returns_none_on_exception(self):
        db = _mock_db()
        db.add.side_effect = RuntimeError("boom")
        result = build_trace_relationship(
            db=db,
            org_id=1,
            source_type="trace",
            source_id="1",
            target_type="commit",
            target_id="abc",
            relationship="led_to_commit",
        )
        assert result is None


# ── pre-existing helpers still work ───────────────────────────────────────────


class TestExistingHelpers:
    def test_link_trace_to_session(self):
        db = _mock_db()
        result = link_trace_to_session(db, 1, 10, "conv-001", "beforeSubmitPrompt")
        assert result is not None
        edge = db.add.call_args[0][0]
        assert edge.relationship == "prompted"
        assert edge.source_type == "session"
        assert edge.target_type == "trace"

    def test_link_trace_to_tool_use_with_duration(self):
        db = _mock_db()
        result = link_trace_to_tool_use(db, 1, 10, "read_file", duration_ms=123)
        assert result is not None
        edge = db.add.call_args[0][0]
        assert edge.relationship == "used"
        assert edge.metadata_json == {"duration_ms": 123}

    def test_link_trace_to_tool_use_no_duration(self):
        db = _mock_db()
        result = link_trace_to_tool_use(db, 1, 10, "bash")
        edge = db.add.call_args[0][0]
        assert edge.metadata_json is None
