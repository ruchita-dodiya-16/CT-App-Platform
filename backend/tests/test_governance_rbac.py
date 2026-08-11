"""Tests verifying RBAC enforcement on governance and plugin routes."""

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


def _deny_patches():
    """Patches that deny permission."""
    return [
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=MagicMock(
                is_active=True,
                role="viewer",
            ),
        ),
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=False,
        ),
    ]


def _allow_patches():
    """Patches that grant permission."""
    return [
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=MagicMock(
                is_active=True,
                role="admin",
            ),
        ),
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=True,
        ),
    ]


class TestGovernanceRBAC:
    """Verify governance endpoints reject unpermissioned users."""

    def test_list_policies_requires_governance_read(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.get("/v1/governance/policies")
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_create_policy_requires_governance_write(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.post(
                    "/v1/governance/policies",
                    json={
                        "name": "test",
                        "rules": [],
                        "mode": "monitor",
                    },
                )
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_delete_policy_requires_governance_delete(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.delete(
                    "/v1/governance/policies/1",
                )
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_config_get_requires_governance_read(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.get("/v1/governance/config")
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_traces_requires_governance_read(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.get(
                    "/v1/governance/telemetry/traces",
                )
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_allowed_with_proper_permissions(self):
        setup_auth()
        try:
            with (
                _allow_patches()[0],
                _allow_patches()[1],
                patch(
                    "api.v1.routes.governance.Mgr.get_policies",
                    return_value=[],
                ),
            ):
                resp = client.get("/v1/governance/policies")
                assert resp.status_code == 200
        finally:
            teardown_auth()


class TestPluginRBAC:
    """Verify plugin endpoints reject unpermissioned users."""

    def test_list_plugins_requires_plugins_read(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.get("/v1/plugins")
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_connect_requires_plugins_connect(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.post(
                    "/v1/plugins/github/connect",
                    json={"config": {}},
                )
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_disconnect_requires_plugins_disconnect(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.delete(
                    "/v1/plugins/github/disconnect",
                )
                assert resp.status_code == 403
        finally:
            teardown_auth()

    def test_webhook_config_requires_plugins_admin(self):
        setup_auth()
        try:
            with _deny_patches()[0], _deny_patches()[1]:
                resp = client.get(
                    "/v1/plugins/github/webhooks/config",
                )
                assert resp.status_code == 403
        finally:
            teardown_auth()
