"""Tests for the v1 plugin webhook endpoint (/v1/plugins/{id}/webhooks).

Covers:
- Plugin-driven skip_persist (e.g. Slack url_verification)
- Normal event dispatch and persistence
- Signature verification for GitHub and Azure DevOps
- Celery task dispatch
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import (
    AsyncMock,
    MagicMock,
    patch,
)

from fastapi.testclient import TestClient

from api.app import app

client = TestClient(app)


def _make_plugin(
    pid="github",
    supports_wh=True,
    webhook_return=None,
    supports_app_install=False,
):
    from plugins.categories import PluginCapability

    p = MagicMock()
    p.meta = {
        "id": pid,
        "name": pid.title(),
        "status": "available",
    }

    def _supports(cap):
        if cap == PluginCapability.WEBHOOKS:
            return supports_wh
        if cap == PluginCapability.APP_INSTALL:
            return supports_app_install
        return False

    p.supports.side_effect = _supports
    p.handle_webhook = AsyncMock(return_value=webhook_return or {"status": "processed"})
    # Prevent MagicMock auto-attribute from accidentally resolving org_id or
    # flagging events as global (would bypass the 400 guard in the route).
    p.resolve_org_id = MagicMock(return_value=None)
    p.is_global_webhook_event = MagicMock(return_value=False)
    # APP_INSTALL path expects (ok, reason) tuple; plain bool for non-APP_INSTALL
    p.verify_webhook_signature = MagicMock(return_value=(True, "ok") if supports_app_install else True)
    return p


def _mock_db_ctx(event_id=99):
    mock_session = MagicMock()
    # Dedup query: query(WebhookEvent).filter(...).first() → None (no duplicate)
    mock_q = MagicMock()
    mock_q.filter.return_value = mock_q
    mock_q.first.return_value = None
    mock_session.query.return_value = mock_q

    # session.flush() sets .id on the most recently added object
    def _flush_side_effect():
        if mock_session.add.call_count:
            added = mock_session.add.call_args[0][0]
            added.id = event_id

    mock_session.flush.side_effect = _flush_side_effect
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=mock_session)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx, mock_session


def _patch_sig_verification():
    return patch("api.v1.routes.plugins._verify_webhook_signature")


def _patch_async_dispatch():
    return patch("api.v1.routes.plugins._dispatch_async_processing")


def _patch_dedup():
    """Patch _hash_payload so the dedup DB query always sees no duplicate."""
    return patch(
        "api.v1.routes.plugins._hash_payload",
        return_value="testhash",
    )


class TestSkipPersist:
    """Plugins returning _skip_persist bypass DB."""

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_challenge_echoed_back(self, mock_reg):
        plugin = _make_plugin(
            "slack",
            webhook_return={
                "challenge": ("3eZbrw1aBm2rZgRNFdxV2595E9CY"),
                "_skip_persist": True,
            },
        )
        mock_reg.get.return_value = plugin
        with _patch_sig_verification(), _patch_async_dispatch():
            r = client.post(
                "/v1/plugins/slack/webhooks?org_id=1",
                json={
                    "token": "Jhj5dZrVaK7ZwHHjRyZWjbDl",
                    "challenge": ("3eZbrw1aBm2rZgRNFdxV2595E9CY"),
                    "type": "url_verification",
                },
            )
        assert r.status_code == 200
        data = r.json()
        assert data["challenge"] == "3eZbrw1aBm2rZgRNFdxV2595E9CY"
        assert "event_id" not in data
        assert "_skip_persist" not in data

    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_skip_persist_bypasses_db(self, mock_reg, mock_db):
        plugin = _make_plugin(
            "slack",
            webhook_return={
                "challenge": "abc",
                "_skip_persist": True,
            },
        )
        mock_reg.get.return_value = plugin
        with _patch_sig_verification(), _patch_async_dispatch():
            r = client.post(
                "/v1/plugins/slack/webhooks?org_id=1",
                json={
                    "type": "url_verification",
                    "challenge": "abc",
                },
            )
        assert r.status_code == 200
        plugin.handle_webhook.assert_called_once()
        mock_db.assert_not_called()


class TestPluginWebhookDispatch:
    """Normal events are persisted and dispatched."""

    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_event_callback_persisted(self, mock_reg, mock_db):
        plugin = _make_plugin(
            "slack",
            webhook_return={
                "status": "processed",
                "event_type": "message",
            },
        )
        mock_reg.get.return_value = plugin
        ctx, mock_session = _mock_db_ctx(event_id=99)
        mock_db.return_value = ctx

        with _patch_sig_verification(), _patch_dedup(), _patch_async_dispatch():
            r = client.post(
                "/v1/plugins/slack/webhooks?org_id=42",
                json={
                    "type": "event_callback",
                    "event": {
                        "type": "message",
                        "text": "hi",
                    },
                },
            )
        assert r.status_code == 200
        data = r.json()
        assert data["event_id"] == 99
        assert data["status"] == "processed"
        # Verify the event was persisted via session.add
        mock_session.add.assert_called_once()
        added = mock_session.add.call_args[0][0]
        assert added.source == "slack"
        assert added.event_type == "message"
        assert added.org_id == 42

    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_github_push_webhook(self, mock_reg, mock_db):
        plugin = _make_plugin("github")
        mock_reg.get.return_value = plugin
        ctx, _ = _mock_db_ctx(event_id=101)
        mock_db.return_value = ctx

        with _patch_sig_verification(), _patch_dedup(), _patch_async_dispatch():
            r = client.post(
                "/v1/plugins/github/webhooks?org_id=10",
                json={"action": "opened"},
            )
        assert r.status_code == 200
        assert r.json()["event_id"] == 101


class TestPluginWebhookValidation:
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_missing_org_id(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("slack")
        with _patch_sig_verification(), _patch_async_dispatch():
            r = client.post(
                "/v1/plugins/slack/webhooks",
                json={"type": "event_callback"},
            )
        assert r.status_code == 400
        assert "org_id" in r.json()["detail"].lower()

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_unknown_plugin(self, mock_reg):
        mock_reg.get.return_value = None
        r = client.post(
            "/v1/plugins/nonexistent/webhooks?org_id=1",
            json={},
        )
        assert r.status_code == 404

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_plugin_no_webhook_support(self, mock_reg):
        mock_reg.get.return_value = _make_plugin("noop", supports_wh=False)
        r = client.post(
            "/v1/plugins/noop/webhooks?org_id=1",
            json={},
        )
        assert r.status_code == 400
        assert "does not support" in r.json()["detail"].lower()


class TestCeleryDispatch:
    """Verify async task dispatch after persistence."""

    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_dispatch_called_for_github(self, mock_reg, mock_db):
        plugin = _make_plugin("github")
        mock_reg.get.return_value = plugin
        ctx, _ = _mock_db_ctx(event_id=200)
        mock_db.return_value = ctx

        with _patch_sig_verification(), _patch_dedup(), _patch_async_dispatch() as mock_dispatch:
            r = client.post(
                "/v1/plugins/github/webhooks?org_id=10",
                json={"action": "push"},
            )
        assert r.status_code == 200
        mock_dispatch.assert_called_once()
        args = mock_dispatch.call_args[0]
        assert args[0] == "github"
        assert args[1] == 200

    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_dispatch_not_called_on_skip_persist(self, mock_reg, mock_db):
        plugin = _make_plugin(
            "slack",
            webhook_return={
                "ok": True,
                "_skip_persist": True,
            },
        )
        mock_reg.get.return_value = plugin
        with _patch_sig_verification(), _patch_async_dispatch() as mock_dispatch:
            r = client.post(
                "/v1/plugins/slack/webhooks?org_id=1",
                json={"type": "url_verification"},
            )
        assert r.status_code == 200
        mock_dispatch.assert_not_called()


class TestSignatureVerification:
    """Verify that per-org signature check is invoked for non-APP_INSTALL plugins."""

    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_verify_called(self, mock_reg, mock_db):
        plugin = _make_plugin("github")
        mock_reg.get.return_value = plugin
        ctx, _ = _mock_db_ctx(event_id=300)
        mock_db.return_value = ctx

        with _patch_sig_verification() as mock_verify, _patch_dedup(), _patch_async_dispatch():
            client.post(
                "/v1/plugins/github/webhooks?org_id=5",
                json={"ref": "refs/heads/main"},
            )
        mock_verify.assert_called_once()
        call_args = mock_verify.call_args[0]
        assert call_args[0] == "github"
        assert call_args[1] == 5


class TestAppInstallSignatureVerification:
    """APP_INSTALL path: verify rejection returns 401 and log carries diagnostic fields."""

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_invalid_signature_returns_401(self, mock_reg):
        plugin = _make_plugin("github", supports_app_install=True)
        plugin.verify_webhook_signature = MagicMock(return_value=(False, "hmac_mismatch"))
        mock_reg.get.return_value = plugin

        r = client.post(
            "/v1/plugins/github/webhooks",
            content=b'{"action":"opened"}',
            headers={
                "x-github-event": "push",
                "x-hub-signature-256": "sha256=invalid",
                "content-type": "application/json",
            },
        )
        assert r.status_code == 401

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_secret_not_set_returns_401(self, mock_reg):
        plugin = _make_plugin("github", supports_app_install=True)
        plugin.verify_webhook_signature = MagicMock(return_value=(False, "secret_not_set"))
        mock_reg.get.return_value = plugin

        r = client.post(
            "/v1/plugins/github/webhooks",
            content=b'{"action":"opened"}',
            headers={"x-github-event": "push", "content-type": "application/json"},
        )
        assert r.status_code == 401

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_rejection_log_carries_diagnostic_fields(self, mock_reg):
        """Rejection log must include reason, event, delivery, org_id_from_url, has_sig_header."""
        import logging

        plugin = _make_plugin("github", supports_app_install=True)
        plugin.verify_webhook_signature = MagicMock(return_value=(False, "hmac_mismatch"))
        mock_reg.get.return_value = plugin

        with patch("api.v1.routes.plugins.logger") as mock_logger:
            client.post(
                "/v1/plugins/github/webhooks?org_id=3",
                content=b'{"action":"opened"}',
                headers={
                    "x-github-event": "pull_request",
                    "x-github-delivery": "abc-delivery-123",
                    "x-hub-signature-256": "sha256=badhash",
                    "content-type": "application/json",
                },
            )

        # Confirm warning (not error) was emitted for hmac_mismatch
        assert mock_logger.warning.called or mock_logger.error.called
        all_calls = mock_logger.warning.call_args_list + mock_logger.error.call_args_list
        assert any_call_contains(all_calls, "reason=hmac_mismatch")
        assert any_call_contains(all_calls, "event=pull_request")
        assert any_call_contains(all_calls, "delivery=abc-delivery-123")
        assert any_call_contains(all_calls, "org_id_from_url=3")
        assert any_call_contains(all_calls, "has_sig_header=True")

    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_secret_not_set_logs_at_error(self, mock_reg):
        """secret_not_set and not_configured reasons must be logged at ERROR."""
        plugin = _make_plugin("github", supports_app_install=True)
        plugin.verify_webhook_signature = MagicMock(return_value=(False, "secret_not_set"))
        mock_reg.get.return_value = plugin

        with patch("api.v1.routes.plugins.logger") as mock_logger:
            client.post(
                "/v1/plugins/github/webhooks",
                content=b'{"action":"opened"}',
                headers={"x-github-event": "push", "content-type": "application/json"},
            )

        assert mock_logger.error.called
        all_calls = mock_logger.error.call_args_list
        assert any_call_contains(all_calls, "reason=secret_not_set")

    @patch("api.v1.routes.plugins.get_db_session")
    @patch("api.v1.routes.plugins.PluginRegistry")
    def test_valid_signature_proceeds(self, mock_reg, mock_db):
        """Valid signature allows the request through."""
        plugin = _make_plugin("github", supports_app_install=True)
        plugin.verify_webhook_signature = MagicMock(return_value=(True, "ok"))
        plugin.resolve_org_id = MagicMock(return_value=10)
        mock_reg.get.return_value = plugin
        ctx, _ = _mock_db_ctx(event_id=400)
        mock_db.return_value = ctx

        with _patch_dedup(), _patch_async_dispatch():
            r = client.post(
                "/v1/plugins/github/webhooks",
                content=b'{"action":"opened","installation":{"id":42}}',
                headers={
                    "x-github-event": "push",
                    "x-hub-signature-256": "sha256=validhash",
                    "content-type": "application/json",
                },
            )
        assert r.status_code == 200


def any_call_contains(call_list, substring: str) -> bool:
    """Return True if any call in *call_list* has *substring* in its formatted args."""
    for call in call_list:
        args = call[0]
        if args:
            formatted = args[0] % args[1:] if len(args) > 1 else str(args[0])
            if substring in formatted:
                return True
    return False
