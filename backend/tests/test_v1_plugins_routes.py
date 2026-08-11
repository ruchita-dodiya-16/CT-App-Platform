"""
Mocked tests for the unified plugin API (/v1/plugins).

All PluginRegistry calls are patched — no real plugins loaded.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch  # noqa: F401

import pytest
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "plug@test.com",
    "user_name": "Plugin Tester",
    "roles": [],
    "org_id": 42,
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


def _make_plugin(pid="github", meta=None, supports_wh=False, supports_app_install=False):
    from plugins.categories import PluginCapability

    p = MagicMock()
    p.meta = meta or {"id": pid, "name": pid.title(), "status": "available"}
    p.connect = AsyncMock(return_value={"status": "connected"})
    p.disconnect = AsyncMock()
    p.health_check = AsyncMock(return_value={"healthy": True})

    def _supports(cap):
        if cap == PluginCapability.WEBHOOKS:
            return supports_wh
        if cap == PluginCapability.APP_INSTALL:
            return supports_app_install
        return False

    p.supports.side_effect = _supports
    p.handle_webhook = AsyncMock(return_value={"ok": True})
    # Prevent MagicMock auto-attribute from accidentally resolving org_id or
    # flagging events as global (would bypass the 400 guard in the route).
    p.resolve_org_id = MagicMock(return_value=None)
    p.is_global_webhook_event = MagicMock(return_value=False)
    p.verify_webhook_signature = MagicMock(return_value=True)
    return p


class TestListPlugins:
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginConfigRepository")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_list_all(self, mock_reg, mock_repo_cls, mock_db_ctx):
        mock_reg.list_all.return_value = [
            _make_plugin("github"),
            _make_plugin("slack"),
        ]
        mock_repo_cls.return_value.list_all_for_org.return_value = []
        mock_db_ctx.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_db_ctx.return_value.__exit__ = MagicMock(return_value=False)
        r = client.get("/v1/plugins")
        assert r.status_code == 200
        assert r.json()["count"] == 2


class TestGetPlugin:
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_get_existing(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("github")
        r = client.get("/v1/plugins/github")
        assert r.status_code == 200
        assert r.json()["id"] == "github"

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_get_not_found(self, mock_reg):
        mock_reg.get.return_value = None
        r = client.get("/v1/plugins/unknown")
        assert r.status_code == 404


class TestConnectPlugin:
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_connect_success(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("github")
        r = client.post("/v1/plugins/github/connect", json={"config": {"token": "x"}})
        assert r.status_code == 200
        assert r.json()["ok"] is True


class TestTestPlugin:
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_health_check(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("github")
        r = client.post("/v1/plugins/github/test")
        assert r.status_code == 200
        assert r.json()["healthy"] is True


class TestPluginWebhook:
    @patch("api.v1.routes.plugins._dispatch_async_processing")
    @patch("api.v1.routes.plugins._verify_webhook_signature")
    @patch("api.v1.routes.plugins._hash_payload", return_value="testhash")
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_webhook_with_org_id(self, mock_reg, mock_db, mock_hash, mock_verify, mock_dispatch):
        mock_reg.get.return_value = _make_plugin("github", supports_wh=True)
        mock_session = MagicMock()
        # Dedup check: query().filter().first() → None (no duplicate)
        mock_q = MagicMock()
        mock_q.filter.return_value = mock_q
        mock_q.first.return_value = None
        mock_session.query.return_value = mock_q

        # flush sets event id on the added object (flush takes no args)
        def _flush_side_effect():
            if mock_session.add.call_count:
                added = mock_session.add.call_args[0][0]
                added.id = 1

        mock_session.flush.side_effect = _flush_side_effect
        mock_db.return_value.__enter__ = lambda s: mock_session
        mock_db.return_value.__exit__ = MagicMock(return_value=False)
        r = client.post(
            "/v1/plugins/github/webhooks?org_id=42",
            json={"event": "push"},
        )
        assert r.status_code == 200

    @patch("services.brain_bridge.service.create_outbox_entry", side_effect=RuntimeError("outbox down"))
    @patch("api.v1.routes.plugins._dispatch_async_processing")
    @patch("api.v1.routes.plugins._verify_webhook_signature")
    @patch("api.v1.routes.plugins._hash_payload", return_value="testhash")
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_webhook_outbox_failure_bubbles_up(
        self,
        mock_reg,
        mock_db,
        mock_hash,
        mock_verify,
        mock_dispatch,
        mock_create_outbox,
    ):
        mock_reg.get.return_value = _make_plugin("github", supports_wh=True)
        mock_session = MagicMock()
        mock_q = MagicMock()
        mock_q.filter.return_value = mock_q
        mock_q.first.return_value = None
        mock_session.query.return_value = mock_q

        def _flush_side_effect():
            if mock_session.add.call_count:
                added = mock_session.add.call_args[0][0]
                added.id = 1

        mock_session.flush.side_effect = _flush_side_effect
        mock_db.return_value.__enter__ = lambda s: mock_session
        mock_db.return_value.__exit__ = MagicMock(return_value=False)

        with pytest.raises(RuntimeError, match="outbox down"):
            client.post("/v1/plugins/github/webhooks?org_id=42", json={"event": "push"})

        mock_dispatch.assert_not_called()

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_webhook_missing_org_id(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("github", supports_wh=True)
        r = client.post("/v1/plugins/github/webhooks", json={"event": "push"})
        assert r.status_code == 400
        assert "org_id" in r.json()["detail"].lower()

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_webhook_unsupported(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("github", supports_wh=False)
        r = client.post(
            "/v1/plugins/github/webhooks?org_id=42",
            json={"event": "push"},
        )
        assert r.status_code == 400
        assert "does not support" in r.json()["detail"].lower()

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_webhook_client_disconnect_returns_200(self, mock_reg):
        """If the sender drops the TCP connection before we read the body,
        the endpoint must return 200 (not 500) so the sender does not retry
        immediately (CT-DEV-8S)."""
        from starlette.requests import ClientDisconnect, Request

        mock_reg.get.return_value = _make_plugin("github", supports_wh=True)

        async def _raise_disconnect(self_req):
            raise ClientDisconnect()

        with patch.object(Request, "body", new=_raise_disconnect):
            r = client.post("/v1/plugins/github/webhooks?org_id=42", content=b"body")
        assert r.status_code == 200
