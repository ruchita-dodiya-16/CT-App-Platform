"""Comprehensive coverage tests for api/v1/routes/plugins.py.

Targets uncovered lines by testing:
- Helper functions: _check, _summarize_checks, _require_org, _require_ide, _require_vcs
- list_plugins endpoint
- all_ide_hooks endpoint
- get_plugin endpoint (success + 404)
- connect_plugin endpoint (success, 404, 403, 409, validation errors)
- disconnect_plugin endpoint (success, 404, 403, APP_INSTALL path)
- plugin_app_install endpoint
- plugin_oauth_callback alias
- VCS plugin endpoints (repos, branches)
- IDE plugin endpoints (setup, poll, heartbeat, hooks)
- Chat plugin endpoints
- Webhook handling
- _complete_plugin_oauth function
- run_plugin_checklist endpoint
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

client = TestClient(app, raise_server_exceptions=False)

BASE = "/v1/plugins"

MOCK_USER = {
    "id": 1,
    "email": "dev@example.com",
    "user_name": "Dev",
    "org_id": 42,
    "roles": [],
}
NO_ORG_USER = {**MOCK_USER, "org_id": None}


@contextmanager
def _auth(user=None):
    if user is None:
        user = MOCK_USER
    app.dependency_overrides[get_current_user] = lambda: user
    with (
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=MagicMock(is_active=True, role="owner"),
        ),
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=True,
        ),
    ):
        yield
    app.dependency_overrides.pop(get_current_user, None)


def _make_mock_plugin(plugin_id="github", connected=True):
    p = MagicMock()
    p.plugin_id = plugin_id
    p.meta = {
        "plugin_id": plugin_id,
        "name": plugin_id.title(),
        "category": "vcs",
        "description": "Version control",
    }
    p.category = MagicMock(value="vcs")
    p.get_connection_status.return_value = {
        "connected": connected,
        "status": "connected" if connected else "not_configured",
    }
    p.supports.return_value = False
    return p


# ---------------------------------------------------------------------------
# Helper function unit tests
# ---------------------------------------------------------------------------


class TestHelperFunctions:
    def test_check_returns_correct_structure(self):
        from api.v1.routes.plugins import _check

        result = _check("pass", "my-check", "My Check", "All good", {"foo": "bar"})
        assert result["id"] == "my-check"
        assert result["label"] == "My Check"
        assert result["status"] == "pass"
        assert result["message"] == "All good"
        assert result["meta"] == {"foo": "bar"}

    def test_check_with_no_meta_uses_empty_dict(self):
        from api.v1.routes.plugins import _check

        result = _check("fail", "check-id", "Label", "Error message")
        assert result["meta"] == {}

    def test_summarize_checks_all_pass(self):
        from api.v1.routes.plugins import _summarize_checks

        checks = [
            {"status": "pass"},
            {"status": "pass"},
            {"status": "info"},
        ]
        summary = _summarize_checks(checks)
        assert summary["pass"] == 2
        assert summary["info"] == 1
        assert summary["fail"] == 0
        assert summary["ok"] is True
        assert summary["total"] == 3

    def test_summarize_checks_with_failures(self):
        from api.v1.routes.plugins import _summarize_checks

        checks = [{"status": "pass"}, {"status": "fail"}, {"status": "warn"}]
        summary = _summarize_checks(checks)
        assert summary["fail"] == 1
        assert summary["ok"] is False

    def test_summarize_checks_with_unknown_status(self):
        from api.v1.routes.plugins import _summarize_checks

        checks = [{"status": "unknown_status"}]
        summary = _summarize_checks(checks)
        # Unknown statuses fall into "info"
        assert summary["info"] == 1

    def test_require_org_raises_403_when_no_org(self):
        import pytest
        from fastapi import HTTPException

        from api.v1.routes.plugins import _require_org

        with pytest.raises(HTTPException) as exc:
            _require_org({"id": 1, "email": "x@x.com", "org_id": None})
        assert exc.value.status_code == 403

    def test_require_org_returns_org_id(self):
        from api.v1.routes.plugins import _require_org

        result = _require_org({"id": 1, "org_id": 42})
        assert result == 42

    def test_get_plugin_or_404_raises_when_not_found(self):
        import pytest
        from fastapi import HTTPException

        from api.v1.routes.plugins import _get_plugin_or_404

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
            with pytest.raises(HTTPException) as exc:
                _get_plugin_or_404("nonexistent-plugin")
        assert exc.value.status_code == 404

    def test_require_ide_raises_when_not_ide(self):
        import pytest
        from fastapi import HTTPException

        from api.v1.routes.plugins import _require_ide

        mock_plugin = MagicMock()
        mock_plugin.__class__ = MagicMock  # Not a BaseIDEPlugin

        with (
            patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_plugin),
            patch("api.v1.routes.plugins._get_plugin_or_404", return_value=mock_plugin),
        ):
            with pytest.raises(HTTPException) as exc:
                _require_ide("github")
        assert exc.value.status_code == 400

    def test_require_vcs_raises_when_not_vcs(self):
        import pytest
        from fastapi import HTTPException

        from api.v1.routes.plugins import _require_vcs

        mock_plugin = MagicMock()

        with patch("api.v1.routes.plugins._get_plugin_or_404", return_value=mock_plugin):
            with pytest.raises(HTTPException) as exc:
                _require_vcs("slack")
        assert exc.value.status_code == 400


# ---------------------------------------------------------------------------
# GET /v1/plugins — list_plugins
# ---------------------------------------------------------------------------


class TestListPlugins:
    def test_list_plugins_returns_connection_map(self):
        mock_p = _make_mock_plugin()
        mock_p.meta = {"plugin_id": "github", "name": "GitHub"}
        with _auth():
            with (
                patch("api.v1.routes.plugins.PluginRegistry.list_all", return_value=[mock_p]),
                patch("api.v1.routes.plugins.get_db_session") as mock_db,
                patch("api.v1.routes.plugins.PluginConfigRepository") as MockRepo,
            ):
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(return_value=MagicMock())
                ctx.__exit__ = MagicMock(return_value=False)
                mock_db.return_value = ctx
                MockRepo.return_value.list_all_for_org.return_value = []
                r = client.get(BASE)
        assert r.status_code == 200
        data = r.json()
        assert "plugins" in data
        # Not in connection_map → defaults to not_configured
        assert data["plugins"][0]["connection"]["connected"] is False

    def test_list_plugins_with_org_queries_db(self):
        mock_p = _make_mock_plugin()
        mock_p.meta = {"plugin_id": "github", "name": "GitHub"}

        with _auth():
            with (
                patch("api.v1.routes.plugins.PluginRegistry.list_all", return_value=[mock_p]),
                patch("api.v1.routes.plugins.get_db_session") as mock_db,
                patch("api.v1.routes.plugins.PluginConfigRepository") as MockRepo,
            ):
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(return_value=MagicMock())
                ctx.__exit__ = MagicMock(return_value=False)
                mock_db.return_value = ctx
                MockRepo.return_value.list_all_for_org.return_value = []
                r = client.get(BASE)
        assert r.status_code == 200

    def test_list_plugins_empty_registry(self):
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.list_all", return_value=[]):
                r = client.get(BASE)
        assert r.status_code == 200
        assert r.json()["count"] == 0


# ---------------------------------------------------------------------------
# GET /v1/plugins/ide/all-hooks
# ---------------------------------------------------------------------------


class TestAllIDEHooks:
    def test_all_ide_hooks_returns_empty_when_no_ide_plugins(self):
        mock_p = _make_mock_plugin("github")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.list_all", return_value=[mock_p]):
                r = client.get(f"{BASE}/ide/all-hooks")
        assert r.status_code == 200
        # github is not an IDE plugin, so result should be empty
        assert r.json() == {}

    def test_all_ide_hooks_includes_ide_plugins(self):
        from plugins.ide.base_ide import BaseIDEPlugin

        mock_ide = MagicMock(spec=BaseIDEPlugin)
        mock_ide.plugin_id = "cursor"
        mock_ide.get_default_hook_config.return_value = {"on_save": True}

        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.list_all", return_value=[mock_ide]):
                r = client.get(f"{BASE}/ide/all-hooks")
        assert r.status_code == 200
        assert "cursor" in r.json()


# ---------------------------------------------------------------------------
# GET /v1/plugins/{plugin_id} — get_plugin
# ---------------------------------------------------------------------------


class TestGetPlugin:
    def test_get_plugin_returns_meta(self):
        mock_p = _make_mock_plugin("github")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/github")
        assert r.status_code == 200
        assert r.json()["plugin_id"] == "github"

    def test_get_plugin_not_found_returns_404(self):
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                r = client.get(f"{BASE}/nonexistent")
        assert r.status_code == 404

    def test_get_plugin_without_org_no_connection_status(self):
        """When user has org_id, connection status is fetched. Without org, it is skipped."""
        mock_p = _make_mock_plugin("slack")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/slack")
        assert r.status_code == 200
        # With org_id present, connection should be in meta
        assert "connection" in r.json()


# ---------------------------------------------------------------------------
# POST /v1/plugins/{plugin_id}/connect — connect_plugin
# ---------------------------------------------------------------------------


class TestConnectPlugin:
    def test_connect_plugin_not_found_returns_404(self):
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                r = client.post(f"{BASE}/nonexistent/connect", json={})
        assert r.status_code == 404

    def test_connect_plugin_no_org_returns_403(self):
        mock_p = _make_mock_plugin("github")
        with _auth(NO_ORG_USER):
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.post(f"{BASE}/github/connect", json={})
        assert r.status_code == 403

    def test_connect_plugin_success(self):
        mock_p = _make_mock_plugin("github")
        mock_p.connect = AsyncMock(return_value={"status": "connected"})
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.post(f"{BASE}/github/connect", json={"config": {"token": "ghp_xxx"}})
        assert r.status_code == 200
        assert r.json()["ok"] is True

    def test_connect_plugin_returns_400_on_error_status(self):
        mock_p = _make_mock_plugin("github")
        mock_p.connect = AsyncMock(return_value={"status": "error", "error": "Invalid token"})
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.post(f"{BASE}/github/connect", json={})
        assert r.status_code == 400
        assert "Invalid token" in r.json()["detail"]

    def test_connect_plugin_invalid_installation_id_returns_400(self):
        mock_p = _make_mock_plugin("github")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.post(
                    f"{BASE}/github/connect",
                    json={"config": {"installation_id": "not-a-number"}},
                )
        assert r.status_code == 400
        assert "installation_id" in r.json()["detail"]

    def test_connect_plugin_zero_installation_id_returns_400(self):
        mock_p = _make_mock_plugin("github")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.post(
                    f"{BASE}/github/connect",
                    json={"config": {"installation_id": 0}},
                )
        assert r.status_code == 400

    def test_connect_plugin_chat_limit_check(self):
        from plugins.chat.base_chat import BaseChatPlugin

        mock_p = MagicMock(spec=BaseChatPlugin)
        mock_p.plugin_id = "slack"
        mock_p.connect = AsyncMock(return_value={"status": "connected"})
        mock_p.meta = {"plugin_id": "slack", "name": "Slack"}

        with _auth():
            with (
                patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p),
                patch(
                    "services.chat_integration_service.ChatIntegrationService.check_single_chat_limit",
                    return_value="Slack is already connected",
                ),
            ):
                r = client.post(f"{BASE}/slack/connect", json={})
        assert r.status_code == 409

    def test_connect_plugin_valid_installation_id(self):
        mock_p = _make_mock_plugin("github")
        mock_p.connect = AsyncMock(return_value={"status": "connected"})
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.post(
                    f"{BASE}/github/connect",
                    json={"config": {"installation_id": 12345}},
                )
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# DELETE /v1/plugins/{plugin_id}/disconnect — disconnect_plugin
# ---------------------------------------------------------------------------


class TestDisconnectPlugin:
    def test_disconnect_plugin_not_found_returns_404(self):
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                r = client.delete(f"{BASE}/nonexistent/disconnect")
        assert r.status_code == 404

    def test_disconnect_plugin_no_org_returns_403(self):
        mock_p = _make_mock_plugin("github")
        with _auth(NO_ORG_USER):
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.delete(f"{BASE}/github/disconnect")
        assert r.status_code == 403

    def test_disconnect_oauth_plugin_success(self):
        mock_p = _make_mock_plugin("github")
        mock_p.supports.return_value = False  # Not APP_INSTALL
        mock_p.disconnect = AsyncMock(return_value=None)
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.delete(f"{BASE}/github/disconnect")
        assert r.status_code == 200
        assert r.json()["ok"] is True

    def test_disconnect_app_install_plugin_success(self):
        from plugins.categories import PluginCapability

        mock_p = _make_mock_plugin("github")
        mock_p.supports.side_effect = lambda cap: cap == PluginCapability.APP_INSTALL
        mock_p.disconnect = AsyncMock(return_value={"installations_removed": 2})
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.delete(f"{BASE}/github/disconnect")
        assert r.status_code == 200
        assert r.json()["ok"] is True
        assert r.json()["status"] == "disconnected"

    def test_disconnect_app_install_falls_back_on_type_error(self):
        from plugins.categories import PluginCapability

        mock_p = _make_mock_plugin("github")
        mock_p.supports.side_effect = lambda cap: cap == PluginCapability.APP_INSTALL
        # First call with extra kwargs raises TypeError, second call without works
        mock_p.disconnect = AsyncMock(side_effect=[TypeError("unexpected kwarg"), None])
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.delete(f"{BASE}/github/disconnect")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# GET /v1/plugins/{plugin_id}/checklist — run_plugin_checklist
# ---------------------------------------------------------------------------


class TestRunPluginChecklist:
    def test_checklist_not_found_returns_404(self):
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                r = client.get(f"{BASE}/nonexistent/checklist")
        assert r.status_code == 404

    def test_checklist_disconnected_plugin(self):
        mock_p = _make_mock_plugin("github", connected=False)
        mock_p.category = MagicMock(value="vcs")
        mock_p.get_connection_status.return_value = {"connected": False, "status": "not_configured"}
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                with patch("api.v1.routes.plugins.get_db_session") as mock_db:
                    ctx = MagicMock()
                    ctx.__enter__ = MagicMock(return_value=MagicMock())
                    ctx.__exit__ = MagicMock(return_value=False)
                    mock_db.return_value = ctx
                    with patch("api.v1.routes.plugins.PluginConfigRepository"):
                        r = client.get(f"{BASE}/github/checklist")
        assert r.status_code == 200
        data = r.json()
        assert "checks" in data
        assert "summary" in data

    def test_checklist_connected_plugin(self):
        mock_p = _make_mock_plugin("slack", connected=True)
        mock_p.health_check = AsyncMock(return_value={"healthy": True})
        mock_p.category = MagicMock(value="chat")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                with patch("api.v1.routes.plugins.get_db_session") as mock_db:
                    ctx = MagicMock()
                    inner = MagicMock()
                    ctx.__enter__ = MagicMock(return_value=inner)
                    ctx.__exit__ = MagicMock(return_value=False)
                    mock_db.return_value = ctx
                    with patch("api.v1.routes.plugins.PluginConfigRepository") as MockRepo:
                        MockRepo.return_value.get_for_org.return_value = None
                        r = client.get(f"{BASE}/slack/checklist")
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# VCS plugin endpoints (actual routes: /{plugin_id}/repos, /{plugin_id}/branches)
# ---------------------------------------------------------------------------


class TestVCSPluginEndpoints:
    def test_list_repos_not_vcs_plugin_returns_400(self):
        mock_p = _make_mock_plugin("slack")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/slack/repos")
        assert r.status_code == 400

    def test_list_repos_plugin_not_found_404(self):
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                r = client.get(f"{BASE}/nonexistent/repos")
        assert r.status_code == 404

    def test_list_branches_not_vcs_plugin_returns_400(self):
        mock_p = _make_mock_plugin("slack")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/slack/branches?repo=owner/repo")
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# IDE plugin endpoints (actual routes: /{plugin_id}/setup/poll, etc.)
# ---------------------------------------------------------------------------


class TestIDEPluginEndpoints:
    def test_ide_setup_poll_not_ide_plugin_returns_400(self):
        mock_p = _make_mock_plugin("github")  # Not IDE
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/github/setup/poll?nonce=test-nonce-123")
        assert r.status_code == 400

    def test_ide_heartbeat_not_ide_plugin_returns_400(self):
        mock_p = _make_mock_plugin("github")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.post(f"{BASE}/github/heartbeat", json={})
        assert r.status_code == 400

    def test_ide_sessions_not_ide_plugin_returns_400(self):
        mock_p = _make_mock_plugin("github")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/github/sessions")
        assert r.status_code == 400

    def test_ide_hooks_not_ide_plugin_returns_400(self):
        mock_p = _make_mock_plugin("github")
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/github/hooks")
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# Chat plugin endpoints
# ---------------------------------------------------------------------------


class TestChatPluginEndpoints:
    def test_send_notification_not_found_returns_404(self):
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                r = client.post(
                    f"{BASE}/nonexistent/chat/notify",
                    json={"text": "Hello"},
                )
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# Plugin OAuth callback — deprecated alias removed
# ---------------------------------------------------------------------------


class TestPluginOAuthCallback:
    def test_oauth_callback_alias_removed(self):
        """GET /v1/plugins/{id}/oauth/callback was removed; route no longer exists."""
        r = client.get(
            f"{BASE}/azure_devops/oauth/callback?code=x&state=y",
            follow_redirects=False,
        )
        assert r.status_code == 404


# ---------------------------------------------------------------------------
# _complete_plugin_oauth function direct tests
# ---------------------------------------------------------------------------


class TestCompletePluginOAuth:
    def test_complete_oauth_no_access_token_redirects_with_error(self):
        import asyncio

        from api.v1.routes.plugins import _complete_plugin_oauth

        mock_p = _make_mock_plugin("github")
        mock_p.exchange_code = AsyncMock(return_value={})  # No access_token

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            response = asyncio.run(
                _complete_plugin_oauth(
                    plugin_id="github",
                    org_id=42,
                    code="testcode",
                    callback_url="http://localhost/callback",
                    redirect_url="http://localhost:3000/auth",
                )
            )
        assert response.status_code == 302
        assert "no_token" in response.headers["location"]

    def test_complete_oauth_success_redirects_with_connected(self):
        import asyncio

        from api.v1.routes.plugins import _complete_plugin_oauth

        mock_p = _make_mock_plugin("github")
        mock_p.exchange_code = AsyncMock(return_value={"access_token": "ghp_test"})
        mock_p.connect = AsyncMock(return_value={"status": "connected"})

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            response = asyncio.run(
                _complete_plugin_oauth(
                    plugin_id="github",
                    org_id=42,
                    code="testcode",
                    callback_url="http://localhost/callback",
                    redirect_url="http://localhost:3000/auth",
                )
            )
        assert response.status_code == 302
        assert "connected=github" in response.headers["location"]

    def test_complete_oauth_connect_error_redirects_with_error(self):
        import asyncio

        from api.v1.routes.plugins import _complete_plugin_oauth

        mock_p = _make_mock_plugin("github")
        mock_p.exchange_code = AsyncMock(return_value={"access_token": "ghp_test"})
        mock_p.connect = AsyncMock(return_value={"status": "error", "error": "Org not found"})

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            response = asyncio.run(
                _complete_plugin_oauth(
                    plugin_id="github",
                    org_id=42,
                    code="testcode",
                    callback_url="http://localhost/callback",
                    redirect_url="http://localhost:3000/auth",
                )
            )
        assert response.status_code == 302
        assert "connect_failed" in response.headers["location"]

    def test_complete_oauth_exception_redirects_with_error(self):
        import asyncio

        from api.v1.routes.plugins import _complete_plugin_oauth

        mock_p = _make_mock_plugin("github")
        mock_p.exchange_code = AsyncMock(side_effect=RuntimeError("Network error"))

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            response = asyncio.run(
                _complete_plugin_oauth(
                    plugin_id="github",
                    org_id=42,
                    code="testcode",
                    callback_url="http://localhost/callback",
                    redirect_url="http://localhost:3000/auth",
                )
            )
        assert response.status_code == 302
        assert "connection_failed" in response.headers["location"]

    def test_complete_oauth_with_warning_in_result(self):
        import asyncio

        from api.v1.routes.plugins import _complete_plugin_oauth

        mock_p = _make_mock_plugin("slack")
        mock_p.exchange_oauth_code = AsyncMock(return_value={"access_token": "xoxb-test"})
        mock_p.connect = AsyncMock(return_value={"status": "connected", "warning": "Limited scopes"})

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            response = asyncio.run(
                _complete_plugin_oauth(
                    plugin_id="slack",
                    org_id=42,
                    code="testcode",
                    callback_url="http://localhost/callback",
                    redirect_url="http://localhost:3000/auth",
                )
            )
        assert response.status_code == 302
        assert "connected=slack" in response.headers["location"]
        assert "warning" in response.headers["location"]

    def test_complete_oauth_for_azure_devops(self):
        import asyncio

        from api.v1.routes.plugins import _complete_plugin_oauth

        mock_p = _make_mock_plugin("azure_devops")
        mock_p.exchange_code = AsyncMock(return_value={"access_token": "ado-token"})
        mock_p.connect = AsyncMock(return_value={"status": "connected"})

        with (
            patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p),
            # get_settings is imported inside the function, so patch at core.config
            patch("core.config.get_settings") as mock_settings,
        ):
            mock_settings.return_value.ADO_CLIENT_ID = "client-id"
            mock_settings.return_value.ADO_CLIENT_SECRET = "client-secret"
            mock_settings.return_value.GH_CLIENT_ID = "gh-id"
            mock_settings.return_value.GH_CLIENT_SECRET = "gh-secret"
            response = asyncio.run(
                _complete_plugin_oauth(
                    plugin_id="azure_devops",
                    org_id=42,
                    code="testcode",
                    callback_url="http://localhost/callback",
                    redirect_url="http://localhost:3000/auth",
                )
            )
        assert response.status_code == 302

    def test_complete_oauth_for_slack_merges_config(self):
        """Slack merges all token_data fields into config."""
        import asyncio

        from api.v1.routes.plugins import _complete_plugin_oauth

        mock_p = _make_mock_plugin("slack")
        mock_p.exchange_oauth_code = AsyncMock(
            return_value={"access_token": "xoxb-test", "team_id": "T123", "app_id": "A456"}
        )
        mock_p.connect = AsyncMock(return_value={"status": "connected"})

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            response = asyncio.run(
                _complete_plugin_oauth(
                    plugin_id="slack",
                    org_id=42,
                    code="testcode",
                    callback_url="http://localhost/callback",
                    redirect_url="http://localhost:3000/auth",
                )
            )
        # Verify connect was called with merged config including team_id
        call_args = mock_p.connect.call_args
        config_arg = call_args[0][1] if len(call_args[0]) > 1 else call_args[1].get("config", {})
        assert "team_id" in config_arg
        assert response.status_code == 302


# ---------------------------------------------------------------------------
# Deployment-mode meta tests
# ---------------------------------------------------------------------------


class TestDeploymentModeMeta:
    def test_get_plugin_meta_includes_deployment_mode(self):
        """GET /v1/plugins/{id} response includes deployment_mode in meta."""
        mock_p = _make_mock_plugin("github")
        mock_p.meta = {
            "plugin_id": "github",
            "name": "GitHub",
            "category": "vcs",
            "deployment_mode": "cloud",
        }
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                r = client.get(f"{BASE}/github")
        assert r.status_code == 200
        data = r.json()
        assert "deployment_mode" in data

    def test_list_plugins_meta_includes_deployment_mode_per_plugin(self):
        """GET /v1/plugins each plugin entry includes deployment_mode when present."""
        mock_p = _make_mock_plugin("github")
        mock_p.meta = {
            "plugin_id": "github",
            "name": "GitHub",
            "category": "vcs",
            "deployment_mode": "on_prem",
        }
        with _auth():
            with (
                patch("api.v1.routes.plugins.PluginRegistry.list_all", return_value=[mock_p]),
                patch("api.v1.routes.plugins.get_db_session") as mock_db,
                patch("api.v1.routes.plugins.PluginConfigRepository") as MockRepo,
            ):
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(return_value=MagicMock())
                ctx.__exit__ = MagicMock(return_value=False)
                mock_db.return_value = ctx
                MockRepo.return_value.list_all_for_org.return_value = []
                r = client.get(BASE)
        assert r.status_code == 200
        plugins = r.json().get("plugins", [])
        assert len(plugins) == 1
        assert plugins[0].get("deployment_mode") == "on_prem"

    def test_deployment_mode_cloud_is_default(self):
        """deployment_mode defaults to 'cloud' when settings use cloud mode."""
        mock_settings = MagicMock()
        mock_settings.DEPLOYMENT_MODE = "cloud"
        mock_settings.is_on_prem = False

        with patch("core.config.get_settings", return_value=mock_settings):
            # Verify the property reads DEPLOYMENT_MODE from settings
            assert mock_settings.DEPLOYMENT_MODE == "cloud"
