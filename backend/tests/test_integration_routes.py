"""
Tests for plugin connect/disconnect/test via the v1 plugins API.

Tests for /v1/plugins/* integration endpoints.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch  # noqa: F401

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "int@test.com",
    "user_name": "Integration Tester",
    "roles": [],
    "org_id": 55,
    "org_role": "admin",
}


def _override_user():
    return FAKE_USER


_member_patcher = None
_perm_patcher = None


def setup_module(_module):
    global _member_patcher, _perm_patcher
    app.dependency_overrides[get_current_user] = _override_user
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


client = TestClient(app)


def _make_plugin(pid="slack", meta=None):
    p = MagicMock()
    p.meta = meta or {"id": pid, "name": pid.title(), "status": "available"}
    p.connect = AsyncMock(return_value={"status": "connected"})
    p.disconnect = AsyncMock()
    p.health_check = AsyncMock(return_value={"healthy": True})
    p.supports = MagicMock(return_value=True)
    return p


class TestListPlugins:
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginConfigRepository")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_list_all(self, mock_reg, mock_repo_cls, mock_db_ctx):
        mock_reg.list_all.return_value = [
            _make_plugin("slack"),
            _make_plugin("github"),
        ]
        mock_repo_cls.return_value.list_all_for_org.return_value = []
        mock_db_ctx.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)
        r = client.get("/v1/plugins")
        assert r.status_code == 200
        data = r.json()
        assert data["count"] == 2
        ids = [p["id"] for p in data["plugins"]]
        assert "slack" in ids
        assert "github" in ids


class TestConnectPlugin:
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_connect_slack(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("slack")
        r = client.post(
            "/v1/plugins/slack/connect",
            json={"config": {"webhook_url": "https://hooks.slack.com/test"}},
        )
        assert r.status_code == 200
        assert r.json()["ok"] is True

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_connect_unknown_plugin(self, mock_reg):
        mock_reg.get.return_value = None
        r = client.post("/v1/plugins/unknown/connect", json={})
        assert r.status_code == 404


class TestDisconnectPlugin:
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_disconnect_existing(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("slack")
        r = client.delete("/v1/plugins/slack/disconnect")
        assert r.status_code == 200
        assert r.json()["status"] == "disconnected"

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_disconnect_not_found(self, mock_reg):
        mock_reg.get.return_value = None
        r = client.delete("/v1/plugins/github/disconnect")
        assert r.status_code == 404


class TestTestPlugin:
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_health_check(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("slack")
        r = client.post("/v1/plugins/slack/test")
        assert r.status_code == 200
        assert r.json()["healthy"] is True
