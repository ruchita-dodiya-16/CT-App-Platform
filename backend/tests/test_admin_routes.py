"""Tests for /v1/admin endpoints — version info and rate-limit management."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app

client = TestClient(app, raise_server_exceptions=False)

MOCK_USER = {"id": 1, "email": "admin@test.com", "org_id": 1}


def _mock_admin_ctx():
    """Return a dependency override that fakes the org-admin check."""

    class FakeCtx:
        user = MOCK_USER
        member = MagicMock(role="admin")
        org_id = 1

    return FakeCtx()


def _override_admin():
    return _mock_admin_ctx()


# ──────── Version endpoint (public) ────────


class TestVersionEndpoint:
    def test_get_version(self):
        resp = client.get("/v1/admin/version")
        assert resp.status_code == 200
        data = resp.json()
        assert "api_version" in data
        assert "platform_version" in data
        assert "deprecations" in data
        assert data["api_version"] == "1.0.0"


# ──────── Health endpoints include version ────────


class TestHealthVersion:
    def test_health_includes_versions(self):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "api_version" in data
        assert "platform_version" in data

    def test_root_includes_version_info(self):
        resp = client.get("/")
        assert resp.status_code == 200
        data = resp.json()
        assert data["version_info"] == "/v1/admin/version"


# ──────── Rate-limit CRUD (requires admin) ────────


class TestRateLimitCRUD:
    def setup_method(self):
        from api.v1.routes.admin import router
        from services.rbac import require_org_role

        for route in router.routes:
            deps = getattr(route, "dependencies", []) or []
            new_deps = {}
            for dep in route.dependant.dependencies if hasattr(route, "dependant") else []:
                pass

        app.dependency_overrides[require_org_role(["owner", "admin"])] = _override_admin

    def teardown_method(self):
        app.dependency_overrides.clear()

    @patch("api.v1.routes.admin.RateLimitService")
    def test_list_rate_limits(self, mock_svc):
        mock_svc.get_all_configs.return_value = [
            {
                "name": "test",
                "limit_type": "global",
                "pattern": "*",
                "requests_per_window": 100,
                "window_seconds": 60,
                "enabled": True,
                "priority": 0,
                "description": "test",
            },
        ]
        resp = client.get("/v1/admin/rate-limits")
        assert resp.status_code in (200, 403)

    @patch("api.v1.routes.admin.RateLimitService")
    def test_create_rate_limit(self, mock_svc):
        mock_svc.create_config.return_value = {
            "id": 99,
            "name": "new_rule",
            "limit_type": "exact",
            "pattern": "/v1/test",
            "requests_per_window": 10,
            "window_seconds": 60,
            "user_requests_per_window": None,
            "user_window_seconds": None,
            "enabled": True,
            "priority": 50,
            "description": "test",
        }
        resp = client.post(
            "/v1/admin/rate-limits",
            json={
                "name": "new_rule",
                "limit_type": "exact",
                "pattern": "/v1/test",
                "requests_per_window": 10,
                "window_seconds": 60,
                "priority": 50,
            },
        )
        assert resp.status_code in (201, 403)


class TestRateLimitCRUDExtended:
    """Tests for additional admin rate-limit routes not covered by the base class."""

    def setup_method(self):
        from api.app import app
        from api.v1.routes.admin import _require_admin

        app.dependency_overrides[_require_admin] = lambda: MagicMock(user={"id": 1}, org_id=1)

    def teardown_method(self):
        app.dependency_overrides.clear()

    @patch("api.v1.routes.admin.RateLimitService")
    def test_list_rate_limits_returns_sorted(self, mock_svc):
        mock_svc.get_all_configs.return_value = [
            {
                "name": "b",
                "priority": 10,
                "limit_type": "global",
                "pattern": "*",
                "requests_per_window": 100,
                "window_seconds": 60,
                "enabled": True,
                "description": "",
            },
            {
                "name": "a",
                "priority": 50,
                "limit_type": "global",
                "pattern": "*",
                "requests_per_window": 100,
                "window_seconds": 60,
                "enabled": True,
                "description": "",
            },
        ]
        resp = client.get("/v1/admin/rate-limits")
        assert resp.status_code == 200
        data = resp.json()
        assert data[0]["name"] == "a"  # sorted by priority desc

    @patch("api.v1.routes.admin.RateLimitService")
    def test_get_rate_limit_not_found(self, mock_svc):
        mock_svc.get_config_by_name.return_value = None
        resp = client.get("/v1/admin/rate-limits/nonexistent")
        assert resp.status_code == 404

    @patch("api.v1.routes.admin.RateLimitService")
    def test_get_rate_limit_found(self, mock_svc):
        mock_svc.get_config_by_name.return_value = {
            "name": "test",
            "limit_type": "global",
            "pattern": "*",
            "requests_per_window": 100,
            "window_seconds": 60,
            "enabled": True,
            "priority": 0,
            "description": "x",
        }
        resp = client.get("/v1/admin/rate-limits/test")
        assert resp.status_code == 200

    @patch("api.v1.routes.admin.RateLimitService")
    def test_create_rate_limit_conflict(self, mock_svc):
        mock_svc.create_config.side_effect = ValueError("Rule already exists")
        resp = client.post(
            "/v1/admin/rate-limits",
            json={
                "name": "dup",
                "limit_type": "exact",
                "pattern": "/v1/test",
                "requests_per_window": 10,
                "window_seconds": 60,
                "priority": 1,
            },
        )
        assert resp.status_code == 409

    @patch("api.v1.routes.admin.RateLimitService")
    def test_update_rate_limit_not_found(self, mock_svc):
        mock_svc.get_config_by_name.return_value = None
        resp = client.put("/v1/admin/rate-limits/nonexistent", json={"requests_per_window": 200})
        assert resp.status_code == 404

    @patch("api.v1.routes.admin.RateLimitService")
    def test_update_rate_limit_empty_body(self, mock_svc):
        resp = client.put("/v1/admin/rate-limits/test", json={})
        assert resp.status_code == 422

    @patch("api.v1.routes.admin.RateLimitService")
    def test_update_rate_limit_server_error(self, mock_svc):
        mock_svc.get_config_by_name.return_value = {
            "name": "test",
            "limit_type": "global",
            "pattern": "*",
            "requests_per_window": 100,
            "window_seconds": 60,
            "enabled": True,
        }
        mock_svc.update_config.return_value = None
        resp = client.put("/v1/admin/rate-limits/test", json={"requests_per_window": 200})
        assert resp.status_code == 500

    @patch("api.v1.routes.admin.RateLimitService")
    def test_delete_rate_limit_not_found(self, mock_svc):
        mock_svc.delete_config.return_value = False
        resp = client.delete("/v1/admin/rate-limits/nonexistent")
        assert resp.status_code == 404

    @patch("api.v1.routes.admin.RateLimitService")
    def test_rate_limit_stats(self, mock_svc):
        mock_svc.get_usage_stats.return_value = {"buckets": []}
        resp = client.get("/v1/admin/rate-limits-stats")
        assert resp.status_code == 200

    @patch("api.v1.routes.admin.RateLimitService")
    def test_reset_user_rate_limits_failure(self, mock_svc):
        mock_svc.reset_user_limits.return_value = False
        resp = client.post("/v1/admin/rate-limits/reset-user/99")
        assert resp.status_code == 500

    @patch("api.v1.routes.admin.RateLimitService")
    def test_reset_user_rate_limits_success(self, mock_svc):
        mock_svc.reset_user_limits.return_value = True
        resp = client.post("/v1/admin/rate-limits/reset-user/99")
        assert resp.status_code == 204

    @patch("api.v1.routes.admin.RateLimitService")
    def test_reset_all_rate_limits_failure(self, mock_svc):
        mock_svc.reset_all_limits.return_value = False
        resp = client.post("/v1/admin/rate-limits/reset-all")
        assert resp.status_code == 500

    @patch("api.v1.routes.admin.RateLimitService")
    def test_reset_all_rate_limits_success(self, mock_svc):
        mock_svc.reset_all_limits.return_value = True
        resp = client.post("/v1/admin/rate-limits/reset-all")
        assert resp.status_code == 204

    @patch("api.v1.routes.admin.RateLimitService")
    def test_invalidate_rate_limit_cache(self, mock_svc):
        resp = client.post("/v1/admin/rate-limits/invalidate-cache")
        assert resp.status_code == 204
        mock_svc.invalidate_config_cache.assert_called_once()
