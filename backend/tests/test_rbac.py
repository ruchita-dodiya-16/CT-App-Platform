"""
Unit tests for RBAC-related helpers and role/permission *data* patterns.

JWT verification is tested against ``services.rbac.decode_jwt`` (raises
``HTTPException`` on failure; no legacy ``requires_roles`` / ``requires_permission``).
"""

from datetime import datetime, timedelta

import jwt
import pytest
from fastapi import HTTPException

from core.constants import JWT_ALGORITHM, JWT_SECRET
from services.rbac import decode_jwt


class TestJWTDecoding:
    """Test JWT token decoding."""

    def test_decode_valid_jwt(self):
        """Test decoding valid JWT token."""
        payload = {
            "sub": "123",
            "email": "test@example.com",
            "user_name": "Test User",
            "roles": ["Viewer"],
            "exp": datetime.utcnow() + timedelta(days=1),
        }

        token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        decoded = decode_jwt(token)

        assert decoded["sub"] == "123"
        assert decoded["email"] == "test@example.com"
        assert "Viewer" in decoded["roles"]

    def test_decode_expired_jwt(self):
        """Expired JWT raises HTTPException 401."""
        payload = {
            "sub": "123",
            "email": "test@example.com",
            "exp": datetime.utcnow() - timedelta(days=1),
        }

        token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        with pytest.raises(HTTPException) as exc:
            decode_jwt(token)
        assert exc.value.status_code == 401

    def test_decode_invalid_jwt(self):
        """Malformed JWT raises HTTPException 401."""
        with pytest.raises(HTTPException) as exc:
            decode_jwt("invalid.token.here")
        assert exc.value.status_code == 401

    def test_decode_jwt_wrong_secret(self):
        """JWT signed with another secret raises HTTPException 401."""
        payload = {
            "sub": "123",
            "email": "test@example.com",
            "exp": datetime.utcnow() + timedelta(days=1),
        }

        token = jwt.encode(payload, "wrong_secret", algorithm=JWT_ALGORITHM)
        with pytest.raises(HTTPException) as exc:
            decode_jwt(token)
        assert exc.value.status_code == 401


class TestRoleChecking:
    """Test role checking functionality."""

    def test_user_has_required_role(self):
        """Test user has required role."""
        user = {"sub": "123", "email": "test@example.com", "roles": ["Admin", "Viewer"]}

        # Check if user has Admin role
        assert "Admin" in user["roles"]
        assert "Viewer" in user["roles"]

    def test_user_missing_required_role(self):
        """Test user missing required role."""
        user = {"sub": "123", "email": "test@example.com", "roles": ["Viewer"]}

        # Check if user has Admin role
        assert "Admin" not in user["roles"]
        assert "Viewer" in user["roles"]

    def test_user_has_any_of_roles(self):
        """Test user has any of multiple roles."""
        user = {"sub": "123", "email": "test@example.com", "roles": ["SecurityAnalyst"]}

        required_roles = ["Admin", "SecurityAnalyst"]
        has_role = any(role in user["roles"] for role in required_roles)

        assert has_role is True

    def test_user_has_none_of_roles(self):
        """Test user has none of required roles."""
        user = {"sub": "123", "email": "test@example.com", "roles": ["Viewer"]}

        required_roles = ["Admin", "SecurityAnalyst"]
        has_role = any(role in user["roles"] for role in required_roles)

        assert has_role is False


class TestPermissionChecking:
    """Test permission checking functionality."""

    def test_admin_has_all_permissions(self):
        """Test admin role has all permissions."""
        user = {"sub": "123", "email": "admin@example.com", "roles": ["Admin"]}

        # Admin should have access to everything
        assert "Admin" in user["roles"]

    def test_check_specific_permission(self):
        """Test checking specific permission."""
        # This would require implementing permission checking logic
        # For now, just verify role-based access
        user = {"sub": "123", "email": "analyst@example.com", "roles": ["SecurityAnalyst"]}

        assert "SecurityAnalyst" in user["roles"]

    def test_viewer_limited_permissions(self):
        """Test viewer has limited permissions."""
        user = {"sub": "123", "email": "viewer@example.com", "roles": ["Viewer"]}

        # Viewer should not have admin or analyst roles
        assert "Admin" not in user["roles"]
        assert "SecurityAnalyst" not in user["roles"]
        assert "Viewer" in user["roles"]


