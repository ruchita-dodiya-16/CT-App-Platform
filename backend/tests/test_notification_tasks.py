"""Tests for tasks.notification_tasks — Slack / test notifications."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib
from unittest.mock import MagicMock, patch

import httpx


def _load_module():
    """Import notification_tasks with a fake celery so decorators pass through."""
    fake_celery = MagicMock()
    fake_celery.task = lambda **kw: lambda fn: fn
    with patch.dict(
        "sys.modules",
        {
            "celery_app": MagicMock(celery=fake_celery),
            "database.db": MagicMock(),
            "database.models.integration_models": MagicMock(),
        },
    ):
        import tasks.notification_tasks as mod

        importlib.reload(mod)
        return mod


class TestSendSlackMessage:
    def _setup_session(self, mod, config=None):
        mock_session = MagicMock()
        mock_query = mock_session.query.return_value.filter.return_value
        mock_query.first.return_value = config
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_session)
        ctx.__exit__ = MagicMock(return_value=False)
        mod.get_db_session = MagicMock(return_value=ctx)

    def test_no_slack_config(self):
        mod = _load_module()
        self._setup_session(mod, config=None)
        result = mod.send_slack_message(org_id=1, channel="#general", text="hi")
        assert result == {"ok": False, "error": "slack_not_configured"}

    def test_no_webhook_url(self):
        mod = _load_module()
        config = MagicMock(config={})
        self._setup_session(mod, config=config)
        result = mod.send_slack_message(org_id=1, channel="#general", text="hi")
        assert result == {"ok": False, "error": "no_webhook_url"}

    def test_successful_send(self):
        mod = _load_module()
        config = MagicMock(config={"webhook_url": "https://hooks.slack.com/test"})
        self._setup_session(mod, config=config)
        mock_resp = MagicMock(status_code=200)
        with patch.object(mod.httpx, "post", return_value=mock_resp):
            result = mod.send_slack_message(org_id=1, channel="#general", text="hello", blocks=[{"type": "section"}])
        assert result == {"ok": True, "status": 200}

    def test_webhook_failure(self):
        mod = _load_module()
        config = MagicMock(config={"webhook_url": "https://hooks.slack.com/bad"})
        self._setup_session(mod, config=config)
        with patch.object(mod.httpx, "post", side_effect=httpx.RequestError("timeout")):
            result = mod.send_slack_message(org_id=1, channel="#general", text="hi")
        assert result["ok"] is False
        assert "timeout" in result["error"]

    def test_invalid_webhook_scheme(self):
        mod = _load_module()
        config = MagicMock(config={"webhook_url": "http://hooks.slack.com/insecure"})
        self._setup_session(mod, config=config)
        result = mod.send_slack_message(org_id=1, channel="#general", text="hi")
        assert result == {"ok": False, "error": "invalid_webhook_url"}


class TestSendTestNotification:
    def test_slack_provider_delegates(self):
        mod = _load_module()
        mod.send_slack_message = MagicMock(return_value={"ok": True})
        result = mod.send_test_notification(org_id=1, provider="slack")
        mod.send_slack_message.assert_called_once()
        assert result == {"ok": True}

    def test_unknown_provider_returns_stub(self):
        mod = _load_module()
        result = mod.send_test_notification(org_id=1, provider="teams")
        assert result["ok"] is True
        assert "stub" in result["message"]
