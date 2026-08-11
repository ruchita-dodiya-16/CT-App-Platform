"""
Governance API tests with PolicyEngine and data manager mocked.

Avoids full policy DB setup while covering handshake + analyze contracts.
"""

from unittest.mock import MagicMock, patch

import pytest

from api.v1.schemas.governance import HookVerdict, PolicyMode
from services.governance.policy_engine import PolicyViolation


@pytest.mark.unit
class TestGovernanceHandshakeMocked:
    def test_handshake_active_with_default_config(self, client_governance_user):
        """Handshake always returns ACTIVE — get_config auto-creates defaults for new orgs."""
        default_cfg = {"default_mode": "monitor", "fail_open": True}
        with patch("api.v1.routes.governance.Mgr.get_config", return_value=default_cfg):
            r = client_governance_user.post(
                "/v1/governance/hooks/handshake",
                json={"agent_name": "pytest"},
            )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "active"
        assert body["org_id"] == 4242
        assert body["mode"] == PolicyMode.MONITOR.value
        assert body["fail_open"] is True

    def test_handshake_active_when_config_exists(self, client_governance_user):
        cfg = {
            "default_mode": "enforce",
            "fail_open": False,
        }
        with patch("api.v1.routes.governance.Mgr.get_config", return_value=cfg):
            r = client_governance_user.post(
                "/v1/governance/hooks/handshake",
                json={"agent_name": "pytest"},
            )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "active"
        assert body["mode"] == PolicyMode.ENFORCE.value
        assert body["fail_open"] is False


@pytest.mark.unit
class TestGovernanceAnalyzeMocked:
    def test_analyze_allow(self, client_governance_user):
        with patch(
            "api.v1.routes.governance.PolicyEngine.analyze",
            return_value=(HookVerdict.ALLOW, [], "trace-allow-1"),
        ):
            r = client_governance_user.post(
                "/v1/governance/policies/analyze",
                json={
                    "event_type": "PreToolUse",
                    "command": "echo hello",
                    "agent_name": "copilot",
                },
            )
        assert r.status_code == 200
        data = r.json()
        assert data["verdict"] == "allow"
        assert data["violations"] == []
        assert data["trace_id"] == "trace-allow-1"

    def test_analyze_block_with_violations(self, client_governance_user):
        violations = [
            PolicyViolation(
                policy_id=1,
                policy_name="Secrets",
                rule=r".*API_KEY.*",
                severity="high",
                message="Possible secret in command",
            )
        ]
        with patch(
            "api.v1.routes.governance.PolicyEngine.analyze",
            return_value=(HookVerdict.BLOCK, violations, "trace-block-1"),
        ):
            r = client_governance_user.post(
                "/v1/governance/policies/analyze",
                json={
                    "event_type": "PreToolUse",
                    "command": "export API_KEY=secret",
                },
            )
        assert r.status_code == 200
        data = r.json()
        assert data["verdict"] == "block"
        assert len(data["violations"]) == 1
        assert data["violations"][0]["policy_name"] == "Secrets"
