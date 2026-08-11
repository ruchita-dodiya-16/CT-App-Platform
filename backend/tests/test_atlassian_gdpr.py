"""Tests for the Atlassian GDPR / Personal Data Reporting compliance endpoints.

Covers:
  - GET  /v1/atlassian/personal-data-report (inbound from Atlassian, JWT-verified)
  - DELETE /v1/atlassian/personal-data-report (inbound, JWT-verified)
  - GET  /v1/atlassian/gdpr/personal-data/{account_id} (admin, our JWT)
  - DELETE /v1/atlassian/gdpr/personal-data/{account_id} (admin, our JWT)
  - POST /v1/atlassian/gdpr/run-report (outbound Atlassian API trigger, admin)
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException

from api.v1.routes.atlassian_gdpr import (
    _anonymize_rows,
    _build_report_entries,
    _find_connections_for_account,
    _verify_atlassian_jwt,
)

# ── Constants for tests ────────────────────────────────────────────────────────

CLIENT_ID = "test-atlassian-client-id"
CLIENT_SECRET = "test-atlassian-client-secret"
TEST_ACCOUNT_ID = "5b10a2844c20165700ede21g"


# ── Helpers ────────────────────────────────────────────────────────────────────


def _make_atlassian_jwt(
    account_id: str = TEST_ACCOUNT_ID,
    *,
    secret: str = CLIENT_SECRET,
    iss: str = CLIENT_ID,
    exp_offset: int = 3600,
) -> str:
    """Build a signed JWT as Atlassian would send it."""
    now = int(time.time())
    payload = {
        "iss": iss,
        "sub": account_id,
        "iat": now,
        "exp": now + exp_offset,
        "aud": "https://api.example.com",
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def _make_plugin_row(
    *,
    org_id: int = 1,
    plugin_id: str = "jira",
    account_id: str = TEST_ACCOUNT_ID,
    display_name: str = "Test User",
    email: str = "test@atlassian.net",
    access_token: str = "tok_abc",
    refresh_token: str = "ref_xyz",
    status: str = "connected",
    deployment_type: str = "cloud",
) -> MagicMock:
    row = MagicMock()
    row.org_id = org_id
    row.plugin_id = plugin_id
    row.status = status
    row.access_token = access_token
    row.refresh_token = refresh_token
    row.integration_identifier = "Acme Corp"
    row.connected_at = datetime(2024, 1, 15, 10, 0, 0)
    row.created_at = datetime(2024, 1, 15, 10, 0, 0)
    row.provider_data = {
        "deployment_type": deployment_type,
        "cloud_id": "cloud-abc",
        "site_name": "Acme Corp",
        "site_url": "https://acme.atlassian.net",
        "webhook_ids": ["123"],
        "connected_user": {
            "account_id": account_id,
            "display_name": display_name,
            "email": email,
        },
    }
    return row


def _mock_settings(monkeypatch=None):
    settings = MagicMock()
    settings.JIRA_CLIENT_ID = CLIENT_ID
    settings.JIRA_CLIENT_SECRET = CLIENT_SECRET
    return settings


# ── JWT verification unit tests ────────────────────────────────────────────────


class TestVerifyAtlassianJwt:
    def test_valid_jwt_returns_payload(self):
        token = _make_atlassian_jwt()
        with patch(
            "api.v1.routes.atlassian_gdpr.get_settings",
            return_value=_mock_settings(),
        ):
            payload = _verify_atlassian_jwt(token)

        assert payload["sub"] == TEST_ACCOUNT_ID
        assert payload["iss"] == CLIENT_ID

    def test_expired_jwt_raises_401(self):
        token = _make_atlassian_jwt(exp_offset=-10)  # already expired
        with patch(
            "api.v1.routes.atlassian_gdpr.get_settings",
            return_value=_mock_settings(),
        ):
            with pytest.raises(HTTPException) as exc_info:
                _verify_atlassian_jwt(token)
        assert exc_info.value.status_code == 401
        assert "expired" in exc_info.value.detail.lower()

    def test_invalid_signature_raises_401(self):
        token = _make_atlassian_jwt(secret="wrong-secret")
        with patch(
            "api.v1.routes.atlassian_gdpr.get_settings",
            return_value=_mock_settings(),
        ):
            with pytest.raises(HTTPException) as exc_info:
                _verify_atlassian_jwt(token)
        assert exc_info.value.status_code == 401

    def test_wrong_issuer_raises_401(self):
        token = _make_atlassian_jwt(iss="wrong-client-id")
        with patch(
            "api.v1.routes.atlassian_gdpr.get_settings",
            return_value=_mock_settings(),
        ):
            with pytest.raises(HTTPException) as exc_info:
                _verify_atlassian_jwt(token)
        assert exc_info.value.status_code == 401
        assert "issuer mismatch" in exc_info.value.detail

    def test_missing_secret_raises_500(self):
        token = _make_atlassian_jwt()
        settings = _mock_settings()
        settings.JIRA_CLIENT_SECRET = ""
        with patch(
            "api.v1.routes.atlassian_gdpr.get_settings",
            return_value=settings,
        ):
            with pytest.raises(HTTPException) as exc_info:
                _verify_atlassian_jwt(token)
        assert exc_info.value.status_code == 500


# ── DB helper unit tests ───────────────────────────────────────────────────────


class TestFindConnectionsForAccount:
    def test_finds_matching_row(self):
        row = _make_plugin_row(account_id=TEST_ACCOUNT_ID)
        other_row = _make_plugin_row(account_id="different-account-id", plugin_id="confluence")

        session = MagicMock()
        session.scalars.return_value.all.return_value = [row, other_row]

        results = _find_connections_for_account(session, TEST_ACCOUNT_ID)

        assert len(results) == 1
        assert results[0] is row

    def test_returns_empty_when_no_match(self):
        row = _make_plugin_row(account_id="other-account")
        session = MagicMock()
        session.scalars.return_value.all.return_value = [row]

        results = _find_connections_for_account(session, TEST_ACCOUNT_ID)
        assert results == []

    def test_returns_multiple_matching_rows(self):
        jira_row = _make_plugin_row(account_id=TEST_ACCOUNT_ID, plugin_id="jira")
        confluence_row = _make_plugin_row(account_id=TEST_ACCOUNT_ID, plugin_id="confluence", org_id=2)
        session = MagicMock()
        session.scalars.return_value.all.return_value = [jira_row, confluence_row]

        results = _find_connections_for_account(session, TEST_ACCOUNT_ID)
        assert len(results) == 2


class TestBuildReportEntries:
    def test_builds_entry_with_all_fields(self):
        row = _make_plugin_row()
        entries = _build_report_entries([row], TEST_ACCOUNT_ID)

        assert len(entries) == 1
        entry = entries[0]

        assert entry["entityType"] == "Jira OAuth Connection"
        assert entry["entityId"] == "org_1_jira_cloud"
        assert entry["metadata"]["plugin"] == "jira"
        assert entry["metadata"]["org_id"] == 1

        data_types = {pd["dataType"] for pd in entry["personalData"]}
        assert "accountId" in data_types
        assert "displayName" in data_types
        assert "email" in data_types
        assert "accessToken" in data_types
        assert "refreshToken" in data_types

    def test_redacts_tokens(self):
        row = _make_plugin_row()
        entries = _build_report_entries([row], TEST_ACCOUNT_ID)
        token_entries = [pd for pd in entries[0]["personalData"] if pd["dataType"] in ("accessToken", "refreshToken")]
        for te in token_entries:
            assert "REDACTED" in te["value"]
            assert "tok_abc" not in te["value"]

    def test_empty_rows_returns_empty_entries(self):
        assert _build_report_entries([], TEST_ACCOUNT_ID) == []

    def test_no_token_if_none(self):
        row = _make_plugin_row(access_token=None, refresh_token=None)
        row.access_token = None
        row.refresh_token = None
        entries = _build_report_entries([row], TEST_ACCOUNT_ID)
        data_types = {pd["dataType"] for pd in entries[0]["personalData"]}
        assert "accessToken" not in data_types
        assert "refreshToken" not in data_types


class TestAnonymizeRows:
    def test_clears_personal_data(self):
        row = _make_plugin_row()
        session = MagicMock()

        count = _anonymize_rows(session, [row])

        assert count == 1
        assert row.access_token is None
        assert row.refresh_token is None
        connected_user = row.provider_data["connected_user"]
        assert connected_user["account_id"] == "[ANONYMIZED]"
        assert connected_user["display_name"] == "[ANONYMIZED]"
        assert connected_user["email"] == "[ANONYMIZED]"
        assert "anonymized_at" in connected_user
        session.flush.assert_called_once()

    def test_returns_zero_for_empty_list(self):
        session = MagicMock()
        count = _anonymize_rows(session, [])
        assert count == 0
        session.flush.assert_not_called()

    def test_anonymizes_multiple_rows(self):
        rows = [_make_plugin_row(org_id=i) for i in range(3)]
        session = MagicMock()
        count = _anonymize_rows(session, rows)
        assert count == 3


# ── Endpoint integration-style tests (via mocked DB + settings) ───────────────


class TestPersonalDataReportEndpoint:
    """Test the GET /v1/atlassian/personal-data-report endpoint logic."""

    @pytest.mark.asyncio
    async def test_valid_jwt_with_data_returns_report(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        token = _make_atlassian_jwt()
        row = _make_plugin_row()

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.scalars.return_value.all.return_value = [row]

        with (
            patch("api.v1.routes.atlassian_gdpr.get_settings", return_value=_mock_settings()),
            patch("api.v1.routes.atlassian_gdpr.get_db_session", return_value=mock_session),
        ):
            resp = client.get(
                "/v1/atlassian/personal-data-report",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["type"] == "personal-data-report"
        assert len(body["report"]) == 1
        assert body["report"][0]["entityType"] == "Jira OAuth Connection"

    @pytest.mark.asyncio
    async def test_expired_jwt_returns_401(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        token = _make_atlassian_jwt(exp_offset=-60)

        with patch("api.v1.routes.atlassian_gdpr.get_settings", return_value=_mock_settings()):
            resp = client.get(
                "/v1/atlassian/personal-data-report",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_invalid_signature_returns_401(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        token = _make_atlassian_jwt(secret="totally-wrong-secret")

        with patch("api.v1.routes.atlassian_gdpr.get_settings", return_value=_mock_settings()):
            resp = client.get(
                "/v1/atlassian/personal-data-report",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_unknown_account_returns_empty_report(self):
        """Atlassian requires 200 even when no data is found for an account."""
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        token = _make_atlassian_jwt(account_id="5be24ad8b1653240376955d2")  # test active accountId

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.scalars.return_value.all.return_value = []  # no data stored

        with (
            patch("api.v1.routes.atlassian_gdpr.get_settings", return_value=_mock_settings()),
            patch("api.v1.routes.atlassian_gdpr.get_db_session", return_value=mock_session),
        ):
            resp = client.get(
                "/v1/atlassian/personal-data-report",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["type"] == "personal-data-report"
        assert body["report"] == []

    @pytest.mark.asyncio
    async def test_missing_auth_header_returns_401(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        resp = client.get("/v1/atlassian/personal-data-report")
        assert resp.status_code == 401


class TestDeletePersonalDataEndpoint:
    """Test the DELETE /v1/atlassian/personal-data-report endpoint."""

    @pytest.mark.asyncio
    async def test_valid_jwt_anonymizes_data(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        token = _make_atlassian_jwt()
        row = _make_plugin_row()

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.scalars.return_value.all.return_value = [row]

        with (
            patch("api.v1.routes.atlassian_gdpr.get_settings", return_value=_mock_settings()),
            patch("api.v1.routes.atlassian_gdpr.get_db_session", return_value=mock_session),
        ):
            resp = client.delete(
                "/v1/atlassian/personal-data-report",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "deleted"
        assert body["account_id"] == TEST_ACCOUNT_ID
        assert body["connections_anonymized"] == 1

        # Verify anonymization actually happened
        assert row.access_token is None
        assert row.refresh_token is None
        assert row.provider_data["connected_user"]["account_id"] == "[ANONYMIZED]"

    @pytest.mark.asyncio
    async def test_expired_jwt_returns_401(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        token = _make_atlassian_jwt(exp_offset=-10)

        with patch("api.v1.routes.atlassian_gdpr.get_settings", return_value=_mock_settings()):
            resp = client.delete(
                "/v1/atlassian/personal-data-report",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 401

    @pytest.mark.asyncio
    async def test_no_data_returns_zero_count(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from api.v1.routes.atlassian_gdpr import router

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)

        token = _make_atlassian_jwt()
        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.scalars.return_value.all.return_value = []

        with (
            patch("api.v1.routes.atlassian_gdpr.get_settings", return_value=_mock_settings()),
            patch("api.v1.routes.atlassian_gdpr.get_db_session", return_value=mock_session),
        ):
            resp = client.delete(
                "/v1/atlassian/personal-data-report",
                headers={"Authorization": f"Bearer {token}"},
            )

        assert resp.status_code == 200
        assert resp.json()["connections_anonymized"] == 0


class TestRunReportEndpoint:
    """Test the POST /v1/atlassian/gdpr/run-report endpoint."""

    def _make_app_with_user(self, mock_user: dict):
        """Build a FastAPI test app with get_current_user overridden."""
        from fastapi import FastAPI

        from api.v1.routes.atlassian_gdpr import router
        from services.rbac import get_current_user

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_current_user] = lambda: mock_user
        return app

    @pytest.mark.asyncio
    async def test_no_accounts_returns_empty(self):
        from fastapi.testclient import TestClient

        mock_user = {"id": 1, "email": "admin@example.com"}
        app = self._make_app_with_user(mock_user)
        client = TestClient(app)

        mock_session = MagicMock()
        mock_session.__enter__ = MagicMock(return_value=mock_session)
        mock_session.__exit__ = MagicMock(return_value=False)
        mock_session.scalars.return_value.all.return_value = []

        with patch("api.v1.routes.atlassian_gdpr.get_db_session", return_value=mock_session):
            resp = client.post(
                "/v1/atlassian/gdpr/run-report",
                json={"access_token": "admin-token"},
                headers={"Authorization": "Bearer platform-jwt"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["accounts_reported"] == 0
        assert body["actions"] == []

    @pytest.mark.asyncio
    async def test_erases_closed_accounts(self):
        from fastapi.testclient import TestClient

        mock_user = {"id": 1}
        app = self._make_app_with_user(mock_user)
        client = TestClient(app)

        row = _make_plugin_row()

        # Session for the initial collection query
        session1 = MagicMock()
        session1.__enter__ = MagicMock(return_value=session1)
        session1.__exit__ = MagicMock(return_value=False)
        session1.scalars.return_value.all.return_value = [row]

        # Session for the erasure step
        session2 = MagicMock()
        session2.__enter__ = MagicMock(return_value=session2)
        session2.__exit__ = MagicMock(return_value=False)
        session2.scalars.return_value.all.return_value = [row]

        sessions = [session1, session2]

        atlassian_resp = MagicMock()
        atlassian_resp.status_code = 200
        atlassian_resp.json.return_value = {"accounts": [{"accountId": TEST_ACCOUNT_ID, "status": "closed"}]}
        atlassian_resp.raise_for_status = MagicMock()

        mock_http_client = AsyncMock()
        mock_http_client.post = AsyncMock(return_value=atlassian_resp)
        mock_http_client.__aenter__ = AsyncMock(return_value=mock_http_client)
        mock_http_client.__aexit__ = AsyncMock(return_value=False)

        session_iter = iter(sessions)

        with (
            patch(
                "api.v1.routes.atlassian_gdpr.get_db_session",
                side_effect=lambda: next(session_iter),
            ),
            patch("api.v1.routes.atlassian_gdpr.httpx.AsyncClient", return_value=mock_http_client),
        ):
            resp = client.post(
                "/v1/atlassian/gdpr/run-report",
                json={"access_token": "owner-token"},
                headers={"Authorization": "Bearer platform-jwt"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["accounts_reported"] == 1
        assert body["erased_connections"] == 1
        assert any(a["status"] == "closed" for a in body["actions"])
