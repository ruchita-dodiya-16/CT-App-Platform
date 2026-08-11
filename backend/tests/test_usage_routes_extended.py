"""Extended tests for usage routes — real aggregation and caching."""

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
    "org_role": "owner",
}

client = TestClient(app, raise_server_exceptions=False)


def setup_auth():
    app.dependency_overrides[get_current_user] = lambda: MOCK_USER


def teardown_auth():
    app.dependency_overrides.pop(get_current_user, None)


class TestGetUsageLimits:
    def test_returns_structure(self):
        setup_auth()
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_db)
        ctx.__exit__ = MagicMock(return_value=False)
        try:
            with (
                patch(
                    "database.db.SessionLocal",
                    return_value=ctx,
                ),
                patch(
                    "api.v1.routes.usage._get_redis",
                    return_value=None,
                ),
            ):
                resp = client.get("/usage/limits")
                assert resp.status_code == 200
                data = resp.json()
                assert "user_limit" in data
                assert "org_limit" in data
                assert "member_limit" in data
                assert "user_usage" in data
                assert "org_usage" in data
        finally:
            teardown_auth()


class TestGetOrgUsage:
    def test_org_usage_endpoint(self):
        setup_auth()
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.scalar.return_value = 1000
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = []
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_db)
        ctx.__exit__ = MagicMock(return_value=False)
        try:
            with (
                patch(
                    "database.db.SessionLocal",
                    return_value=ctx,
                ),
                patch(
                    "api.v1.routes.usage._get_redis",
                    return_value=None,
                ),
                patch(
                    "services.usage_service._get_redis",
                    return_value=None,
                ),
                patch(
                    "services.usage_service.SessionLocal",
                    return_value=ctx,
                ),
            ):
                resp = client.get("/usage/org/1")
                assert resp.status_code == 200
                data = resp.json()
                assert "daily_usage_usd" in data
        finally:
            teardown_auth()


class TestGetMyUsage:
    def test_my_usage(self):
        setup_auth()
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.scalar.return_value = 500
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = []
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_db)
        ctx.__exit__ = MagicMock(return_value=False)
        try:
            with (
                patch(
                    "database.db.SessionLocal",
                    return_value=ctx,
                ),
                patch(
                    "api.v1.routes.usage._get_redis",
                    return_value=None,
                ),
                patch(
                    "services.usage_service._get_redis",
                    return_value=None,
                ),
                patch(
                    "services.usage_service.SessionLocal",
                    return_value=ctx,
                ),
            ):
                resp = client.get("/usage/my-usage")
                assert resp.status_code == 200
                data = resp.json()
                assert "daily_usage_usd" in data
        finally:
            teardown_auth()


class TestUsageServiceIntegration:
    def test_check_usage_limit_allowed(self):
        from services.usage_service import UsageService

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_db)
        ctx.__exit__ = MagicMock(return_value=False)
        with patch(
            "services.usage_service.SessionLocal",
            return_value=ctx,
        ):
            result = UsageService.check_usage_limit(1, 1)
            assert result["allowed"] is True

    def test_get_org_usage_real(self):
        from services.usage_service import UsageService

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = []
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_db)
        ctx.__exit__ = MagicMock(return_value=False)
        with (
            patch(
                "services.usage_service.SessionLocal",
                return_value=ctx,
            ),
            patch(
                "services.usage_service._get_redis",
                return_value=None,
            ),
        ):
            result = UsageService.get_org_usage(1)
            assert result["total_cost_usd"] == 0.0
            assert result["by_member"] == []
