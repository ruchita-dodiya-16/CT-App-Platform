"""Tests for services/metrics/session_manager.py"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from services.metrics.session_manager import (
    STALE_THRESHOLD_HOURS,
    finalize_session,
    mark_stale_sessions,
    upsert_session,
)


def _make_db(existing_session=None):
    """Create a mock db session."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = existing_session
    return db


class TestUpsertSession:
    def test_creates_new_session_when_none_exists(self):
        db = _make_db(existing_session=None)
        result = upsert_session(
            db=db,
            org_id=1,
            user_id=42,
            conversation_id="conv-001",
            workspace_path="/home/user/proj",
            ide_source="cursor",
            input_tokens=500,
            output_tokens=200,
            cost_usd=0.005,
        )
        db.add.assert_called_once()
        db.flush.assert_called_once()
        added = db.add.call_args[0][0]
        assert added.org_id == 1
        assert added.user_id == 42
        assert added.conversation_id == "conv-001"
        assert added.total_traces == 1
        assert added.total_input_tokens == 500
        assert added.total_output_tokens == 200
        assert added.status == "active"

    def test_updates_existing_session_counters(self):
        existing = MagicMock()
        existing.total_traces = 3
        existing.total_input_tokens = 1000
        existing.total_output_tokens = 400
        existing.total_cost_usd = 0.01
        existing.status = "active"

        db = _make_db(existing_session=existing)
        upsert_session(
            db=db,
            org_id=1,
            user_id=42,
            conversation_id="conv-001",
            input_tokens=300,
            output_tokens=100,
            cost_usd=0.002,
        )

        assert existing.total_traces == 4
        assert existing.total_input_tokens == 1300
        assert existing.total_output_tokens == 500
        db.add.assert_not_called()

    def test_returns_none_for_empty_conversation_id(self):
        db = _make_db()
        result = upsert_session(
            db=db,
            org_id=1,
            user_id=1,
            conversation_id="",
        )
        assert result is None
        db.add.assert_not_called()

    def test_restores_stale_session_to_active(self):
        existing = MagicMock()
        existing.total_traces = 5
        existing.total_input_tokens = 0
        existing.total_output_tokens = 0
        existing.total_cost_usd = 0
        existing.status = "stale"

        db = _make_db(existing_session=existing)
        upsert_session(
            db=db,
            org_id=1,
            user_id=1,
            conversation_id="conv-stale",
        )
        assert existing.status == "active"

    def test_handles_none_tokens_gracefully(self):
        db = _make_db(existing_session=None)
        result = upsert_session(
            db=db,
            org_id=1,
            user_id=1,
            conversation_id="conv-notokens",
            input_tokens=None,
            output_tokens=None,
            cost_usd=None,
        )
        added = db.add.call_args[0][0]
        assert added.total_input_tokens == 0
        assert added.total_output_tokens == 0
        assert added.total_cost_usd == 0.0

    def test_integrity_error_returns_none_gracefully(self):
        from sqlalchemy.exc import IntegrityError

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.flush.side_effect = IntegrityError("stmt", "params", "orig")
        db.rollback = MagicMock()

        result = upsert_session(
            db=db,
            org_id=1,
            user_id=1,
            conversation_id="conv-race",
        )
        assert result is None
        db.rollback.assert_called_once()

    def test_generic_exception_returns_none(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = RuntimeError("boom")

        result = upsert_session(
            db=db,
            org_id=1,
            user_id=1,
            conversation_id="conv-err",
        )
        assert result is None


class TestFinalizeSession:
    def test_finalizes_active_session(self):
        session = MagicMock()
        session.status = "active"
        db = _make_db(existing_session=session)

        result = finalize_session(db=db, conversation_id="conv-fin")
        assert result is True
        assert session.status == "completed"
        assert session.ended_at is not None

    def test_finalizes_with_custom_status(self):
        session = MagicMock()
        session.status = "active"
        db = _make_db(existing_session=session)

        finalize_session(db=db, conversation_id="conv-fin", status="stale")
        assert session.status == "stale"

    def test_does_not_finalize_already_completed(self):
        session = MagicMock()
        session.status = "completed"
        db = _make_db(existing_session=session)

        result = finalize_session(db=db, conversation_id="conv-done")
        assert result is False

    def test_returns_false_when_session_not_found(self):
        db = _make_db(existing_session=None)
        result = finalize_session(db=db, conversation_id="no-such-conv")
        assert result is False

    def test_returns_false_for_empty_conversation_id(self):
        db = _make_db()
        result = finalize_session(db=db, conversation_id="")
        assert result is False

    def test_handles_exception_gracefully(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = RuntimeError("db error")

        result = finalize_session(db=db, conversation_id="conv-err")
        assert result is False


class TestMarkStaleSessions:
    def test_marks_stale_and_returns_count(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.update.return_value = 3
        count = mark_stale_sessions(db=db)
        assert count == 3
        db.commit.assert_called_once()

    def test_uses_default_threshold(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.update.return_value = 0
        mark_stale_sessions(db=db)
        # Just verify it didn't raise
        db.commit.assert_called_once()

    def test_custom_threshold_accepted(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.update.return_value = 1
        count = mark_stale_sessions(db=db, threshold_hours=4)
        assert count == 1

    def test_handles_db_exception_returns_zero(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.update.side_effect = RuntimeError("db fail")
        db.rollback = MagicMock()

        count = mark_stale_sessions(db=db)
        assert count == 0
        db.rollback.assert_called_once()

    def test_stale_threshold_constant_is_reasonable(self):
        assert 1 <= STALE_THRESHOLD_HOURS <= 24
