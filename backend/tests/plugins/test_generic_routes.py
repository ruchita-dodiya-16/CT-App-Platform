"""Tests for generic plugin routes: per-org webhook, setup-assets, test-connection."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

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


def _make_mock_plugin(plugin_id="github"):
    p = MagicMock()
    p.plugin_id = plugin_id
    p.meta = {
        "plugin_id": plugin_id,
        "name": plugin_id.title(),
        "category": "vcs",
        "description": "Mock plugin",
        "deployment_mode": "cloud",
    }
    p.category = MagicMock(value="vcs")
    p.get_connection_status.return_value = {"connected": False, "status": "not_configured"}
    p.supports.return_value = False
    return p


class TestSetupAssetsRoute:
    def test_setup_assets_requires_auth(self):
        """GET /v1/plugins/{id}/setup-assets requires authentication."""
        resp = client.get(f"{BASE}/github/setup-assets")
        assert resp.status_code in (401, 403)

    def test_setup_assets_returns_200_when_authed(self):
        """GET /v1/plugins/{id}/setup-assets returns 200 for authenticated user."""
        mock_p = _make_mock_plugin("github")
        mock_p.get_setup_assets = AsyncMock(return_value={"webhook_url": "https://example.com/wh"})
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                resp = client.get(f"{BASE}/github/setup-assets")
        assert resp.status_code == 200
        data = resp.json()
        assert "webhook_url" in data

    def test_setup_assets_plugin_not_found_returns_404(self):
        """GET /v1/plugins/{id}/setup-assets returns 404 for unknown plugin."""
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                resp = client.get(f"{BASE}/nonexistent_xyz/setup-assets")
        assert resp.status_code == 404

    def test_setup_assets_empty_dict_in_cloud(self):
        """Cloud-mode plugins return {} from get_setup_assets."""
        mock_p = _make_mock_plugin("github")
        mock_p.get_setup_assets = AsyncMock(return_value={})
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                resp = client.get(f"{BASE}/github/setup-assets")
        assert resp.status_code == 200
        assert resp.json() == {}


class TestTestConnectionRoute:
    def test_test_connection_requires_auth(self):
        """POST /v1/plugins/{id}/test-connection requires authentication."""
        resp = client.post(f"{BASE}/github/test-connection")
        assert resp.status_code in (401, 403)

    def test_test_connection_returns_200_on_success(self):
        """POST /v1/plugins/{id}/test-connection returns 200 when test passes."""
        mock_p = _make_mock_plugin("github")
        mock_p.test_connection = AsyncMock(return_value={"ok": True, "latency_ms": 50})
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
                resp = client.post(f"{BASE}/github/test-connection", json={})
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("ok") is True

    def test_test_connection_plugin_not_found_returns_404(self):
        """POST /v1/plugins/{id}/test-connection returns 404 for unknown plugin."""
        with _auth():
            with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=None):
                resp = client.post(f"{BASE}/nonexistent_xyz/test-connection", json={})
        assert resp.status_code == 404


class TestPerOrgWebhookRoute:
    def test_per_org_webhook_unknown_plugin_returns_404(self):
        """POST /v1/plugins/{id}/webhooks/{org_id} returns 404 for unknown plugin."""
        resp = client.post(
            f"{BASE}/nonexistent_plugin_xyz/webhooks/1",
            content=b'{"test": true}',
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 404

    def test_per_org_webhook_known_plugin_routed(self):
        """POST /v1/plugins/github/webhooks/{org_id} is routed to the plugin handler."""
        mock_p = _make_mock_plugin("github")
        mock_p.handle_webhook = AsyncMock(return_value={"ok": True})
        mock_p.verify_webhook_signature = MagicMock(return_value=(True, "ok"))
        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            resp = client.post(
                f"{BASE}/github/webhooks/1",
                content=b'{"action": "ping"}',
                headers={
                    "content-type": "application/json",
                    "x-hub-signature-256": "sha256=aabbcc",
                },
            )
        # Route exists — we expect 200, 400, or 422 (signature mismatch), but NOT 404
        assert resp.status_code != 404


# ── OAuth install RBAC — Bug #1 regression tests ─────────────────────────────


def _make_admin_required_plugin(plugin_id="linear"):
    """Create a mock plugin that has admin_required=True in its manifest."""
    p = MagicMock()
    p.plugin_id = plugin_id
    p.meta = {
        "plugin_id": plugin_id,
        "name": plugin_id.title(),
        "category": "ticket",
        "description": "Mock admin-required plugin",
        "deployment_mode": "cloud",
    }
    p.category = MagicMock(value="ticket")
    manifest = MagicMock()
    manifest.admin_required = True
    p._manifest = manifest
    p.supports.return_value = False  # not APP_INSTALL, not OAUTH by default
    p.get_connection_status.return_value = {"connected": False}
    return p


def _make_oauth_plugin(plugin_id="notion"):
    """Create a mock plugin that supports OAUTH and does NOT require admin."""
    from plugins.categories import PluginCapability

    p = MagicMock()
    p.plugin_id = plugin_id
    p.meta = {
        "plugin_id": plugin_id,
        "name": plugin_id.title(),
        "category": "kb",
        "description": "Mock oauth plugin",
        "deployment_mode": "cloud",
    }
    p.category = MagicMock(value="kb")
    manifest = MagicMock()
    manifest.admin_required = True
    p._manifest = manifest
    p.get_oauth_install_url.return_value = "https://example.com/oauth/authorize"
    p.get_connection_status.return_value = {"connected": False}

    def supports_side_effect(cap):
        return cap == PluginCapability.OAUTH

    p.supports.side_effect = supports_side_effect
    return p


class TestOAuthInstallRBACRegression:
    """Regression tests for Bug #1 — wrong role key caused owners to get 403."""

    def test_owner_can_install_admin_required_plugin(self):
        """org_role='owner' must be allowed through the RBAC check (Bug #1 fix)."""
        owner_user = {
            "id": 1,
            "email": "owner@example.com",
            "user_name": "Owner",
            "org_id": 1,
            "org_role": "owner",
            "roles": [],
        }
        mock_p = _make_oauth_plugin("linear")

        with (
            patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p),
            patch("core.oauth_state.encode_oauth_state", return_value="state-token"),
            patch("core.config.get_settings"),
        ):
            app.dependency_overrides[get_current_user] = lambda: owner_user
            resp = client.get(f"{BASE}/linear/oauth/install?org_id=1")
            app.dependency_overrides.pop(get_current_user, None)

        # Must NOT be 403 — owner is allowed
        assert resp.status_code != 403, f"Owner got 403 — Bug #1 regression! Body: {resp.text}"

    def test_admin_can_install_admin_required_plugin(self):
        """org_role='admin' must be allowed through the RBAC check (Bug #1 fix)."""
        admin_user = {
            "id": 2,
            "email": "admin@example.com",
            "user_name": "Admin",
            "org_id": 1,
            "org_role": "admin",
            "roles": [],
        }
        mock_p = _make_oauth_plugin("linear")

        with (
            patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p),
            patch("core.oauth_state.encode_oauth_state", return_value="state-token"),
            patch("core.config.get_settings"),
        ):
            app.dependency_overrides[get_current_user] = lambda: admin_user
            resp = client.get(f"{BASE}/linear/oauth/install?org_id=1")
            app.dependency_overrides.pop(get_current_user, None)

        assert resp.status_code != 403, f"Admin got 403 — Bug #1 regression! Body: {resp.text}"

    def test_member_is_blocked_from_admin_required_plugin(self):
        """org_role='member' must be blocked from admin_required plugins."""
        member_user = {
            "id": 3,
            "email": "member@example.com",
            "user_name": "Member",
            "org_id": 1,
            "org_role": "member",
            "roles": [],
        }
        mock_p = _make_oauth_plugin("linear")

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            app.dependency_overrides[get_current_user] = lambda: member_user
            resp = client.get(f"{BASE}/linear/oauth/install?org_id=1")
            app.dependency_overrides.pop(get_current_user, None)

        assert resp.status_code == 403

    def test_missing_org_role_key_defaults_to_member_blocked(self):
        """User with no 'org_role' key falls back to 'member' and is blocked (safe default)."""
        no_role_user = {
            "id": 4,
            "email": "norole@example.com",
            "user_name": "NoRole",
            "org_id": 1,
            # No 'org_role' key — old bug would always fall back to 'member'
            "roles": [],
        }
        mock_p = _make_oauth_plugin("linear")

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            app.dependency_overrides[get_current_user] = lambda: no_role_user
            resp = client.get(f"{BASE}/linear/oauth/install?org_id=1")
            app.dependency_overrides.pop(get_current_user, None)

        assert resp.status_code == 403

    def test_role_key_not_org_role_is_not_trusted(self):
        """User with 'role'='owner' (wrong key) must still be blocked — only 'org_role' is trusted."""
        wrong_key_user = {
            "id": 5,
            "email": "wrong@example.com",
            "user_name": "WrongKey",
            "org_id": 1,
            "role": "owner",  # wrong key — NOT trusted
            "roles": [],
        }
        mock_p = _make_oauth_plugin("linear")

        with patch("api.v1.routes.plugins.PluginRegistry.get", return_value=mock_p):
            app.dependency_overrides[get_current_user] = lambda: wrong_key_user
            resp = client.get(f"{BASE}/linear/oauth/install?org_id=1")
            app.dependency_overrides.pop(get_current_user, None)

        # 'role' key is wrong — should fall back to 'member' and be blocked
        assert resp.status_code == 403
