"""Tests for tasks/governance_tasks.py covering previously missed branches."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# flush_trace_buffer — line 49: lrange returns empty list
# ---------------------------------------------------------------------------


def test_flush_trace_buffer_empty_items_returns_zero(monkeypatch):
    from tasks.governance_tasks import flush_trace_buffer

    mock_r = MagicMock()
    mock_r.llen.return_value = 5
    mock_r.lrange.return_value = []  # empty list → line 49

    with patch("core.redis_pool.get_redis", return_value=mock_r):
        result = flush_trace_buffer()

    assert result == {"flushed": 0}


# ---------------------------------------------------------------------------
# flush_trace_buffer — lines 69-70: KeyError/ValueError in JSON parsing
# ---------------------------------------------------------------------------


def test_flush_trace_buffer_malformed_trace_skipped(monkeypatch):
    from tasks.governance_tasks import flush_trace_buffer

    mock_r = MagicMock()
    mock_r.llen.side_effect = [3, 0]  # first call: 3 pending, second call (remaining): 0
    mock_r.lrange.return_value = [
        b'{"not_org_id": 99}',  # missing required "org_id" key → KeyError line 69-70
    ]

    mock_session = MagicMock()
    mock_ctx = MagicMock()
    mock_ctx.__enter__ = MagicMock(return_value=mock_session)
    mock_ctx.__exit__ = MagicMock(return_value=False)

    with (
        patch("core.redis_pool.get_redis", return_value=mock_r),
        patch("database.db.get_db_session", return_value=mock_ctx),
    ):
        result = flush_trace_buffer()

    assert result["flushed"] == 0  # malformed trace was skipped


# ---------------------------------------------------------------------------
# flush_trace_buffer — line 80: remaining > 0 → apply_async
# ---------------------------------------------------------------------------


def test_flush_trace_buffer_schedules_next_run_when_remaining(monkeypatch):
    import json

    from tasks.governance_tasks import flush_trace_buffer

    mock_r = MagicMock()
    mock_r.llen.side_effect = [1, 5]  # pending=1, remaining=5 after trim → line 80
    trace_data = {"org_id": 1, "event_type": "test", "verdict": "allow"}
    mock_r.lrange.return_value = [json.dumps(trace_data).encode()]

    mock_session = MagicMock()
    mock_ctx = MagicMock()
    mock_ctx.__enter__ = MagicMock(return_value=mock_session)
    mock_ctx.__exit__ = MagicMock(return_value=False)

    with (
        patch("core.redis_pool.get_redis", return_value=mock_r),
        patch("database.db.get_db_session", return_value=mock_ctx),
        patch("tasks.governance_tasks.flush_trace_buffer.apply_async") as mock_apply,
    ):
        result = flush_trace_buffer()

    mock_apply.assert_called_once()
    assert result["pending"] == 5


# ---------------------------------------------------------------------------
# flush_trace_buffer — lines 84-86: exception → retry
# ---------------------------------------------------------------------------


def test_flush_trace_buffer_exception_triggers_retry():
    from tasks.governance_tasks import flush_trace_buffer

    original_error = RuntimeError("redis down")
    with patch("core.redis_pool.get_redis", side_effect=original_error):
        mock_self = MagicMock()
        # Make retry() raise the original exc to simulate Celery retry behavior
        mock_self.retry = MagicMock(side_effect=original_error)
        with pytest.raises(RuntimeError, match="redis down"):
            flush_trace_buffer.__wrapped__(mock_self)


# ---------------------------------------------------------------------------
# flush_trace_buffer — redis unavailable: returns flushed=0
# ---------------------------------------------------------------------------


def test_flush_trace_buffer_no_redis_returns_zero():
    from tasks.governance_tasks import flush_trace_buffer

    with patch("core.redis_pool.get_redis", return_value=None):
        result = flush_trace_buffer()

    assert result == {"flushed": 0, "reason": "redis_unavailable"}
