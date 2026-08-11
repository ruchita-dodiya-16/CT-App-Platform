"""
Extended governance route tests — config CRUD, policy CRUD, IDE config, WARN verdict.

Uses dependency overrides for auth and a mock SQLAlchemy session via get_db.
"""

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


class TestAnalyzeWarnVerdict:
    def test_analyze_warn_with_pre_generation_intelligence(self):
        from api.v1.schemas.governance import AgentIntelligence, HookVerdict

        with (
            patch(
                "api.v1.routes.governance.PolicyEngine.analyze",
                return_value=(HookVerdict.ALLOW, [], "trace-w1"),
            ),
            patch(
                "api.v1.routes.governance._try_pre_generation_intelligence",
                return_value=AgentIntelligence(
                    intent="refactor",
                    guidance=["Follow error-handling rules"],
                    has_guidance=True,
                    rule_count=3,
                ),
            ),
        ):
            r = client.post(
                "/v1/governance/policies/analyze",
                json={
                    "event_type": "beforeSubmitPrompt",
                    "hook_event_name": "beforeSubmitPrompt",
                    "prompt": "Refactor the auth module",
                },
            )
        assert r.status_code == 200
        data = r.json()
        assert data["verdict"] == "warn"
        assert data["intelligence"]["has_guidance"] is True

    def test_analyze_blocklist_block(self):
        from api.v1.schemas.governance import HookVerdict
        from services.governance.policy_engine import PolicyViolation

        violations = [
            PolicyViolation(
                policy_id=10,
                policy_name="Blocklist",
                rule="rm -rf",
                severity="critical",
                message="Destructive command blocked",
            )
        ]
        with patch(
            "api.v1.routes.governance.PolicyEngine.analyze",
            return_value=(HookVerdict.BLOCK, violations, "trace-bl1"),
        ):
            r = client.post(
                "/v1/governance/policies/analyze",
                json={"event_type": "PreToolUse", "command": "rm -rf /"},
            )
        assert r.status_code == 200
        data = r.json()
        assert data["verdict"] == "block"
        assert data["violations"][0]["severity"] == "critical"


class TestGovernanceConfig:
    def test_get_config_creates_default(self):
        now = datetime.now(timezone.utc)
        cfg = MagicMock(
            id=1,
            org_id=4242,
            fail_open=True,
            default_mode="monitor",
            ide_overrides=None,
            blocked_commands=None,
            allowed_domains=None,
            created_at=now,
            updated_at=now,
        )
        mock_db.query.return_value.filter.return_value.first.return_value = cfg
        r = client.get("/v1/governance/config")
        assert r.status_code == 200
        body = r.json()
        assert body["org_id"] == 4242

    def test_update_config(self):
        now = datetime.now(timezone.utc)
        cfg = MagicMock(
            id=1,
            org_id=4242,
            fail_open=False,
            default_mode="enforce",
            ide_overrides=None,
            blocked_commands=None,
            allowed_domains=None,
            created_at=now,
            updated_at=now,
        )
        mock_db.query.return_value.filter.return_value.first.return_value = cfg
        with patch("api.v1.routes.governance.Mgr.invalidate_config"):
            r = client.patch(
                "/v1/governance/config",
                json={"fail_open": False, "default_mode": "enforce"},
            )
        assert r.status_code == 200


class TestPolicyCRUD:
    def test_list_policies(self):
        with patch("api.v1.routes.governance.Mgr.get_policies", return_value=[]):
            r = client.get("/v1/governance/policies")
        assert r.status_code == 200
        assert r.json() == []

    def test_create_policy(self):
        now = datetime.now(timezone.utc)

        def _fake_refresh(obj):
            obj.id = 7
            obj.org_id = 4242
            obj.name = obj.name if isinstance(obj.name, str) else "NoSecrets"
            obj.description = obj.description if isinstance(obj.description, str) else "Block secrets"
            obj.mode = "enforce"
            obj.rules = [{"pattern": "API_KEY", "target": "command", "severity": "high", "message": "no secrets"}]
            obj.is_active = True
            obj.priority = 10
            obj.created_at = now
            obj.updated_at = now

        mock_db.add = MagicMock()
        mock_db.commit = MagicMock()
        mock_db.refresh = MagicMock(side_effect=_fake_refresh)

        with patch("api.v1.routes.governance.Mgr.invalidate_policies"):
            r = client.post(
                "/v1/governance/policies",
                json={
                    "name": "NoSecrets",
                    "description": "Block secrets",
                    "mode": "enforce",
                    "rules": [{"pattern": "API_KEY", "target": "command", "severity": "high", "message": "no secrets"}],
                    "is_active": True,
                    "priority": 10,
                },
            )
        assert r.status_code == 201
        assert r.json()["name"] == "NoSecrets"


class TestIDEConfig:
    def test_get_ide_configs(self):
        mock_result = {"cursor": {"mcp": {}}, "claude": {"hooks": {}}}
        with patch(
            "api.v1.routes.governance.IDEConfigService.get_all_configs",
            return_value=mock_result,
        ):
            r = client.get("/v1/governance/ide-config")
        assert r.status_code == 200
        assert "cursor" in r.json()
