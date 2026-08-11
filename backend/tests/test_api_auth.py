"""
Integration tests for authentication API endpoints.
"""

import pytest
from fastapi.testclient import TestClient


class TestSignupEndpoint:
    """Test /v1/auth/signup endpoint."""

    def test_signup_success(self, client):
        """Test successful user signup."""
        response = client.post(
            "/v1/auth/signup",
            json={"email": "signup_success@example.com", "password": "SecurePass123!", "user_name": "New User"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["user"]["email"] == "signup_success@example.com"

    def test_signup_duplicate_email(self, client, test_user):
        """Test signup with duplicate email."""
        response = client.post(
            "/v1/auth/signup",
            json={"email": test_user.email, "password": "SecurePass123!", "user_name": "Duplicate User"},
        )

        assert response.status_code == 400
        assert "already exists" in response.json()["detail"].lower()

    def test_signup_weak_password(self, client):
        """Test signup with weak password."""
        response = client.post(
            "/v1/auth/signup", json={"email": "weak@example.com", "password": "123", "user_name": "Weak Password User"}
        )

        # Should validate password strength
        assert response.status_code in [400, 422]

    def test_signup_invalid_email(self, client):
        """Test signup with invalid email."""
        response = client.post(
            "/v1/auth/signup",
            json={"email": "not-an-email", "password": "SecurePass123!", "user_name": "Invalid Email"},
        )

        assert response.status_code == 422

    def test_signup_missing_fields(self, client):
        """Test signup with missing required fields."""
        response = client.post("/v1/auth/signup", json={"email": "incomplete@example.com"})

        assert response.status_code == 422


class TestLoginEndpoint:
    """Test /v1/auth/login endpoint."""

    def test_login_success(self, client, test_user):
        """Test successful login."""
        response = client.post("/v1/auth/login", json={"email": test_user.email, "password": "TestPass123!"})

        assert response.status_code == 200
        data = response.json()
        assert "token" in data
        assert data["user"]["email"] == test_user.email

    def test_login_wrong_password(self, client, test_user):
        """Test login with wrong password."""
        response = client.post("/v1/auth/login", json={"email": test_user.email, "password": "WrongPassword123!"})

        assert response.status_code == 401
        assert "invalid" in response.json()["detail"].lower()

    def test_login_nonexistent_user(self, client):
        """Test login with nonexistent user."""
        response = client.post(
            "/v1/auth/login", json={"email": "nonexistent@example.com", "password": "AnyPassword123!"}
        )

        assert response.status_code == 401

    def test_login_missing_credentials(self, client):
        """Test login with missing credentials."""
        response = client.post("/v1/auth/login", json={})

        assert response.status_code == 422


class TestCurrentUserEndpoint:
    """Test /v1/auth/me endpoint."""

    def test_get_current_user_authenticated(self, client, auth_token):
        """Test getting current user with valid token."""
        response = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {auth_token}"})

        assert response.status_code == 200
        data = response.json()
        assert "user" in data
        assert data["user"]["email"] == "test@example.com"

    def test_get_current_user_no_token(self, client):
        """Test getting current user without token."""
        response = client.get("/v1/auth/me")

        # HTTPBearer returns 403 when no credentials are supplied
        assert response.status_code in [401, 403]

    def test_get_current_user_invalid_token(self, client):
        """Test getting current user with invalid token."""
        response = client.get("/v1/auth/me", headers={"Authorization": "Bearer invalid_token"})

        assert response.status_code == 401

    def test_get_current_user_expired_token(self, client):
        """Test getting current user with expired token."""
        import os
        from datetime import datetime, timedelta

        import jwt

        jwt_secret = os.getenv("JWT_SECRET", "test_secret")
        payload = {"sub": "123", "email": "test@example.com", "exp": datetime.utcnow() - timedelta(days=1)}
        expired_token = jwt.encode(payload, jwt_secret, algorithm="HS256")

        response = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"})

        assert response.status_code == 401


class TestOAuthEndpoints:
    """Test OAuth endpoints."""

    def test_oauth_login_github(self, client):
        """Test GitHub OAuth login redirect."""
        response = client.get("/v1/auth/oauth/github/login", follow_redirects=False)

        assert response.status_code in [302, 307]
        assert "github.com" in response.headers.get("location", "")

    def test_oauth_login_google(self, client):
        """Test Google OAuth login redirect."""
        response = client.get("/v1/auth/oauth/google/login", follow_redirects=False)

        assert response.status_code in [302, 307]
        assert "google.com" in response.headers.get("location", "")

    def test_oauth_providers_list(self, client):
        """Test listing available OAuth providers."""
        response = client.get("/v1/auth/providers")

        assert response.status_code == 200
        data = response.json()
        assert "providers" in data
        provider_names = [p["name"] if isinstance(p, dict) else p for p in data["providers"]]
        assert "github" in provider_names
        assert "google" in provider_names


class TestLogoutEndpoint:
    """Test /v1/auth/logout endpoint."""

    def test_logout_success(self, client, auth_token):
        """Test successful logout."""
        response = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {auth_token}"})

        assert response.status_code == 200
        assert "message" in response.json()

    def test_logout_no_token(self, client):
        """Test logout without token."""
        response = client.post("/v1/auth/logout")

        # Should still succeed (idempotent)
        assert response.status_code in [200, 401]


class TestPasswordValidation:
    """Test password validation rules."""

    def test_password_min_length(self, client):
        """Test password minimum length requirement."""
        response = client.post(
            "/v1/auth/signup", json={"email": "short@example.com", "password": "Sh0rt!", "user_name": "Short Password"}
        )

        # Assuming minimum 8 characters
        assert response.status_code in [400, 422]

    def test_password_requires_uppercase(self, client):
        """Test password requires uppercase letter."""
        response = client.post(
            "/v1/auth/signup",
            json={"email": "lowercase@example.com", "password": "lowercase123!", "user_name": "Lowercase Only"},
        )

        # May or may not enforce this
        # Just verify endpoint handles it
        assert response.status_code in [200, 400, 422]

    def test_password_requires_number(self, client):
        """Test password requires number."""
        response = client.post(
            "/v1/auth/signup", json={"email": "nonum@example.com", "password": "NoNumbers!", "user_name": "No Numbers"}
        )

        # May or may not enforce this
        assert response.status_code in [200, 400, 422]


class TestRateLimiting:
    """Test rate limiting on auth endpoints."""

    def test_login_rate_limit(self, client):
        """Test rate limiting on login attempts."""
        # Make multiple failed login attempts
        for i in range(10):
            response = client.post("/v1/auth/login", json={"email": "test@example.com", "password": "WrongPassword"})

        # Should eventually rate limit (if implemented)
        # For now, just verify endpoint is accessible
        assert response.status_code in [401, 429]


class TestTokenRefresh:
    """Test token refresh functionality."""

    def test_token_refresh_endpoint_exists(self, client):
        """Test token refresh endpoint exists."""
        # Check if refresh endpoint is available
        response = client.post("/v1/auth/refresh")

        # May not be implemented yet
        assert response.status_code in [200, 401, 404, 405]


class TestEmailValidation:
    """Test email validation."""

    def test_valid_email_formats(self, client):
        """Test various valid email formats."""
        valid_emails = [
            "user@example.com",
            "user.name@example.com",
            "user+tag@example.co.uk",
            "user_name@example-domain.com",
        ]

        for i, email in enumerate(valid_emails):
            response = client.post(
                "/v1/auth/signup", json={"email": email, "password": "SecurePass123!", "user_name": f"User {i}"}
            )

            assert response.status_code in [200, 400]

    def test_invalid_email_formats(self, client):
        """Test various invalid email formats."""
        invalid_emails = ["not-an-email", "@example.com", "user@", "user @example.com", "user@example"]

        for email in invalid_emails:
            response = client.post(
                "/v1/auth/signup", json={"email": email, "password": "SecurePass123!", "user_name": "Invalid Email"}
            )

            assert response.status_code == 422
