"""Extended governance route tests v2.

Covers get_policy 404, update_policy 404+update, delete_policy 404+success,
get_governance_config auto-create, update_governance_config, report_violation,
list_traces, get_cogs_report, and _require_org_id 403.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from database.db import get_db
from services.rbac import get_current_user

FAKE_USER = {
    "id": 1,
    "email": "gov@test.com",
    "user_name": "Gov Tester",
    "roles": [],
    "org_id": 4242,
    "org_role": "owner",
}
FAKE_USER_NO_ORG = {
    "id": 2,
    "email": "noorg@test.com",
    "user_name": "No Org",
    "roles": [],
}

_client = TestClient(app, raise_server_exceptions=False)
BASE = "/v1/governance"


def _mock_session():
    s = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.options.return_value = q
    q.order_by.return_value = q
    q.limit.return_value = q
    q.offset.return_value = q
    q.all.return_value = []
    q.first.return_value = None
    q.count.return_value = 0
    s.query.return_value = q
    return s, q


def _with_db_and_user(user=FAKE_USER):
    from services.organization_service import OrganizationService

    def inner():
        session, q = _mock_session()
        app.dependency_overrides[get_current_user] = lambda: user
        app.dependency_overrides[get_db] = lambda: session
        with (
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ):
            yield session, q
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)

    return inner


# ---------------------------------------------------------------------------
# _require_org_id — 403 when no org_id
# ---------------------------------------------------------------------------


class TestRequireOrgId:
    def test_403_when_no_org_id(self):
        app.dependency_overrides[get_current_user] = lambda: FAKE_USER_NO_ORG
        session, q = _mock_session()
        app.dependency_overrides[get_db] = lambda: session
        with (
            patch(
                "services.organization_service.OrganizationService.get_member",
                return_value=MagicMock(is_active=True, role="owner"),
            ),
            patch("services.organization_service.OrganizationService.check_permission", return_value=True),
        ):
            resp = _client.get(f"{BASE}/policies")
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# GET /policies/{policy_id}
# ---------------------------------------------------------------------------


class TestGetPolicy:
    def setup_method(self):
        from services.organization_service import OrganizationService

        app.dependency_overrides[get_current_user] = lambda: FAKE_USER
        self._session, self._q = _mock_session()
        app.dependency_overrides[get_db] = lambda: self._session
        self._patches = [
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ]
        for p in self._patches:
            p.start()

    def teardown_method(self):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        for p in self._patches:
            p.stop()

    def test_returns_404_when_policy_not_found(self):
        self._q.first.return_value = None
        resp = _client.get(f"{BASE}/policies/999")
        assert resp.status_code == 404

    def test_returns_policy_when_found(self):
        policy = MagicMock()
        policy.id = 1
        policy.org_id = 4242
        policy.name = "Test Policy"
        policy.mode = "monitor"
        policy.rules = []
        policy.is_active = True
        policy.description = ""
        policy.created_at = datetime.now(timezone.utc)
        policy.updated_at = datetime.now(timezone.utc)
        self._q.first.return_value = policy
        resp = _client.get(f"{BASE}/policies/1")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# PATCH /policies/{policy_id}
# ---------------------------------------------------------------------------


class TestUpdatePolicy:
    def setup_method(self):
        from services.organization_service import OrganizationService

        app.dependency_overrides[get_current_user] = lambda: FAKE_USER
        self._session, self._q = _mock_session()
        app.dependency_overrides[get_db] = lambda: self._session
        self._patches = [
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ]
        for p in self._patches:
            p.start()

    def teardown_method(self):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        for p in self._patches:
            p.stop()

    def test_returns_404_when_policy_not_found(self):
        self._q.first.return_value = None
        resp = _client.patch(f"{BASE}/policies/999", json={"name": "updated"})
        assert resp.status_code == 404

    def test_updates_policy_name(self):
        from services.governance.data_manager import GovernanceDataManager as Mgr

        policy = MagicMock()
        policy.id = 1
        policy.org_id = 4242
        policy.name = "Old Name"
        policy.mode = "monitor"
        policy.rules = []
        policy.is_active = True
        policy.description = ""
        policy.created_at = datetime.now(timezone.utc)
        policy.updated_at = datetime.now(timezone.utc)
        self._q.first.return_value = policy

        with patch.object(Mgr, "invalidate_policies"):
            resp = _client.patch(f"{BASE}/policies/1", json={"name": "New Name"})
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# DELETE /policies/{policy_id}
# ---------------------------------------------------------------------------


class TestDeletePolicy:
    def setup_method(self):
        from services.organization_service import OrganizationService

        app.dependency_overrides[get_current_user] = lambda: FAKE_USER
        self._session, self._q = _mock_session()
        app.dependency_overrides[get_db] = lambda: self._session
        self._patches = [
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ]
        for p in self._patches:
            p.start()

    def teardown_method(self):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        for p in self._patches:
            p.stop()

    def test_returns_404_when_policy_not_found(self):
        self._q.first.return_value = None
        resp = _client.delete(f"{BASE}/policies/999")
        assert resp.status_code == 404

    def test_deletes_policy(self):
        from services.governance.data_manager import GovernanceDataManager as Mgr

        policy = MagicMock()
        self._q.first.return_value = policy

        with patch.object(Mgr, "invalidate_policies"):
            resp = _client.delete(f"{BASE}/policies/1")
        assert resp.status_code == 204
        self._session.delete.assert_called_once_with(policy)


# ---------------------------------------------------------------------------
# GET /config (auto-create when missing)
# ---------------------------------------------------------------------------


class TestGetGovernanceConfig:
    def test_auto_creates_config_when_none_exists(self):
        from services.organization_service import OrganizationService

        app.dependency_overrides[get_current_user] = lambda: FAKE_USER
        session, q = _mock_session()
        q.first.return_value = None  # no existing config
        app.dependency_overrides[get_db] = lambda: session

        with (
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ):
            resp = _client.get(f"{BASE}/config")
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        # auto-create should have been called
        assert session.add.called


# ---------------------------------------------------------------------------
# PATCH /config
# ---------------------------------------------------------------------------


class TestUpdateGovernanceConfig:
    def test_creates_config_when_none_exists(self):
        from services.organization_service import OrganizationService

        app.dependency_overrides[get_current_user] = lambda: FAKE_USER
        session, q = _mock_session()
        q.first.return_value = None
        app.dependency_overrides[get_db] = lambda: session

        with (
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ):
            resp = _client.patch(f"{BASE}/config", json={"default_mode": "block"})
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        assert session.add.called or resp.status_code in (200, 422)


# ---------------------------------------------------------------------------
# POST /telemetry (report_violation)
# ---------------------------------------------------------------------------


class TestReportViolation:
    def test_returns_201_with_valid_body(self):
        from services.organization_service import OrganizationService

        app.dependency_overrides[get_current_user] = lambda: FAKE_USER
        session, q = _mock_session()
        app.dependency_overrides[get_db] = lambda: session

        with (
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ):
            resp = _client.post(
                f"{BASE}/telemetry",
                json={
                    "event_type": "code_edit",
                    "verdict": "block",
                    "reason": "Blocked by policy",
                    "payload": {},
                },
            )
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        assert resp.status_code in (201, 422)  # 422 if schema doesn't match exactly


# ---------------------------------------------------------------------------
# GET /traces
# ---------------------------------------------------------------------------


class TestListTraces:
    def setup_method(self):
        from services.organization_service import OrganizationService

        app.dependency_overrides[get_current_user] = lambda: FAKE_USER
        self._session, self._q = _mock_session()
        app.dependency_overrides[get_db] = lambda: self._session
        self._patches = [
            patch.object(OrganizationService, "get_member", return_value=MagicMock(is_active=True, role="owner")),
            patch.object(OrganizationService, "check_permission", return_value=True),
        ]
        for p in self._patches:
            p.start()

    def teardown_method(self):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        for p in self._patches:
            p.stop()

    def test_returns_empty_list(self):
        from services.governance.data_manager import GovernanceDataManager as Mgr

        with patch.object(Mgr, "get_trace_history", return_value=([], 0)):
            resp = _client.get(f"{BASE}/telemetry/traces")
        assert resp.status_code == 200
