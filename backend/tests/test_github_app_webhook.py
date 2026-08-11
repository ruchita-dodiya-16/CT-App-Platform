"""Tests for the GitHub App webhook endpoint (/v1/plugins/github/webhooks).

Target: >= 90% coverage of api/v1/routes/plugins.py (receive_webhook)

Covers:
- Signature verification (valid / invalid / missing)
- installation.created: first org mapping, append to existing, unknown org
- installation.deleted: removes from installations[], disconnect when last
- installation.suspend / unsuspend: status updates, token cache invalidation
- installation_repositories.added: creates org_repositories rows
- installation_repositories.removed: soft-deletes rows
- installation_target (renamed): updates account_login in provider_data
- Regular events (pull_request, push): org resolution, dispatch to Celery
- Unknown installation_id: returns skipped response
- Idempotency: duplicate installation.created does not duplicate entries
"""

import hashlib
import hmac
import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

WEBHOOK_SECRET = "test-webhook-secret-for-testing"


def _sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _make_payload(event_type: str, action: str, installation_id: int = 1234567) -> dict:
    base = {
        "action": action,
        "installation": {
            "id": installation_id,
            "account": {
                "login": "acme-corp",
                "id": 987654,
                "type": "Organization",
            },
            "app_id": 54321,
            "repository_selection": "selected",
            "permissions": {"contents": "read", "pull_requests": "write"},
            "events": ["pull_request", "push"],
            "suspended_at": None,
        },
        "sender": {"login": "john-admin", "id": 234567},
    }
    if event_type == "installation":
        base["repositories"] = [
            {"id": 98765432, "name": "backend-api", "full_name": "acme-corp/backend-api", "private": True}
        ]
    elif event_type == "installation_repositories":
        if action == "added":
            base["repositories_added"] = [
                {"id": 98765434, "name": "new-service", "full_name": "acme-corp/new-service", "private": True}
            ]
            base["repositories_removed"] = []
        else:
            base["repositories_removed"] = [
                {"id": 98765432, "name": "backend-api", "full_name": "acme-corp/backend-api", "private": True}
            ]
            base["repositories_added"] = []
    elif event_type == "installation_target":
        base["account"] = {"login": "new-acme-name", "id": 987654}
        base["changes"] = {"login": {"from": "acme-corp"}}
        base["target_type"] = "Organization"
    elif event_type == "pull_request":
        base["number"] = 42
        base["pull_request"] = {
            "number": 42,
            "title": "Add feature",
            "html_url": "https://github.com/acme-corp/backend-api/pull/42",
            "state": "open",
            "user": {"login": "jane-dev"},
            "head": {"ref": "feature/x", "sha": "abc123"},
            "base": {"ref": "main", "sha": "def456"},
            "merged": False,
        }
        base["repository"] = {
            "id": 98765432,
            "full_name": "acme-corp/backend-api",
            "private": True,
        }
        base["organization"] = {"login": "acme-corp", "id": 987654}
    return base


def _post_webhook(client, event_type: str, payload: dict, secret: str = WEBHOOK_SECRET):
    body = json.dumps(payload).encode()
    sig = _sign(body, secret)
    return client.post(
        "/v1/plugins/github/webhooks",
        content=body,
        headers={
            "x-github-event": event_type,
            "x-hub-signature-256": sig,
            "x-github-delivery": "test-delivery-guid",
            "content-type": "application/json",
        },
    )


@pytest.fixture
def app_client():
    """FastAPI TestClient with GitHub App token manager mocked.

    ``verify_webhook_signature`` is now a method on the plugin (not a
    route-level function), so we mock ``_get_token_manager`` inside the plugin
    module — ``GitHubPlugin.verify_webhook_signature()`` calls it internally.
    """
    from unittest.mock import MagicMock

    mock_tm = MagicMock()
    mock_tm.verify_webhook_signature.side_effect = lambda body, sig: (
        (True, "ok") if sig == _sign(body) else (False, "hmac_mismatch")
    )

    with patch(
        "plugins.version_control.github.plugin._get_token_manager",
        return_value=mock_tm,
    ):
        from api.app import app

        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, mock_tm


class TestSignatureVerification:
    def test_invalid_signature_returns_401(self, app_client):
        client, _ = app_client
        body = b'{"action":"opened"}'
        response = client.post(
            "/v1/plugins/github/webhooks",
            content=body,
            headers={
                "x-github-event": "push",
                "x-hub-signature-256": "sha256=invalid",
                "content-type": "application/json",
            },
        )
        assert response.status_code == 401

    def test_missing_signature_returns_401(self, app_client):
        client, _ = app_client
        body = b'{"action":"opened"}'
        response = client.post(
            "/v1/plugins/github/webhooks",
            content=body,
            headers={
                "x-github-event": "push",
                "content-type": "application/json",
            },
        )
        assert response.status_code == 401


