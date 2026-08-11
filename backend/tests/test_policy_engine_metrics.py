"""Tests for the Phase 1 metrics enrichment in PolicyEngine.

Tests the new columns (model_id, tokens, cost, feature_tag, prompt_hash, etc.)
and session lifecycle management integrated into PolicyEngine.analyze().
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from api.v1.schemas.governance import HookVerdict
from database.models.governance_models import AgentTrace


def _make_payload(**overrides):
    base = {
        "event_type": "beforeSubmitPrompt",
        "agent_name": "test-agent",
        "ide_source": "cursor",
        "repo_name": "my-org/my-repo",
        "branch_name": "feature/PROJ-123-auth",
        "commit_sha": "abc1234",
        "working_directory": "/workspace",
        "user_email": "dev@example.com",
        "conversation_id": "conv-test-001",
        "workspace_path": "/home/dev/myproject",
        "model_id": "claude-sonnet-4-5",
        "input_tokens": 1500,
        "output_tokens": 600,
        "prompt_hash": "deadbeef" * 8,
        "hook_latency_ms": 85,
        "command": "",
        "file_path": "",
    }
    base.update(overrides)
    return base


class TestPolicyEngineMetricsEnrichment:
    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_trace_has_model_id(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()

        added_traces = []

        def capture_add(obj):
            if isinstance(obj, AgentTrace):
                added_traces.append(obj)

        db.add.side_effect = capture_add

        payload = _make_payload()
        verdict, violations, trace_id = PolicyEngine.analyze(
            db=db,
            org_id=1,
            event_type="beforeSubmitPrompt",
            payload=payload,
            user_id=10,
        )

        assert len(added_traces) == 1
        trace = added_traces[0]
        assert trace.model_id == "claude-sonnet-4-5"

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_trace_has_token_counts(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(input_tokens=2000, output_tokens=800)
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        assert trace.input_tokens == 2000
        assert trace.output_tokens == 800

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_trace_has_estimated_cost(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(model_id="claude-sonnet-4-5", input_tokens=1_000_000, output_tokens=0)
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        # 1M input at $3/1M = $3.0
        assert trace.estimated_cost_usd == pytest.approx(3.0, rel=1e-3)

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_feature_tag_extracted_from_branch(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(branch_name="feature/MYAPP-999-implement-login")
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        assert trace.feature_tag == "MYAPP-999"

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_conversation_id_stored(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(conversation_id="my-unique-conv-id")
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        assert trace.conversation_id == "my-unique-conv-id"

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=42)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_retry_trace_id_linked(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(prompt_hash="same-hash-xyz")
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        assert trace.retry_of_trace_id == 42

    @patch("services.governance.policy_engine.finalize_session")
    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_stop_event_finalizes_session(self, mock_policies, mock_retry, mock_patterns, mock_upsert, mock_finalize):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        db.add = MagicMock()

        payload = _make_payload(conversation_id="conv-to-stop")
        PolicyEngine.analyze(db=db, org_id=1, event_type="stop", payload=payload, user_id=10)

        mock_finalize.assert_called_once_with(
            db=db,
            conversation_id="conv-to-stop",
            status="completed",
            end_reason="completed",
            session_duration_ms=None,
        )
        mock_upsert.assert_not_called()

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_no_conversation_id_skips_session(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        db.add = MagicMock()

        payload = _make_payload(conversation_id="")
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        mock_upsert.assert_not_called()

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_workspace_path_stored(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(workspace_path="/my/custom/path")
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        assert trace.workspace_path == "/my/custom/path"

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_null_tokens_no_cost(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(input_tokens=None, output_tokens=None, model_id=None)
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        assert trace.estimated_cost_usd is None

    @patch("services.governance.policy_engine.upsert_session")
    @patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None)
    @patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None)
    @patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[])
    def test_hook_latency_ms_stored(self, mock_policies, mock_retry, mock_patterns, mock_upsert):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.flush = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        added_traces = []
        db.add.side_effect = lambda obj: added_traces.append(obj) if isinstance(obj, AgentTrace) else None

        payload = _make_payload(hook_latency_ms=250)
        PolicyEngine.analyze(db=db, org_id=1, event_type="beforeSubmitPrompt", payload=payload, user_id=10)

        trace = added_traces[0]
        assert trace.hook_latency_ms == 250


class TestPolicyEngineFindRetryParent:
    def test_find_retry_parent_returns_none_on_db_error(self):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.query.side_effect = RuntimeError("db down")

        result = PolicyEngine._find_retry_parent(db, 1, "hash-xyz", "conv-1")
        assert result is None

    def test_find_retry_parent_returns_none_when_no_match(self):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None

        result = PolicyEngine._find_retry_parent(db, 1, "hash-xyz", "conv-1")
        assert result is None

    def test_find_retry_parent_returns_id_when_found(self):
        from services.governance.policy_engine import PolicyEngine

        parent = MagicMock()
        parent.id = 99
        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.first.return_value = parent

        result = PolicyEngine._find_retry_parent(db, 1, "hash-xyz", "conv-1")
        assert result == 99


class TestPolicyEngineGetOrgPatterns:
    def test_returns_none_when_no_config(self):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        result = PolicyEngine._get_org_patterns(db, 1)
        assert result is None

    def test_returns_patterns_from_config(self):
        from services.governance.policy_engine import PolicyEngine

        config = MagicMock()
        config.feature_tag_patterns = [["^env/(.*)", r"\1"]]
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = config

        result = PolicyEngine._get_org_patterns(db, 1)
        assert result == [["^env/(.*)", r"\1"]]

    def test_returns_none_on_exception(self):
        from services.governance.policy_engine import PolicyEngine

        db = MagicMock()
        db.query.side_effect = RuntimeError("boom")
        result = PolicyEngine._get_org_patterns(db, 1)
        assert result is None
