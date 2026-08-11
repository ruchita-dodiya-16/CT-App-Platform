"""Mocked tests for webhook configuration routes on plugin router."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "webhook@test.com",
    "user_name": "Webhook Tester",
    "roles": [],
    "org_id": 100,
    "org_role": "owner",
    "is_active": True,
}


def _override_user():
    return FAKE_USER


client = TestClient(app)

_MEMBER_PATCH = "services.organization_service.OrganizationService.get_member"
_PERM_PATCH = "services.organization_service.OrganizationService.check_permission"


class TestListWebhookConfig:
    @patch(_PERM_PATCH, return_value=True)
    @patch(_MEMBER_PATCH, return_value=MagicMock(is_active=True, role="owner"))
    @patch("api.v1.routes.plugins._get_plugin_or_404")
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("database.repositories.document_repo.WebhookSubscriptionRepository.list_for_plugin")
    def test_list_empty(self, mock_list, mock_db_ctx, mock_get_plugin, _m, _p):
        app.dependency_overrides[get_current_user] = _override_user

        mock_get_plugin.return_value = MagicMock()
        mock_session = MagicMock()
        mock_db_ctx.return_value.__enter__ = MagicMock(
            return_value=mock_session,
        )
        mock_db_ctx.return_value.__exit__ = MagicMock(
            return_value=False,
        )
        mock_list.return_value = []

        r = client.get("/v1/plugins/github/webhooks/config")
        assert r.status_code == 200
        assert r.json()["subscriptions"] == []
        assert r.json()["count"] == 0

        app.dependency_overrides.pop(get_current_user, None)

    @patch(_PERM_PATCH, return_value=True)
    @patch(_MEMBER_PATCH, return_value=MagicMock(is_active=True, role="owner"))
    @patch("api.v1.routes.plugins._get_plugin_or_404")
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("database.repositories.document_repo.WebhookSubscriptionRepository.list_for_plugin")
    def test_list_with_results(self, mock_list, mock_db_ctx, mock_get_plugin, _m, _p):
        app.dependency_overrides[get_current_user] = _override_user

        mock_get_plugin.return_value = MagicMock()
        mock_session = MagicMock()
        mock_db_ctx.return_value.__enter__ = MagicMock(
            return_value=mock_session,
        )
        mock_db_ctx.return_value.__exit__ = MagicMock(
            return_value=False,
        )

        mock_sub = MagicMock()
        mock_sub.to_dict.return_value = {
            "id": 1,
            "plugin_id": "github",
            "event_type": "push",
            "is_active": True,
        }
        mock_list.return_value = [mock_sub]

        r = client.get("/v1/plugins/github/webhooks/config")
        assert r.status_code == 200
        assert len(r.json()["subscriptions"]) == 1

        app.dependency_overrides.pop(get_current_user, None)


class TestCreateWebhookConfig:
    @patch(_PERM_PATCH, return_value=True)
    @patch(_MEMBER_PATCH, return_value=MagicMock(is_active=True, role="owner"))
    @patch("api.v1.routes.plugins._get_plugin_or_404")
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("database.repositories.document_repo.WebhookSubscriptionRepository.create")
    def test_create_success(self, mock_create, mock_db_ctx, mock_get_plugin, _m, _p):
        app.dependency_overrides[get_current_user] = _override_user

        mock_get_plugin.return_value = MagicMock()
        mock_session = MagicMock()
        mock_db_ctx.return_value.__enter__ = MagicMock(
            return_value=mock_session,
        )
        mock_db_ctx.return_value.__exit__ = MagicMock(
            return_value=False,
        )

        mock_sub = MagicMock()
        mock_sub.to_dict.return_value = {
            "id": 1,
            "plugin_id": "github",
            "event_type": "push",
            "target_url": "https://example.com/hook",
            "is_active": True,
        }
        mock_create.return_value = mock_sub

        r = client.post(
            "/v1/plugins/github/webhooks/config",
            json={
                "event_type": "push",
                "target_url": "https://example.com/hook",
                "is_active": True,
            },
        )
        assert r.status_code == 201
        assert r.json()["event_type"] == "push"

        app.dependency_overrides.pop(get_current_user, None)


class TestDeleteWebhookConfig:
    @patch(_PERM_PATCH, return_value=True)
    @patch(_MEMBER_PATCH, return_value=MagicMock(is_active=True, role="owner"))
    @patch("api.v1.routes.plugins._get_plugin_or_404")
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("database.repositories.document_repo.WebhookSubscriptionRepository.get_subscription")
    def test_delete_not_found(self, mock_get_sub, mock_db_ctx, mock_get_plugin, _m, _p):
        app.dependency_overrides[get_current_user] = _override_user

        mock_get_plugin.return_value = MagicMock()
        mock_session = MagicMock()
        mock_db_ctx.return_value.__enter__ = MagicMock(
            return_value=mock_session,
        )
        mock_db_ctx.return_value.__exit__ = MagicMock(
            return_value=False,
        )
        mock_get_sub.return_value = None

        r = client.delete(
            "/v1/plugins/github/webhooks/config/99",
        )
        assert r.status_code == 404

        app.dependency_overrides.pop(get_current_user, None)

    @patch(_PERM_PATCH, return_value=True)
    @patch(_MEMBER_PATCH, return_value=MagicMock(is_active=True, role="owner"))
    @patch("api.v1.routes.plugins._get_plugin_or_404")
    @patch("api.v1.routes.plugins.get_db_session")
    @patch("database.repositories.document_repo.WebhookSubscriptionRepository.get_subscription")
    @patch("database.repositories.document_repo.WebhookSubscriptionRepository.delete")
    def test_delete_success(self, mock_delete, mock_get_sub, mock_db_ctx, mock_get_plugin, _m, _p):
        app.dependency_overrides[get_current_user] = _override_user

        mock_get_plugin.return_value = MagicMock()
        mock_session = MagicMock()
        mock_db_ctx.return_value.__enter__ = MagicMock(
            return_value=mock_session,
        )
        mock_db_ctx.return_value.__exit__ = MagicMock(
            return_value=False,
        )

        mock_sub = MagicMock()
        mock_get_sub.return_value = mock_sub

        r = client.delete(
            "/v1/plugins/github/webhooks/config/1",
        )
        assert r.status_code == 204

        app.dependency_overrides.pop(get_current_user, None)
