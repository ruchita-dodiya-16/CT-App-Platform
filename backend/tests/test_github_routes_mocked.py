"""
GitHub plugin connect route tests.

Uses the `client_governance_user` fixture from conftest which overrides
`get_current_user` with a fake org-scoped user (org_id=4242) and patches
OrganizationService so that `require_org_permission` passes without hitting
the database.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.mark.unit
class TestGitHubPluginConnectMocked:
    """Test plugin connect logic via mocked PluginRegistry."""

    def test_connect_rejects_when_verify_fails(self, client_governance_user):
        mock_plugin = MagicMock()
        mock_plugin.connect = AsyncMock(
            return_value={"status": "error", "error": "Invalid token"},
        )
        with patch(
            "api.v1.routes.plugins.PluginRegistry.get",
            return_value=mock_plugin,
        ):
            r = client_governance_user.post(
                "/v1/plugins/github/connect",
                json={"config": {"token": "ghp_invalid"}},
            )
        assert r.status_code == 400
        assert "invalid" in r.json().get("detail", "").lower()

    def test_connect_success_when_verify_ok(self, client_governance_user):
        mock_plugin = MagicMock()
        mock_plugin.connect = AsyncMock(
            return_value={
                "status": "connected",
                "login": "octocat",
                "id": 1,
            },
        )
        with patch(
            "api.v1.routes.plugins.PluginRegistry.get",
            return_value=mock_plugin,
        ):
            r = client_governance_user.post(
                "/v1/plugins/github/connect",
                json={"config": {"token": "ghp_fake_ok"}},
            )
        assert r.status_code == 200
        data = r.json()
        assert data.get("ok") is True
        assert data.get("login") == "octocat"