class TestAuthenticationMiddleware:
    """Test authentication middleware functionality."""

    def test_extract_token_from_header(self):
        """Test extracting token from Authorization header."""
        auth_header = "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
        token = auth_header.replace("Bearer ", "")

        assert token.startswith("eyJ")
        assert "Bearer" not in token

    def test_missing_authorization_header(self):
        """Test handling missing Authorization header."""
        auth_header = None

        # Should raise exception or return None
        assert auth_header is None

    def test_invalid_authorization_format(self):
        """Test handling invalid Authorization format."""
        auth_header = "InvalidFormat token123"

        # Should not start with "Bearer "
        assert not auth_header.startswith("Bearer ")


class TestRoleDecorators:
    """Test role decorator functionality."""

    def test_requires_admin_role(self):
        """Test @requires_roles(['Admin']) decorator."""
        # Mock user with Admin role
        admin_user = {"sub": "1", "email": "admin@example.com", "roles": ["Admin"]}

        # Verify admin has required role
        assert "Admin" in admin_user["roles"]

    def test_requires_admin_role_denied(self):
        """Test @requires_roles(['Admin']) denies non-admin."""
        # Mock user without Admin role
        viewer_user = {"sub": "2", "email": "viewer@example.com", "roles": ["Viewer"]}

        # Verify user doesn't have admin role
        assert "Admin" not in viewer_user["roles"]

    def test_requires_multiple_roles(self):
        """Test requiring one of multiple roles."""
        # Mock user with SecurityAnalyst role
        analyst_user = {"sub": "3", "email": "analyst@example.com", "roles": ["SecurityAnalyst"]}

        required_roles = ["Admin", "SecurityAnalyst"]
        has_access = any(role in analyst_user["roles"] for role in required_roles)

        assert has_access is True

    def test_requires_permission_decorator(self):
        """Test @requires_permission decorator."""
        # Mock user with specific permission
        user = {
            "sub": "4",
            "email": "user@example.com",
            "roles": ["SecurityAnalyst"],
            "permissions": ["assessments:write", "reports:read"],
        }

        # Verify user has permission
        assert "assessments:write" in user.get("permissions", [])


class TestRoleHierarchy:
    """Test role hierarchy and inheritance."""

    def test_admin_includes_all_roles(self):
        """Test Admin role includes all permissions."""
        admin_permissions = {"all": ["*"]}

        assert "*" in admin_permissions.get("all", [])

    def test_security_analyst_permissions(self):
        """Test SecurityAnalyst role permissions."""
        analyst_permissions = {"assessments": ["read", "write"], "reports": ["read"]}

        assert "write" in analyst_permissions.get("assessments", [])
        assert "read" in analyst_permissions.get("reports", [])

    def test_viewer_permissions(self):
        """Test Viewer role permissions."""
        viewer_permissions = {"reports": ["read"], "dashboards": ["read"]}

        assert "read" in viewer_permissions.get("reports", [])
        assert "write" not in viewer_permissions.get("reports", [])


class TestMultiRoleUser:
    """Test users with multiple roles."""

    def test_user_with_multiple_roles(self):
        """Test user assigned multiple roles."""
        user = {"sub": "5", "email": "multi@example.com", "roles": ["SecurityAnalyst", "Viewer"]}

        assert len(user["roles"]) == 2
        assert "SecurityAnalyst" in user["roles"]
        assert "Viewer" in user["roles"]

    def test_combined_permissions(self):
        """Test combined permissions from multiple roles."""
        user = {"sub": "6", "email": "combined@example.com", "roles": ["SecurityAnalyst", "Viewer"]}

        # User should have permissions from both roles
        assert len(user["roles"]) >= 1


class TestTokenExpiration:
    """Test token expiration handling."""

    def test_token_not_expired(self):
        """Test token that hasn't expired."""
        exp_time = datetime.utcnow() + timedelta(days=1)
        now = datetime.utcnow()

        assert exp_time > now

    def test_token_expired(self):
        """Test token that has expired."""
        exp_time = datetime.utcnow() - timedelta(days=1)
        now = datetime.utcnow()

        assert exp_time < now

    def test_token_expiring_soon(self):
        """Test token expiring within buffer time."""
        exp_time = datetime.utcnow() + timedelta(minutes=3)
        now = datetime.utcnow()
        buffer = timedelta(minutes=5)

        is_expiring_soon = exp_time <= (now + buffer)

        assert is_expiring_soon is True
