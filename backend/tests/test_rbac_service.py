"""Tests for organization-scoped RBAC service."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch

import jwt as pyjwt
import pytest
from fastapi import HTTPException

from core.constants import JWT_ALGORITHM, JWT_SECRET
from services.rbac import (
    OrgMemberContext,
    _resolve_token,
    decode_jwt,
    get_current_user,
    get_optional_user,
    require_org,
    require_org_member,
    require_org_permission,
    require_org_role,
)


def _make_jwt(payload: dict) -> str:
    return pyjwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _make_credentials(token: str):
    creds = MagicMock()
    creds.credentials = token
    return creds


class TestDecodeJWT:
    def test_valid_token(self):
        token = _make_jwt({"sub": "42", "org_id": 1})
        payload = decode_jwt(token)
        assert payload["sub"] == "42"
        assert payload["org_id"] == 1

    def test_expired_token(self):
        import time

        token = _make_jwt({"sub": "1", "exp": int(time.time()) - 3600})
        with pytest.raises(HTTPException) as exc:
            decode_jwt(token)
        assert exc.value.status_code == 401
        assert "expired" in exc.value.detail.lower()

    def test_invalid_token(self):
        with pytest.raises(HTTPException) as exc:
            decode_jwt("not.a.valid.token")
        assert exc.value.status_code == 401
        assert "Invalid" in exc.value.detail


class TestResolveToken:
    @patch("services.rbac.is_api_key", return_value=False)
    def test_jwt_passthrough(self, _mock_is_api):
        token = _make_jwt({"sub": "5"})
        payload = _resolve_token(token)
        assert payload["sub"] == "5"

    @patch("services.rbac.resolve_api_key")
    @patch("services.rbac.is_api_key", return_value=True)
    def test_api_key_resolved(self, _mock_is, mock_resolve):
        inner_jwt = _make_jwt({"sub": "7"})
        mock_resolve.return_value = inner_jwt
        payload = _resolve_token("ct_sk_abc123")
        assert payload["sub"] == "7"

    @patch("services.rbac.resolve_api_key", return_value=None)
    @patch("services.rbac.is_api_key", return_value=True)
    def test_api_key_revoked(self, _mock_is, _mock_resolve):
        with pytest.raises(HTTPException) as exc:
            _resolve_token("ct_sk_revoked")
        assert exc.value.status_code == 401
        assert "revoked" in exc.value.detail.lower()


class TestGetCurrentUser:
    @patch("services.rbac._attach_default_org")
    @patch("services.rbac.AuthService")
    def test_valid_user_with_org_in_token(self, mock_auth, mock_attach):
        mock_auth.get_user_by_id.return_value = {
            "id": 1,
            "email": "a@b.com",
            "is_active": True,
        }
        token = _make_jwt({"sub": "1", "org_id": 10, "org_role": "admin"})
        user = get_current_user(_make_credentials(token))
        assert user["org_id"] == 10
        assert user["org_role"] == "admin"
        mock_attach.assert_not_called()

    @patch("services.rbac._attach_default_org")
    @patch("services.rbac.AuthService")
    def test_valid_user_no_org_falls_back(self, mock_auth, mock_attach):
        mock_auth.get_user_by_id.return_value = {
            "id": 2,
            "email": "b@c.com",
            "is_active": True,
        }
        token = _make_jwt({"sub": "2"})
        get_current_user(_make_credentials(token))
        mock_attach.assert_called_once()

    @patch("services.rbac.AuthService")
    def test_inactive_user(self, mock_auth):
        mock_auth.get_user_by_id.return_value = {
            "id": 3,
            "email": "x@y.com",
            "is_active": False,
        }
        token = _make_jwt({"sub": "3"})
        with pytest.raises(HTTPException) as exc:
            get_current_user(_make_credentials(token))
        assert exc.value.status_code == 403

    @patch("services.rbac.AuthService")
    def test_user_not_found(self, mock_auth):
        mock_auth.get_user_by_id.return_value = None
        token = _make_jwt({"sub": "999"})
        with pytest.raises(HTTPException) as exc:
            get_current_user(_make_credentials(token))
        assert exc.value.status_code == 401


class TestGetOptionalUser:
    @patch("services.rbac._attach_default_org")
    @patch("services.rbac.AuthService")
    def test_valid_token(self, mock_auth, _mock_attach):
        mock_auth.get_user_by_id.return_value = {
            "id": 1,
            "is_active": True,
        }
        token = _make_jwt({"sub": "1", "org_id": 5})
        user = get_optional_user(_make_credentials(token))
        assert user is not None
        assert user["org_id"] == 5

    def test_no_credentials(self):
        assert get_optional_user(None) is None

    def test_invalid_token_returns_none(self):
        assert get_optional_user(_make_credentials("bad")) is None


class TestRequireOrg:
    def test_with_org(self):
        user = {"id": 1, "org_id": 10}
        assert require_org(user) is user

    def test_without_org(self):
        with pytest.raises(HTTPException) as exc:
            require_org({"id": 1})
        assert exc.value.status_code == 403
        assert "Organization required" in exc.value.detail


class TestRequireOrgPermission:
    @patch("services.organization_service.OrganizationService")
    def test_valid_permission(self, mock_org_svc):
        member = MagicMock(role="admin", is_active=True)
        mock_org_svc.get_member.return_value = member
        mock_org_svc.check_permission.return_value = True

        checker = require_org_permission("governance", "write")

        request = MagicMock()
        request.path_params = {"org_id": "10"}
        user = {"id": 1, "org_id": 10}

        ctx = checker(request, user)
        assert isinstance(ctx, OrgMemberContext)
        assert ctx.org_id == 10

    @patch("services.organization_service.OrganizationService")
    def test_missing_permission(self, mock_org_svc):
        member = MagicMock(role="viewer", is_active=True)
        mock_org_svc.get_member.return_value = member
        mock_org_svc.check_permission.return_value = False

        checker = require_org_permission("governance", "write")
        request = MagicMock()
        request.path_params = {"org_id": "10"}

        with pytest.raises(HTTPException) as exc:
            checker(request, {"id": 1, "org_id": 10})
        assert exc.value.status_code == 403


class TestRequireOrgRole:
    @patch("services.organization_service.OrganizationService")
    def test_correct_role(self, mock_org_svc):
        member = MagicMock(role="owner", is_active=True)
        mock_org_svc.get_member.return_value = member

        checker = require_org_role(["owner", "admin"])
        request = MagicMock()
        request.path_params = {"org_id": "5"}

        ctx = checker(request, {"id": 1, "org_id": 5})
        assert ctx.role == "owner"

    @patch("services.organization_service.OrganizationService")
    def test_wrong_role(self, mock_org_svc):
        member = MagicMock(role="viewer", is_active=True)
        mock_org_svc.get_member.return_value = member

        checker = require_org_role(["owner", "admin"])
        request = MagicMock()
        request.path_params = {"org_id": "5"}

        with pytest.raises(HTTPException) as exc:
            checker(request, {"id": 1, "org_id": 5})
        assert exc.value.status_code == 403
        assert "role" in exc.value.detail.lower()


class TestRequireOrgMember:
    @patch("services.organization_service.OrganizationService")
    def test_active_member(self, mock_org_svc):
        member = MagicMock(role="member", is_active=True)
        mock_org_svc.get_member.return_value = member

        checker = require_org_member()
        request = MagicMock()
        request.path_params = {"org_id": "3"}

        ctx = checker(request, {"id": 1, "org_id": 3})
        assert isinstance(ctx, OrgMemberContext)

    @patch("services.organization_service.OrganizationService")
    def test_not_a_member(self, mock_org_svc):
        mock_org_svc.get_member.return_value = None

        checker = require_org_member()
        request = MagicMock()
        request.path_params = {"org_id": "3"}

        with pytest.raises(HTTPException) as exc:
            checker(request, {"id": 1, "org_id": 3})
        assert exc.value.status_code == 403


class TestOrgMemberContext:
    def test_dict_access(self):
        user = {"id": 42, "email": "u@x.com"}
        member = MagicMock(role="admin", is_active=True)
        ctx = OrgMemberContext(user, member, org_id=10)

        assert ctx["id"] == 42
        assert ctx["org_id"] == 10
        assert ctx["org_role"] == "admin"
        assert ctx["email"] == "u@x.com"
        assert ctx.get("missing", "default") == "default"
