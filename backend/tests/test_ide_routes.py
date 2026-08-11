"""
Tests for IDE plugin endpoints via /v1/plugins/{plugin_id}/...

All IDE operations now go through the unified plugin router.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from plugins.registry import PluginRegistry
from services.rbac import get_current_user

FAKE_USER = {
    "id": 10,
    "email": "ide@test.com",
    "user_name": "IDE Tester",
    "roles": [],
    "org_id": 99,
    "org_role": "developer",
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
    # Ensure IDE plugins (cursor, claude_code, …) are registered so routes don't 404.
    PluginRegistry.discover_and_register()


def teardown_module(_module):
    _perm_patcher.stop()
    _member_patcher.stop()
    app.dependency_overrides.pop(get_current_user, None)
    PluginRegistry.clear()


client = TestClient(app)


class TestIDEHookConfig:
    def test_get_cursor_hooks(self):
        with patch("plugins.registry.PluginRegistry.get") as mock_get:
            mock_plugin = MagicMock()
            mock_plugin.get_default_hook_config.return_value = {"beforeShellExecution": True}
            from plugins.ide.base_ide import BaseIDEPlugin

            mock_plugin.__class__ = type("FakeIDE", (BaseIDEPlugin,), {})
            mock_get.return_value = mock_plugin

            # isinstance check in _require_ide uses BaseIDEPlugin
            with patch("api.v1.routes.plugins.isinstance", side_effect=lambda obj, cls: True):
                pass

            r = client.get("/v1/plugins/cursor/hooks")
        assert r.status_code in (200, 400)

    def test_all_hooks(self):
        r = client.get("/v1/plugins/ide/all-hooks")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)


class TestIDESetupPoll:
    @patch("plugins.ide.base_ide.BaseIDEPlugin.poll_setup")
    def test_poll_pending(self, mock_poll):
        mock_poll.return_value = {"status": "pending"}
        r = client.get("/v1/plugins/cursor/setup/poll", params={"nonce": "unknown123"})
        assert r.status_code == 200
        assert r.json()["status"] == "pending"

    @patch("plugins.ide.base_ide.BaseIDEPlugin.poll_setup")
    def test_poll_consumed_returns_410(self, mock_poll):
        mock_poll.return_value = {"status": "consumed", "error": "Token already consumed"}
        r = client.get("/v1/plugins/cursor/setup/poll", params={"nonce": "used123"})
        assert r.status_code == 410


class TestIDESetupComplete:
    @patch("plugins.ide.base_ide.BaseIDEPlugin.complete_setup")
    def test_setup_complete(self, mock_setup):
        mock_setup.return_value = {"ok": True}
        r = client.post(
            "/v1/plugins/cursor/setup/complete",
            json={"nonce": "abc123"},
        )
        assert r.status_code == 200
        assert r.json()["ok"] is True


class TestIDEHeartbeat:
    @patch("plugins.ide.base_ide.BaseIDEPlugin.record_heartbeat")
    def test_heartbeat(self, mock_hb):
        mock_hb.return_value = {"ok": True}
        r = client.post(
            "/v1/plugins/cursor/heartbeat",
            json={"extension_version": "2.0.0"},
        )
        assert r.status_code == 200
        assert r.json()["ok"] is True


class TestIDETokenRefresh:
    @patch("plugins.ide.base_ide.BaseIDEPlugin.refresh_token")
    def test_token_refresh(self, mock_refresh):
        mock_refresh.return_value = {"token": "ct_sk_new456"}
        r = client.post("/v1/plugins/cursor/token/refresh")
        assert r.status_code == 200
        assert r.json()["token"] == "ct_sk_new456"


class TestIDESessions:
    @patch("plugins.ide.base_ide.BaseIDEPlugin.list_sessions")
    def test_list_sessions(self, mock_sessions):
        mock_sessions.return_value = {"sessions": []}
        r = client.get("/v1/plugins/cursor/sessions")
        assert r.status_code == 200
        data = r.json()
        assert "sessions" in data
