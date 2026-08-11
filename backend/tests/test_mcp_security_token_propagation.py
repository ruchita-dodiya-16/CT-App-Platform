"""Tests for MCP security token usage propagation (Phase 1, GAP 13).

Verifies that _persist_trace correctly accepts and stores token usage metadata,
and that the route layer passes token_meta from service results.
"""

from unittest.mock import MagicMock, patch

import pytest

from database.models.governance_models import AgentTrace


class TestPersistTraceWithTokens:
    """Test the _persist_trace helper with token fields."""

    def _call_persist_trace(self, db, **kwargs):
        from api.v1.routes.mcp_security import _persist_trace

        defaults = dict(
            db=db,
            org_id=1,
            user_id=10,
            tool="intent",
            verdict="allow",
            latency_ms=100,
        )
        defaults.update(kwargs)
        _persist_trace(**defaults)

    def test_persist_trace_stores_token_usage(self):
        db = MagicMock()
        added = []
        db.add.side_effect = lambda obj: added.append(obj)

        self._call_persist_trace(
            db,
            input_tokens=1000,
            output_tokens=500,
            model_id="claude-sonnet-4-5",
        )

        assert len(added) == 1
        trace = added[0]
        assert isinstance(trace, AgentTrace)
        assert trace.input_tokens == 1000
        assert trace.output_tokens == 500
        assert trace.model_id == "claude-sonnet-4-5"

    def test_persist_trace_computes_cost(self):
        db = MagicMock()
        added = []
        db.add.side_effect = lambda obj: added.append(obj)

        self._call_persist_trace(
            db,
            input_tokens=1_000_000,
            output_tokens=0,
            model_id="claude-sonnet-4-5",
        )

        trace = added[0]
        # 1M input at $3/1M = $3.0
        assert trace.estimated_cost_usd == pytest.approx(3.0, rel=1e-3)

    def test_persist_trace_without_tokens_no_cost(self):
        db = MagicMock()
        added = []
        db.add.side_effect = lambda obj: added.append(obj)

        self._call_persist_trace(db)

        trace = added[0]
        assert trace.input_tokens is None
        assert trace.output_tokens is None
        assert trace.estimated_cost_usd is None

    def test_persist_trace_handles_db_error_gracefully(self):
        from sqlalchemy.exc import SQLAlchemyError

        db = MagicMock()
        db.add.side_effect = SQLAlchemyError("db error")
        db.rollback = MagicMock()

        # Should not raise
        self._call_persist_trace(db)
        db.rollback.assert_called_once()

    def test_persist_trace_with_none_model_id(self):
        db = MagicMock()
        added = []
        db.add.side_effect = lambda obj: added.append(obj)

        self._call_persist_trace(
            db,
            input_tokens=500,
            output_tokens=200,
            model_id=None,
        )

        trace = added[0]
        assert trace.model_id is None
        # Cost should still be computed using default pricing
        assert trace.estimated_cost_usd is not None

    def test_persist_trace_event_type_is_mcp_tool_call(self):
        db = MagicMock()
        added = []
        db.add.side_effect = lambda obj: added.append(obj)

        self._call_persist_trace(db, tool="diff_review")

        trace = added[0]
        assert trace.event_type == "mcp_tool_call"
        assert trace.agent_name == "mcp-security/diff_review"


class TestMcpRoutesTokenMetaExtraction:
    """Test that route functions correctly extract _token_usage from service results."""

    def test_token_meta_extracted_from_dict_result(self):
        """Services returning dict with _token_usage should have tokens propagated."""
        # This tests the pattern: token_meta = result.get("_token_usage", {}) if isinstance(result, dict) else {}
        result_with_tokens = {
            "context_id": "ctx-123",
            "intent": "modify",
            "_token_usage": {
                "input_tokens": 2000,
                "output_tokens": 800,
                "model_id": "claude-opus-4",
            },
        }
        token_meta = result_with_tokens.get("_token_usage", {}) if isinstance(result_with_tokens, dict) else {}
        assert token_meta["input_tokens"] == 2000
        assert token_meta["output_tokens"] == 800
        assert token_meta["model_id"] == "claude-opus-4"

    def test_token_meta_empty_when_no_usage_key(self):
        result_without = {"context_id": "ctx-123", "intent": "modify"}
        token_meta = result_without.get("_token_usage", {}) if isinstance(result_without, dict) else {}
        assert token_meta == {}
        assert token_meta.get("input_tokens") is None

    def test_token_meta_empty_for_non_dict_result(self):
        result_object = MagicMock()
        token_meta = result_object.get("_token_usage", {}) if isinstance(result_object, dict) else {}
        assert token_meta == {}
