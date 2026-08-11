"""Extended governance route coverage tests.

Targets the uncovered lines in api/v1/routes/governance.py:
- analyze_payload: usage limit, post-generation intelligence
- list_policies with active_only=False
- update_policy: rules/mode transformation
- update_governance_config: config not found → create
- report_violation endpoint
- get_cogs_report endpoint
- list_traces: dict-row path
- get_realtime_stats endpoint
- get_audit_analytics endpoint
- get_single_ide_config endpoint
- _try_pre_generation_intelligence helper
- _try_post_generation_intelligence helper
- _resolve_project_id helper
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from database.db import get_db
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "gov@test.com",
    "user_name": "Gov Tester",
    "roles": [],
    "org_id": 4242,
    "org_role": "owner",
}


def _override_user():
    return FAKE_USER


mock_db = MagicMock()


def _override_db():
    return mock_db


_member_patcher = None
_perm_patcher = None


def setup_module(_module):
    global _member_patcher, _perm_patcher
    app.dependency_overrides[get_current_user] = _override_user
    app.dependency_overrides[get_db] = _override_db
    _member_patcher = patch(
        "services.organization_service.OrganizationService.get_member",
        return_value=MagicMock(is_active=True, role="owner"),
    )
    _perm_patcher = patch(
        "services.organization_service.OrganizationService.check_permission",
        return_value=True,
    )
    _member_patcher.start()
    _perm_patcher.start()


def teardown_module(_module):
    _perm_patcher.stop()
    _member_patcher.stop()
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_db, None)


client = TestClient(app)


def _now():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# analyze_payload — usage limit and post-generation paths
# ---------------------------------------------------------------------------


class TestAnalyzePayloadAdvanced:
    def test_analyze_usage_limit_exceeded_returns_429(self):
        from api.v1.schemas.governance import HookVerdict

        with (
            patch(
                "api.v1.routes.governance.PolicyEngine.analyze",
                return_value=(HookVerdict.ALLOW, [], "trace-ul"),
            ),
            patch(
                "services.usage_service.UsageService.check_usage_limit",
                return_value={"allowed": False, "reason": "monthly limit reached"},
            ),
        ):
            r = client.post(
                "/v1/governance/policies/analyze",
                json={"event_type": "beforeSubmitPrompt", "prompt": "test prompt"},
            )
        assert r.status_code == 429

    def test_analyze_usage_limit_exception_swallowed(self):
        """UsageService errors should not propagate — fallback to allow."""
        from api.v1.schemas.governance import HookVerdict

        with (
            patch(
                "api.v1.routes.governance.PolicyEngine.analyze",
                return_value=(HookVerdict.ALLOW, [], "trace-ul2"),
            ),
            patch(
                "services.usage_service.UsageService.check_usage_limit",
                side_effect=RuntimeError("DB down"),
            ),
        ):
            r = client.post(
                "/v1/governance/policies/analyze",
                json={"event_type": "beforeSubmitPrompt", "prompt": "hello"},
            )
        assert r.status_code == 200

    def test_analyze_after_file_edit_post_generation(self):
        """afterFileEdit event triggers post-generation intelligence."""
        from api.v1.schemas.governance import AgentIntelligence, HookVerdict

        # violations must be list[dict], not list[str]
        intelligence = AgentIntelligence(
            follows_rules=False,
            violations=[{"rule": "no_secrets", "message": "Hardcoded secret"}],
            has_violations=True,
            rule_count=2,
        )
        with (
            patch(
                "api.v1.routes.governance.PolicyEngine.analyze",
                return_value=(HookVerdict.ALLOW, [], "trace-pg"),
            ),
            patch(
                "api.v1.routes.governance._try_post_generation_intelligence",
                return_value=intelligence,
            ),
        ):
            r = client.post(
                "/v1/governance/policies/analyze",
                json={
                    "event_type": "afterFileEdit",
                    "hook_event_name": "afterFileEdit",
                    "code_snippet": "password = 'abc123'",
                },
            )
        assert r.status_code == 200
        data = r.json()
        assert data["verdict"] == "warn"

    def test_analyze_block_prevents_post_generation_verdict_change(self):
        """When regex verdict is BLOCK, post-generation cannot override it."""
        from api.v1.schemas.governance import AgentIntelligence, HookVerdict
        from services.governance.policy_engine import PolicyViolation

        violations = [PolicyViolation(policy_id=1, policy_name="P", rule="x", severity="critical", message="blocked")]
        intelligence = AgentIntelligence(follows_rules=True, violations=[], has_violations=False, rule_count=0)
        with (
            patch(
                "api.v1.routes.governance.PolicyEngine.analyze",
                return_value=(HookVerdict.BLOCK, violations, "trace-block"),
            ),
            patch(
                "api.v1.routes.governance._try_post_generation_intelligence",
                return_value=intelligence,
            ),
        ):
            r = client.post(
                "/v1/governance/policies/analyze",
                json={
                    "event_type": "afterFileEdit",
                    "hook_event_name": "afterFileEdit",
                    "code_snippet": "x = 1",
                },
            )
        assert r.status_code == 200
        assert r.json()["verdict"] == "block"


# ---------------------------------------------------------------------------
# list_policies with active_only=False
# ---------------------------------------------------------------------------


class TestListPoliciesAllModes:
    def test_list_all_policies_including_inactive(self):
        now = _now()
        # MagicMock(name=...) sets mock's internal name, not the .name attribute
        # Use separate attribute assignment instead
        mock_policy = MagicMock()
        mock_policy.id = 1
        mock_policy.org_id = 4242
        mock_policy.name = "AllPolicies"
        mock_policy.description = ""
        mock_policy.mode = "monitor"
        mock_policy.rules = []
        mock_policy.is_active = False
        mock_policy.priority = 0
        mock_policy.created_at = now
        mock_policy.updated_at = now
        mock_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [mock_policy]
        r = client.get("/v1/governance/policies?active_only=false")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# update_policy: rules/mode transformation
# ---------------------------------------------------------------------------


def _make_policy_mock(pid: int = 5, name_str: str = "SecPolicy") -> MagicMock:
    now = _now()
    p = MagicMock()
    p.id = pid
    p.org_id = 4242
    p.name = name_str
    p.description = "d"
    p.mode = "monitor"
    p.rules = []
    p.is_active = True
    p.priority = 5
    p.created_at = now
    p.updated_at = now
    return p


class TestUpdatePolicyTransformation:
    def test_update_policy_with_rules_and_mode(self):
        existing_policy = _make_policy_mock(5)
        mock_db.query.return_value.filter.return_value.first.return_value = existing_policy

        with patch("api.v1.routes.governance.Mgr.invalidate_policies"):
            r = client.patch(
                "/v1/governance/policies/5",
                json={
                    "mode": "enforce",
                    "rules": [{"pattern": "rm -rf", "target": "command", "severity": "critical", "message": "blocked"}],
                },
            )
        assert r.status_code == 200

    def test_update_policy_not_found_returns_404(self):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        r = client.patch("/v1/governance/policies/9999", json={"name": "new"})
        assert r.status_code == 404

    def test_get_policy_returns_policy(self):
        existing_policy = _make_policy_mock(3, "GetPolicy")
        mock_db.query.return_value.filter.return_value.first.return_value = existing_policy
        r = client.get("/v1/governance/policies/3")
        assert r.status_code == 200

    def test_get_policy_not_found_returns_404(self):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        r = client.get("/v1/governance/policies/999")
        assert r.status_code == 404

    def test_delete_policy_success(self):
        now = _now()
        existing_policy = MagicMock(
            id=4,
            org_id=4242,
            name="DelPolicy",
        )
        mock_db.query.return_value.filter.return_value.first.return_value = existing_policy
        with patch("api.v1.routes.governance.Mgr.invalidate_policies"):
            r = client.delete("/v1/governance/policies/4")
        assert r.status_code == 204

    def test_delete_policy_not_found_returns_404(self):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        r = client.delete("/v1/governance/policies/9999")
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# update_governance_config — config not found path
# ---------------------------------------------------------------------------


class TestUpdateGovernanceConfigNotFound:
    def test_update_config_creates_when_not_found(self):
        # First call (filter returns None → new config)
        now = _now()
        new_cfg = MagicMock(
            id=99,
            org_id=4242,
            fail_open=True,
            default_mode="monitor",
            ide_overrides=None,
            blocked_commands=None,
            allowed_domains=None,
            created_at=now,
            updated_at=now,
        )
        mock_db.query.return_value.filter.return_value.first.return_value = None

        def _fake_refresh(obj):
            obj.id = 99
            obj.org_id = 4242
            obj.fail_open = True
            obj.default_mode = "monitor"
            obj.ide_overrides = None
            obj.blocked_commands = None
            obj.allowed_domains = None
            obj.created_at = now
            obj.updated_at = now

        mock_db.refresh = MagicMock(side_effect=_fake_refresh)
        mock_db.flush = MagicMock()
        mock_db.add = MagicMock()
        with patch("api.v1.routes.governance.Mgr.invalidate_config"):
            r = client.patch(
                "/v1/governance/config",
                json={"fail_open": True},
            )
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# report_violation endpoint
# ---------------------------------------------------------------------------


class TestReportViolation:
    def test_report_violation_creates_trace(self):
        def _fake_refresh(obj):
            obj.id = 123

        mock_db.add = MagicMock()
        mock_db.commit = MagicMock()
        mock_db.refresh = MagicMock(side_effect=_fake_refresh)

        r = client.post(
            "/v1/governance/telemetry",
            json={
                "event_type": "beforeShellExecution",
                "description": "Attempted rm -rf",
                "severity": "critical",
            },
        )
        assert r.status_code == 201
        body = r.json()
        assert body["ok"] is True
        assert "trace_id" in body

    def test_report_violation_default_severity(self):
        def _fake_refresh(obj):
            obj.id = 124

        mock_db.refresh = MagicMock(side_effect=_fake_refresh)
        r = client.post(
            "/v1/governance/telemetry",
            json={"event_type": "afterShellExecution", "description": "Shell output captured"},
        )
        assert r.status_code == 201


# ---------------------------------------------------------------------------
# get_cogs_report endpoint
# ---------------------------------------------------------------------------


class TestCOGSReport:
    def test_get_cogs_report_success(self):
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        mock_report = {
            "org_id": 4242,
            "period_start": now.isoformat(),
            "period_end": now.isoformat(),
            "total_traces": 100,
            "total_tokens": 5000,
            "estimated_cost_usd": 0.12,
            "by_agent": {},
            "by_verdict": {"allow": 80, "block": 10, "warn": 10},
        }
        with patch("api.v1.routes.governance.TelemetryService.get_cogs_report", return_value=mock_report):
            r = client.get("/v1/governance/telemetry/cogs?period_days=30")
        assert r.status_code == 200

    def test_get_cogs_report_invalid_period_days(self):
        r = client.get("/v1/governance/telemetry/cogs?period_days=0")
        assert r.status_code == 422


# ---------------------------------------------------------------------------
# list_traces — dict-row path
# ---------------------------------------------------------------------------


def _make_trace_mock() -> MagicMock:
    now = _now()
    t = MagicMock()
    t.id = 1
    t.org_id = 4242
    t.user_id = 1
    t.policy_id = None
    t.event_type = "beforeSubmitPrompt"
    t.agent_name = "test-agent"
    t.ide_source = None
    t.repo_name = None
    t.branch_name = None
    t.commit_sha = None
    t.working_directory = None
    t.user_email = None
    t.verdict = "allow"
    t.reason = None
    t.token_usage = None
    t.latency_ms = None
    t.created_at = now
    # Phase 1 engineering metrics fields
    t.conversation_id = None
    t.workspace_path = None
    t.model_id = None
    t.input_tokens = None
    t.output_tokens = None
    t.estimated_cost_usd = None
    t.generation_outcome = None
    t.prompt_hash = None
    t.hook_latency_ms = None
    t.feature_tag = None
    t.retry_of_trace_id = None
    # Phase 1 enhancement fields
    t.generation_id = None
    t.composer_mode = None
    t.is_background_agent = None
    t.cursor_version = None
    t.prompt_intent = None
    t.prompt_complexity = None
    t.intent_confidence = None
    t.tool_duration_ms = None
    t.tool_output_summary = None
    t.stop_status = None
    t.loop_count = None
    t.context_usage_pct = None
    t.context_tokens = None
    t.context_window_size = None
    t.attachments_count = None
    t.modified_files_count = None
    t.subagent_type = None
    # Agent decision trail fields
    t.prompt_text = None
    t.code_snippet = None
    t.exit_code = None
    t.thought_summary = None
    t.pr_phase = None
    return t


class TestListTraces:
    def test_list_traces_with_model_objects(self):
        trace = _make_trace_mock()
        with patch("api.v1.routes.governance.Mgr.get_trace_history", return_value=([trace], 1)):
            r = client.get("/v1/governance/telemetry/traces")
        assert r.status_code == 200

    def test_list_traces_with_dict_rows(self):
        """When rows are dicts, response should use them directly."""
        trace_dict = {
            "id": 1,
            "org_id": 4242,
            "user_id": 1,
            "policy_id": None,
            "event_type": "beforeSubmitPrompt",
            "agent_name": "test",
            "ide_source": None,
            "repo_name": None,
            "branch_name": None,
            "commit_sha": None,
            "working_directory": None,
            "user_email": None,
            "verdict": "allow",
            "reason": None,
            "token_usage": None,
            "latency_ms": None,
            "created_at": _now().isoformat(),
        }
        with patch("api.v1.routes.governance.Mgr.get_trace_history", return_value=([trace_dict], 1)):
            r = client.get("/v1/governance/telemetry/traces")
        assert r.status_code == 200

    def test_list_traces_empty(self):
        with patch("api.v1.routes.governance.Mgr.get_trace_history", return_value=([], 0)):
            r = client.get("/v1/governance/telemetry/traces")
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 0

    def test_list_traces_with_filters(self):
        with patch("api.v1.routes.governance.Mgr.get_trace_history", return_value=([], 0)):
            r = client.get("/v1/governance/telemetry/traces?event_type=beforeSubmitPrompt&verdict=block&page=2")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# get_realtime_stats endpoint
# ---------------------------------------------------------------------------


class TestRealtimeStats:
    def test_get_realtime_stats_returns_data(self):
        with (
            patch("api.v1.routes.governance.Mgr.get_org_stats", return_value={"allow": 5}),
            patch("api.v1.routes.governance.Mgr.get_recent_traces", return_value=[]),
            patch("api.v1.routes.governance.Mgr.buffer_length", return_value=0),
        ):
            r = client.get("/v1/governance/telemetry/realtime")
        assert r.status_code == 200
        body = r.json()
        assert "org_id" in body
        assert "counters" in body


# ---------------------------------------------------------------------------
# get_audit_analytics endpoint
# ---------------------------------------------------------------------------


class TestAuditAnalytics:
    def test_get_audit_analytics_success(self):
        now = _now()
        mock_analytics = {
            "org_id": 4242,
            "period_start": now.isoformat(),
            "period_end": now.isoformat(),
            "by_user": [],
            "by_repo": [],
            "by_branch": [],
            "by_ide": [],
            "timeline": [],
        }
        with patch(
            "api.v1.routes.governance.TelemetryService.get_audit_analytics",
            return_value=mock_analytics,
        ):
            r = client.get("/v1/governance/telemetry/analytics?period_days=7")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# get_single_ide_config endpoint
# ---------------------------------------------------------------------------


class TestSingleIDEConfig:
    def test_get_claude_config(self):
        with patch(
            "api.v1.routes.governance.IDEConfigService.generate_claude_config",
            return_value={"hooks": {"UserPromptSubmit": []}},
        ):
            r = client.get("/v1/governance/ide-config/claude")
        assert r.status_code == 200

    def test_get_cursor_config(self):
        with patch(
            "api.v1.routes.governance.IDEConfigService.generate_cursor_mcp_config",
            return_value={"mcpServers": {}},
        ):
            r = client.get("/v1/governance/ide-config/cursor")
        assert r.status_code == 200

    def test_get_windsurf_config(self):
        with (
            patch(
                "api.v1.routes.governance.IDEConfigService.generate_windsurf_config",
                return_value={"mcpServers": {}},
            ),
            patch(
                "api.v1.routes.governance.IDEConfigService.generate_windsurf_rules",
                return_value="rules here",
            ),
        ):
            r = client.get("/v1/governance/ide-config/windsurf")
        assert r.status_code == 200

    def test_get_antigravity_config(self):
        with patch(
            "api.v1.routes.governance.IDEConfigService.generate_antigravity_config",
            return_value={"config": "value"},
        ):
            r = client.get("/v1/governance/ide-config/antigravity")
        assert r.status_code == 200

    def test_get_unsupported_ide_returns_400(self):
        r = client.get("/v1/governance/ide-config/vscode")
        assert r.status_code == 400
        assert "Unsupported IDE" in r.json()["detail"]

    def test_case_insensitive_ide_name(self):
        with patch(
            "api.v1.routes.governance.IDEConfigService.generate_claude_config",
            return_value={"hooks": {}},
        ):
            r = client.get("/v1/governance/ide-config/CLAUDE")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# Helper function unit tests
# ---------------------------------------------------------------------------


class TestTryPreGenerationIntelligence:
    def test_empty_prompt_returns_none(self):
        from api.v1.routes.governance import _try_pre_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="beforeSubmitPrompt", prompt="")
        result = _try_pre_generation_intelligence(body, 42, "trace-1")
        assert result is None

    def test_whitespace_prompt_returns_none(self):
        from api.v1.routes.governance import _try_pre_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="beforeSubmitPrompt", prompt="   ")
        result = _try_pre_generation_intelligence(body, 42, "trace-2")
        assert result is None

    def test_agent_runner_exception_returns_none(self):
        from api.v1.routes.governance import _try_pre_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="beforeSubmitPrompt", prompt="do something")
        with patch("integrations.agent_runner.run_pre_generation_safe", side_effect=RuntimeError("LLM down")):
            result = _try_pre_generation_intelligence(body, 42, "trace-3")
        assert result is None

    def test_agent_runner_failure_result_returns_none(self):
        from api.v1.routes.governance import _try_pre_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="beforeSubmitPrompt", prompt="do something", repo_name="myrepo")
        mock_result = MagicMock(success=False, errors=["timeout"])
        with (
            patch("integrations.agent_runner.run_pre_generation_safe", return_value=mock_result),
            patch("api.v1.routes.governance._resolve_project_id", return_value=0),
        ):
            result = _try_pre_generation_intelligence(body, 42, "trace-4")
        assert result is None

    def test_agent_runner_success_returns_intelligence(self):
        from api.v1.routes.governance import _try_pre_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="beforeSubmitPrompt", prompt="refactor this")
        mock_result = MagicMock(
            success=True,
            errors=[],
            elapsed_ms=100,
            data={
                "intent": "refactor",
                "guidance": ["Follow patterns"],
                "relevant_rules": [],
                "rule_count": 1,
                "has_guidance": True,
            },
        )
        with (
            patch("integrations.agent_runner.run_pre_generation_safe", return_value=mock_result),
            patch("api.v1.routes.governance._resolve_project_id", return_value=0),
        ):
            result = _try_pre_generation_intelligence(body, 42, "trace-5")
        assert result is not None
        assert result.intent == "refactor"
        assert result.has_guidance is True


class TestTryPostGenerationIntelligence:
    def test_empty_code_returns_none(self):
        from api.v1.routes.governance import _try_post_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="afterFileEdit", code_snippet="")
        result = _try_post_generation_intelligence(body, 42, "trace-p1")
        assert result is None

    def test_whitespace_code_returns_none(self):
        from api.v1.routes.governance import _try_post_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="afterFileEdit", code_snippet="   ")
        result = _try_post_generation_intelligence(body, 42, "trace-p2")
        assert result is None

    def test_agent_runner_exception_returns_none(self):
        from api.v1.routes.governance import _try_post_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="afterFileEdit", code_snippet="password = 'secret'")
        with patch("integrations.agent_runner.run_post_generation_safe", side_effect=RuntimeError("crash")):
            result = _try_post_generation_intelligence(body, 42, "trace-p3")
        assert result is None

    def test_agent_runner_failure_returns_none(self):
        from api.v1.routes.governance import _try_post_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="afterFileEdit", code_snippet="x = 1")
        mock_result = MagicMock(success=False, errors=["failed"])
        with (
            patch("integrations.agent_runner.run_post_generation_safe", return_value=mock_result),
            patch("api.v1.routes.governance._resolve_project_id", return_value=0),
        ):
            result = _try_post_generation_intelligence(body, 42, "trace-p4")
        assert result is None

    def test_agent_runner_success_with_violations(self):
        from api.v1.routes.governance import _try_post_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(
            event_type="afterFileEdit",
            code_snippet="api_key = 'hardcoded-secret'",
            file_path="config.py",
        )
        # violations must be list[dict]
        mock_result = MagicMock(
            success=True,
            errors=[],
            elapsed_ms=50,
            data={
                "follows_rules": False,
                "violations": [{"rule": "no_secrets", "message": "Hardcoded secret"}],
                "suggestions": [{"action": "use env vars"}],
                "has_violations": True,
                "files_analyzed": ["config.py"],
                "rule_count": 2,
            },
        )
        with (
            patch("integrations.agent_runner.run_post_generation_safe", return_value=mock_result),
            patch("api.v1.routes.governance._resolve_project_id", return_value=0),
        ):
            result = _try_post_generation_intelligence(body, 42, "trace-p5")
        assert result is not None
        assert result.has_violations is True

    def test_agent_runner_with_file_path_none(self):
        from api.v1.routes.governance import _try_post_generation_intelligence
        from api.v1.schemas.governance import AnalyzePayload

        body = AnalyzePayload(event_type="PostToolUse", code_snippet="x = 1")
        mock_result = MagicMock(
            success=True,
            errors=[],
            elapsed_ms=10,
            data={"follows_rules": True, "violations": [], "suggestions": [], "files_analyzed": [], "rule_count": 0},
        )
        with (
            patch("integrations.agent_runner.run_post_generation_safe", return_value=mock_result),
            patch("api.v1.routes.governance._resolve_project_id", return_value=None),
        ):
            result = _try_post_generation_intelligence(body, 42, "trace-p6")
        assert result is not None
        assert result.has_violations is False


class TestResolveProjectId:
    def test_no_repo_name_returns_none(self):
        from api.v1.routes.governance import _resolve_project_id

        result = _resolve_project_id(42, None)
        assert result is None

    def test_repo_found_returns_id(self):
        from api.v1.routes.governance import _resolve_project_id

        mock_session = MagicMock()
        mock_repo = MagicMock(id=7)
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.query.return_value.filter.return_value.first.return_value = mock_repo

        # get_db_session is imported lazily inside the function
        with patch("database.db.get_db_session", return_value=mock_session):
            result = _resolve_project_id(42, "myrepo")
        assert result == 7

    def test_repo_not_found_returns_none(self):
        from api.v1.routes.governance import _resolve_project_id

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.query.return_value.filter.return_value.first.return_value = None

        with patch("database.db.get_db_session", return_value=mock_session):
            result = _resolve_project_id(42, "unknown-repo")
        assert result is None

    def test_exception_returns_none(self):
        from api.v1.routes.governance import _resolve_project_id

        with patch("database.db.get_db_session", side_effect=RuntimeError("DB down")):
            result = _resolve_project_id(42, "myrepo")
        assert result is None