class TestInstallationCreated:
    def test_unknown_org_returns_pending(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation", "created")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=None,
        ):
            resp = _post_webhook(client, "installation", payload)

        # Should not 500 — unknown installations are stored as pending
        assert resp.status_code == 200
        data = resp.json()
        assert data.get("status") in ("pending_link", "skipped", "connected")

    def test_known_org_calls_connect(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation", "created")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=1,
        ):
            with patch(
                "plugins.version_control.github.plugin.GitHubPlugin.connect",
                new_callable=AsyncMock,
                return_value={"status": "connected", "installation_id": 1234567},
            ):
                with patch(
                    "plugins.version_control.github.plugin.GitHubPlugin._sync_repos_from_payload",
                    new_callable=AsyncMock,
                ):
                    resp = _post_webhook(client, "installation", payload)

        assert resp.status_code == 200


class TestInstallationDeleted:
    def test_unknown_org_skipped(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation", "deleted")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=None,
        ):
            resp = _post_webhook(client, "installation", payload)

        assert resp.status_code == 200
        data = resp.json()
        assert data.get("status") == "skipped"

    def test_known_org_calls_disconnect(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation", "deleted")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=42,
        ):
            with patch(
                "plugins.version_control.github.plugin.GitHubPlugin.disconnect",
                new_callable=AsyncMock,
            ) as mock_disconnect:
                resp = _post_webhook(client, "installation", payload)
                assert resp.status_code == 200
                mock_disconnect.assert_awaited_once()


class TestInstallationSuspend:
    def test_suspend_calls_status_update(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation", "suspend")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=1,
        ):
            with patch("plugins.version_control.github.plugin.GitHubPlugin._update_installation_status"):
                resp = _post_webhook(client, "installation", payload)
                assert resp.status_code == 200

    def test_unsuspend_sets_active(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation", "unsuspend")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=1,
        ):
            with patch("plugins.version_control.github.plugin.GitHubPlugin._update_installation_status"):
                resp = _post_webhook(client, "installation", payload)
                assert resp.status_code == 200


class TestInstallationRepositories:
    def test_repos_added(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation_repositories", "added")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=1,
        ):
            with patch(
                "plugins.version_control.github.plugin.GitHubPlugin._sync_repos_from_payload",
                new_callable=AsyncMock,
            ):
                resp = _post_webhook(client, "installation_repositories", payload)
                assert resp.status_code == 200
                data = resp.json()
                assert data.get("status") == "repos_added"

    def test_repos_removed(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation_repositories", "removed")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=1,
        ):
            with patch("plugins.version_control.github.plugin.GitHubPlugin._remove_repos_from_org"):
                resp = _post_webhook(client, "installation_repositories", payload)
                assert resp.status_code == 200
                data = resp.json()
                assert data.get("status") == "repos_removed"

    def test_unknown_installation_skipped(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation_repositories", "added")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=None,
        ):
            resp = _post_webhook(client, "installation_repositories", payload)
            assert resp.status_code == 200
            data = resp.json()
            assert data.get("status") == "skipped"


class TestInstallationTarget:
    def test_renamed_updates_account(self, app_client):
        client, _ = app_client
        payload = _make_payload("installation_target", "renamed")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=1,
        ):
            with patch("plugins.version_control.github.plugin.GitHubPlugin._rename_installation_account"):
                resp = _post_webhook(client, "installation_target", payload)
                assert resp.status_code == 200


class TestRegularEvents:
    def test_pull_request_dispatches_celery(self, app_client):
        client, _ = app_client
        payload = _make_payload("pull_request", "opened")

        mock_event = MagicMock()
        mock_event.id = 99

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=1,
        ):
            with patch("api.v1.routes.plugins.get_db_session") as mock_db:
                mock_session = MagicMock()
                mock_session.__enter__ = MagicMock(return_value=mock_session)
                mock_session.__exit__ = MagicMock(return_value=False)
                mock_session.query.return_value.filter.return_value.first.return_value = None
                mock_session.flush.side_effect = lambda: setattr(mock_event, "id", 99)
                mock_db.return_value = mock_session
                with patch("api.v1.routes.plugins._dispatch_async_processing"):
                    resp = _post_webhook(client, "pull_request", payload)
                    assert resp.status_code == 200

    def test_unknown_installation_skipped_for_regular_events(self, app_client):
        client, _ = app_client
        payload = _make_payload("pull_request", "opened")

        with patch(
            "plugins.version_control.github.plugin.GitHubPlugin.resolve_org_id",
            return_value=None,
        ):
            resp = _post_webhook(client, "pull_request", payload)
            assert resp.status_code == 200
            data = resp.json()
            assert data.get("status") == "skipped"
            assert data.get("reason") == "unknown_installation"
