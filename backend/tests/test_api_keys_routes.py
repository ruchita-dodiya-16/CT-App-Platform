"""Tests for API Key management routes."""

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

MOCK_USER = {
    "id": 1,
    "email": "test@example.com",
    "org_id": 1,
    "user_name": "tester",
    "roles": [],
    "is_active": True,
}

client = TestClient(app, raise_server_exceptions=False)


def setup_auth():
    app.dependency_overrides[get_current_user] = lambda: MOCK_USER


def teardown_auth():
    app.dependency_overrides.pop(get_current_user, None)


class TestGetScopes:
    def test_returns_scopes(self):
        setup_auth()
        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True
        try:
            with (
                patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    return_value=MagicMock(is_active=True, role="owner"),
                ),
                patch(
                    "services.organization_service.OrganizationService.check_permission",
                    return_value=True,
                ),
            ):
                resp = client.get("/api/api-keys/scopes")
                assert resp.status_code == 200
                data = resp.json()
                assert "scopes" in data
                assert "full" in data["scopes"]
        finally:
            teardown_auth()


class TestListKeys:
    def test_list_empty(self):
        setup_auth()
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True
        try:
            with (
                patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    return_value=MagicMock(is_active=True, role="owner"),
                ),
                patch(
                    "services.organization_service.OrganizationService.check_permission",
                    return_value=True,
                ),
                patch(
                    "api.v1.routes.api_keys.get_db_session",
                ) as mock_sess,
            ):
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(return_value=mock_db)
                ctx.__exit__ = MagicMock(return_value=False)
                mock_sess.return_value = ctx
                resp = client.get("/api/api-keys")
                assert resp.status_code == 200
                data = resp.json()
                assert data["count"] == 0
                assert data["keys"] == []
        finally:
            teardown_auth()


class TestCreateKey:
    def test_create_with_valid_scope(self):
        setup_auth()
        mock_db = MagicMock()
        mock_db.add = MagicMock()
        mock_db.commit = MagicMock()
        mock_db.refresh = MagicMock(
            side_effect=lambda t: setattr(t, "id", 1),
        )
        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True
        try:
            with (
                patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    return_value=MagicMock(is_active=True, role="owner"),
                ),
                patch(
                    "services.organization_service.OrganizationService.check_permission",
                    return_value=True,
                ),
                patch(
                    "api.v1.routes.api_keys.get_db_session",
                ) as mock_sess,
            ):
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(return_value=mock_db)
                ctx.__exit__ = MagicMock(return_value=False)
                mock_sess.return_value = ctx
                resp = client.post(
                    "/api/api-keys",
                    json={"name": "ci-key", "scopes": ["full"]},
                )
                assert resp.status_code == 201
                data = resp.json()
                assert "token" in data
                assert data["token"].startswith("ct_sk_")
        finally:
            teardown_auth()

    def test_create_invalid_scope_rejected(self):
        setup_auth()
        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True
        try:
            with (
                patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    return_value=MagicMock(is_active=True, role="owner"),
                ),
                patch(
                    "services.organization_service.OrganizationService.check_permission",
                    return_value=True,
                ),
            ):
                resp = client.post(
                    "/api/api-keys",
                    json={
                        "name": "bad",
                        "scopes": ["nonexistent_scope"],
                    },
                )
                assert resp.status_code == 400
        finally:
            teardown_auth()


class TestRevokeKey:
    def test_revoke_existing(self):
        setup_auth()
        mock_key = MagicMock()
        mock_key.id = 1
        mock_key.org_id = 1
        mock_key.is_active = True

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_key
        mock_db.commit = MagicMock()
        mock_settings = MagicMock()
        mock_settings.FEATURE_API_KEYS = True
        try:
            with (
                patch("api.v1.routes.api_keys.get_settings", return_value=mock_settings),
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    return_value=MagicMock(is_active=True, role="owner"),
                ),
                patch(
                    "services.organization_service.OrganizationService.check_permission",
                    return_value=True,
                ),
                patch(
                    "api.v1.routes.api_keys.get_db_session",
                ) as mock_sess,
            ):
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(return_value=mock_db)
                ctx.__exit__ = MagicMock(return_value=False)
                mock_sess.return_value = ctx
                resp = client.delete("/api/api-keys/1")
                assert resp.status_code == 204
        finally:
            teardown_auth()

    def test_revoke_nonexistent_404(self):
        setup_auth()
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None
        try:
            with (
                patch(
                    "services.organization_service.OrganizationService.get_member",
                    return_value=MagicMock(is_active=True, role="owner"),
                ),
                patch(
                    "services.organization_service.OrganizationService.check_permission",
                    return_value=True,
                ),
                patch(
                    "api.v1.routes.api_keys.get_db_session",
                ) as mock_sess,
            ):
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(return_value=mock_db)
                ctx.__exit__ = MagicMock(return_value=False)
                mock_sess.return_value = ctx
                resp = client.delete("/api/api-keys/999")
                assert resp.status_code == 404
        finally:
            teardown_auth()
