"""Tests for usage limits API endpoints."""

import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app


def _mock_user(user_id=1, org_id=10):
    return {
        "id": user_id,
        "email": "u@example.com",
        "user_name": "Test",
        "is_active": True,
        "org_id": org_id,
        "org_role": "owner",
    }


class TestUsageLimitsRoute(unittest.TestCase):
    """GET /usage/limits"""

    def setUp(self):
        self.client = TestClient(app, raise_server_exceptions=False)
        from services.rbac import get_current_user

        app.dependency_overrides[get_current_user] = lambda: _mock_user()

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_returns_structure_no_subs(self):
        """When no subscriptions exist, limits are null, usage is zero."""
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_db)
        ctx.__exit__ = MagicMock(return_value=False)

        zero_usage = {
            "monthly_usage_usd": 0.0,
            "daily_usage_usd": 0.0,
            "monthly_tokens": 0,
            "daily_tokens": 0,
        }

        with (
            patch(
                "database.db.SessionLocal",
                return_value=ctx,
            ),
            patch(
                "api.v1.routes.usage._aggregate_usage",
                return_value=zero_usage,
            ),
        ):
            resp = self.client.get(
                "/usage/limits",
                headers={"Authorization": "Bearer fake"},
            )

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("user_limit", data)
        self.assertIn("org_limit", data)
        self.assertIn("member_limit", data)
        self.assertIn("user_usage", data)
        self.assertIn("org_usage", data)
        self.assertIsNone(data["user_limit"])
        self.assertIsNone(data["org_limit"])
        self.assertIsNone(data["member_limit"])
        self.assertEqual(
            data["user_usage"]["monthly_usage_usd"],
            0.0,
        )
        self.assertEqual(
            data["org_usage"]["monthly_usage_usd"],
            0.0,
        )

    def test_unauthenticated_returns_401(self):
        app.dependency_overrides.clear()
        resp = self.client.get("/usage/limits")
        self.assertIn(resp.status_code, (401, 403))


if __name__ == "__main__":
    unittest.main()
