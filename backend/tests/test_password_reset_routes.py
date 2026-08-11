"""
Unit tests for password-reset and password-change auth endpoints.

Endpoints under test:
  POST /v1/auth/forgot-password
  POST /v1/auth/reset-password
  POST /v1/auth/change-password
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from services.rbac import get_current_user

client = TestClient(app)

FAKE_USER = {
    "id": 42,
    "email": "user@test.com",
    "user_name": "Test User",
    "roles": [],
    "org_id": 1,
    "org_role": "developer",
    "is_active": True,
}


def _override_user():
    return FAKE_USER


# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────


def _make_db_user(
    *,
    id: int = 42,
    email: str = "user@test.com",
    is_active: bool = True,
    auth_provider: str = "password",
    password_hash: str = "$2b$12$fakehash",
    must_change_password: bool = False,
    profile_data: dict | None = None,
):
    u = MagicMock()
    u.id = id
    u.email = email
    u.user_name = "Test User"
    u.is_active = is_active
    u.auth_provider = auth_provider
    u.password_hash = password_hash
    u.must_change_password = must_change_password
    u.profile_data = profile_data or {}
    return u


def _make_mock_db(first_result=None, all_results=None):
    """Build a reusable SQLAlchemy session mock."""
    mock_db = MagicMock()
    mock_db.__enter__ = lambda s: mock_db
    mock_db.__exit__ = MagicMock(return_value=False)
    mock_q = MagicMock()
    mock_q.filter.return_value = mock_q
    mock_q.first.return_value = first_result
    mock_q.all.return_value = all_results or []
    mock_db.query.return_value = mock_q
    return mock_db


# ─────────────────────────────────────────────────────────────
# POST /v1/auth/forgot-password
# ─────────────────────────────────────────────────────────────


class TestForgotPassword:
    def test_missing_email_returns_400(self):
        r = client.post("/v1/auth/forgot-password", json={})
        assert r.status_code == 400
        assert "email" in r.json()["detail"].lower()

    def test_empty_email_returns_400(self):
        r = client.post("/v1/auth/forgot-password", json={"email": ""})
        assert r.status_code == 400

    def test_unknown_email_still_returns_200(self):
        """Should not leak whether the email exists (anti-enumeration)."""
        mock_db = _make_mock_db(first_result=None)
        with (
            patch("database.db.get_db_session", return_value=mock_db),
        ):
            r = client.post("/v1/auth/forgot-password", json={"email": "nobody@example.com"})
        assert r.status_code == 200
        msg = r.json()["message"].lower()
        assert "sent" in msg or "registered" in msg

    def test_known_email_sends_reset_email_and_returns_200(self):
        db_user = _make_db_user(auth_provider="password")
        mock_db = _make_mock_db(first_result=db_user)
        with (
            patch("database.db.get_db_session", return_value=mock_db),
            patch("shared.email.send_email") as mock_send,
        ):
            r = client.post("/v1/auth/forgot-password", json={"email": "user@test.com"})

        assert r.status_code == 200
        mock_send.assert_called_once()
        # Token must have been saved in profile_data
        assert "password_reset_token" in db_user.profile_data
        assert "password_reset_expires" in db_user.profile_data

    def test_oauth_user_does_not_send_email(self):
        """OAuth users cannot use password reset."""
        db_user = _make_db_user(auth_provider="github")
        mock_db = _make_mock_db(first_result=db_user)
        with (
            patch("database.db.get_db_session", return_value=mock_db),
            patch("shared.email.send_email") as mock_send,
        ):
            r = client.post("/v1/auth/forgot-password", json={"email": "user@test.com"})

        assert r.status_code == 200
        mock_send.assert_not_called()


# ─────────────────────────────────────────────────────────────
# POST /v1/auth/reset-password
# ─────────────────────────────────────────────────────────────


class TestResetPassword:
    def test_missing_fields_returns_400(self):
        r = client.post("/v1/auth/reset-password", json={})
        assert r.status_code == 400

    def test_missing_token_returns_400(self):
        r = client.post("/v1/auth/reset-password", json={"password": "newpass123"})
        assert r.status_code == 400

    def test_missing_password_returns_400(self):
        r = client.post("/v1/auth/reset-password", json={"token": "sometoken"})
        assert r.status_code == 400

    def test_short_password_returns_400(self):
        r = client.post("/v1/auth/reset-password", json={"token": "sometoken", "password": "short"})
        assert r.status_code == 400
        assert "8" in r.json()["detail"]

    def test_invalid_token_returns_400(self):
        db_user = _make_db_user(profile_data={"password_reset_token": "correct-token"})
        mock_db = _make_mock_db(all_results=[db_user])
        with patch("database.db.get_db_session", return_value=mock_db):
            r = client.post("/v1/auth/reset-password", json={"token": "wrong-token", "password": "newpass123"})
        assert r.status_code == 400
        assert "invalid" in r.json()["detail"].lower()

    def test_expired_token_returns_400(self):
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        db_user = _make_db_user(
            profile_data={
                "password_reset_token": "valid-token",
                "password_reset_expires": past,
            }
        )
        mock_db = _make_mock_db(all_results=[db_user])
        with patch("database.db.get_db_session", return_value=mock_db):
            r = client.post("/v1/auth/reset-password", json={"token": "valid-token", "password": "newpass123"})
        assert r.status_code == 400
        assert "expired" in r.json()["detail"].lower()

    def test_valid_token_resets_password(self):
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        db_user = _make_db_user(
            must_change_password=True,
            profile_data={
                "password_reset_token": "valid-token",
                "password_reset_expires": future,
            },
        )
        mock_db = _make_mock_db(all_results=[db_user])
        with (
            patch("database.db.get_db_session", return_value=mock_db),
            patch("utils.security.hash_password", return_value="$2b$12$newhash") as mock_hash,
        ):
            r = client.post("/v1/auth/reset-password", json={"token": "valid-token", "password": "newpass123"})

        assert r.status_code == 200
        mock_hash.assert_called_once_with("newpass123")
        assert db_user.password_hash == "$2b$12$newhash"
        assert db_user.must_change_password is False
        # Token must be cleared to prevent reuse
        assert "password_reset_token" not in db_user.profile_data

    def test_token_cleared_after_use_prevents_reuse(self):
        """After a successful reset the token is removed from profile_data."""
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        db_user = _make_db_user(
            profile_data={
                "password_reset_token": "one-time-token",
                "password_reset_expires": future,
            }
        )
        mock_db = _make_mock_db(all_results=[db_user])
        with (
            patch("database.db.get_db_session", return_value=mock_db),
            patch("utils.security.hash_password", return_value="$2b$12$x"),
        ):
            r = client.post("/v1/auth/reset-password", json={"token": "one-time-token", "password": "securepass"})

        assert r.status_code == 200
        assert "password_reset_token" not in (db_user.profile_data or {})


# ─────────────────────────────────────────────────────────────
# POST /v1/auth/change-password
# ─────────────────────────────────────────────────────────────


class TestChangePassword:
    def _setup_db(self, db_user):
        return _make_mock_db(first_result=db_user)

    def test_requires_authentication(self):
        """Without auth header the endpoint should refuse."""
        r = client.post("/v1/auth/change-password", json={"new_password": "newpass123"})
        assert r.status_code in (401, 403)

    def test_missing_new_password_returns_400(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user()
            mock_db = self._setup_db(db_user)
            with patch("database.db.get_db_session", return_value=mock_db):
                r = client.post("/v1/auth/change-password", json={"current_password": "old"})
            assert r.status_code == 400
            assert "new_password" in r.json()["detail"]
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_short_new_password_returns_400(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user()
            mock_db = self._setup_db(db_user)
            with patch("database.db.get_db_session", return_value=mock_db):
                r = client.post("/v1/auth/change-password", json={"current_password": "old", "new_password": "short"})
            assert r.status_code == 400
            assert "8" in r.json()["detail"]
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_missing_current_password_returns_400_when_not_forced(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user(must_change_password=False)
            mock_db = self._setup_db(db_user)
            with patch("database.db.get_db_session", return_value=mock_db):
                r = client.post("/v1/auth/change-password", json={"new_password": "newpass123"})
            assert r.status_code == 400
            assert "current_password" in r.json()["detail"]
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_wrong_current_password_returns_400(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user(must_change_password=False)
            mock_db = self._setup_db(db_user)
            with (
                patch("database.db.get_db_session", return_value=mock_db),
                patch("utils.security.verify_password", return_value=False),
            ):
                r = client.post(
                    "/v1/auth/change-password",
                    json={"current_password": "wrongpass", "new_password": "newpass123"},
                )
            assert r.status_code == 400
            assert "incorrect" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_correct_current_password_changes_password(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user(must_change_password=False)
            mock_db = self._setup_db(db_user)
            with (
                patch("database.db.get_db_session", return_value=mock_db),
                patch("utils.security.verify_password", return_value=True),
                patch("utils.security.hash_password", return_value="$2b$12$newhash"),
            ):
                r = client.post(
                    "/v1/auth/change-password",
                    json={"current_password": "oldpass", "new_password": "newpass123"},
                )
            assert r.status_code == 200
            assert db_user.password_hash == "$2b$12$newhash"
            assert db_user.must_change_password is False
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_must_change_password_flag_skips_old_password_check(self):
        """When must_change_password=True, current_password should not be required."""
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user(must_change_password=True)
            mock_db = self._setup_db(db_user)
            with (
                patch("database.db.get_db_session", return_value=mock_db),
                patch("utils.security.hash_password", return_value="$2b$12$newhash"),
            ):
                r = client.post(
                    "/v1/auth/change-password",
                    json={"new_password": "newpass123"},  # no current_password
                )
            assert r.status_code == 200
            assert db_user.must_change_password is False
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_must_change_password_cleared_after_change(self):
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user(must_change_password=True)
            mock_db = self._setup_db(db_user)
            with (
                patch("database.db.get_db_session", return_value=mock_db),
                patch("utils.security.hash_password", return_value="$2b$12$x"),
            ):
                client.post("/v1/auth/change-password", json={"new_password": "validpass1"})
            assert db_user.must_change_password is False
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# Login response includes must_change_password flag
# ─────────────────────────────────────────────────────────────


class TestLoginMustChangePasswordFlag:
    """Verify the login endpoint surfaces must_change_password."""

    @patch("services.auth_service.AuthService.authenticate_password")
    def test_login_includes_must_change_flag_false(self, mock_auth):
        mock_auth.return_value = {
            "id": 1,
            "email": "u@t.com",
            "user_name": "U",
            "auth_provider": "password",
            "is_active": True,
            "org_id": None,
            "org_role": None,
            "roles": [],
            "two_factor_enabled": False,
            "must_change_password": False,
        }
        with patch("api.v1.routes.auth.create_access_token", return_value="tok"):
            r = client.post("/v1/auth/login", json={"email": "u@t.com", "password": "pass"})
        assert r.status_code == 200
        # Flag is nested inside the "user" object in the login response
        assert r.json()["user"].get("must_change_password") is False

    @patch("services.auth_service.AuthService.authenticate_password")
    def test_login_includes_must_change_flag_true(self, mock_auth):
        mock_auth.return_value = {
            "id": 2,
            "email": "forced@t.com",
            "user_name": "Forced",
            "auth_provider": "password",
            "is_active": True,
            "org_id": None,
            "org_role": None,
            "roles": [],
            "two_factor_enabled": False,
            "must_change_password": True,
        }
        with patch("api.v1.routes.auth.create_access_token", return_value="tok"):
            r = client.post("/v1/auth/login", json={"email": "forced@t.com", "password": "pass"})
        assert r.status_code == 200
        assert r.json()["user"].get("must_change_password") is True

    @patch("services.auth_service.AuthService.authenticate_password")
    def test_login_bad_credentials_returns_401(self, mock_auth):
        """authenticate_password returns None → 401."""
        mock_auth.return_value = None
        r = client.post("/v1/auth/login", json={"email": "x@t.com", "password": "wrong"})
        assert r.status_code == 401


# ─────────────────────────────────────────────────────────────
# GET /v1/auth/me — must_change_password in current-user response
# ─────────────────────────────────────────────────────────────


class TestMeMustChangePasswordFlag:
    """/me reads must_change_password directly from the injected user dict."""

    def test_me_includes_must_change_password_false(self):
        app.dependency_overrides[get_current_user] = lambda: {**FAKE_USER, "must_change_password": False}
        try:
            r = client.get("/v1/auth/me")
            assert r.status_code == 200
            assert r.json()["user"].get("must_change_password") is False
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_me_includes_must_change_password_true(self):
        app.dependency_overrides[get_current_user] = lambda: {**FAKE_USER, "must_change_password": True}
        try:
            r = client.get("/v1/auth/me")
            assert r.status_code == 200
            assert r.json()["user"].get("must_change_password") is True
        finally:
            app.dependency_overrides.pop(get_current_user, None)


# ─────────────────────────────────────────────────────────────
# forgot_password — additional branch coverage
# ─────────────────────────────────────────────────────────────


class TestForgotPasswordExtraBranches:
    def test_user_with_auth_provider_none_gets_email(self):
        """auth_provider=None is treated as password-auth → reset email is sent."""
        db_user = _make_db_user(auth_provider=None)
        mock_db = _make_mock_db(first_result=db_user)
        with (
            patch("database.db.get_db_session", return_value=mock_db),
            patch("shared.email.send_email") as mock_send,
        ):
            r = client.post("/v1/auth/forgot-password", json={"email": "user@test.com"})

        assert r.status_code == 200
        mock_send.assert_called_once()
        assert "password_reset_token" in db_user.profile_data

    def test_inactive_user_skips_email(self):
        """Inactive users should not receive a reset email."""
        # DB returns None for inactive user (query filters is_active==True)
        mock_db = _make_mock_db(first_result=None)
        with (
            patch("database.db.get_db_session", return_value=mock_db),
            patch("shared.email.send_email") as mock_send,
        ):
            r = client.post("/v1/auth/forgot-password", json={"email": "inactive@test.com"})

        assert r.status_code == 200
        mock_send.assert_not_called()


class TestForgotPasswordResetUrlConstruction:
    """Regression tests for reset_url generation.

    FRONTEND_URL may be a path-only value (e.g. '/app') in Docker / local-dev
    environments.  The endpoint must build an absolute URL from the request
    headers in that case, never a relative link.
    """

    def _call(self, headers=None, frontend_url_override=None):
        db_user = _make_db_user(auth_provider="password")
        mock_db = _make_mock_db(first_result=db_user)
        captured = {}

        def capture_send(**kwargs):
            captured["html"] = kwargs.get("html", "")
            captured["text"] = kwargs.get("text", "")

        patches = [
            patch("database.db.get_db_session", return_value=mock_db),
            patch("shared.email.send_email", side_effect=capture_send),
        ]
        if frontend_url_override is not None:
            patches.append(patch("api.v1.routes.auth.FRONTEND_URL", frontend_url_override))

        with patches[0], patches[1]:
            if len(patches) > 2:
                with patches[2]:
                    client.post(
                        "/v1/auth/forgot-password",
                        json={"email": "user@test.com"},
                        headers=headers or {},
                    )
            else:
                client.post(
                    "/v1/auth/forgot-password",
                    json={"email": "user@test.com"},
                    headers=headers or {},
                )

        return captured

    def test_absolute_frontend_url_used_as_is(self):
        """When FRONTEND_URL is already absolute, use it directly."""
        captured = self._call(frontend_url_override="https://app.example.com")
        assert "https://app.example.com/reset-password?token=" in captured["html"]
        assert "https://app.example.com/reset-password?token=" in captured["text"]

    def test_path_only_frontend_url_reconstructed_from_forwarded_headers(self):
        """When FRONTEND_URL is a path (e.g. '/app'), reconstruct the full URL
        from X-Forwarded-Proto + X-Forwarded-Host headers set by the proxy."""
        captured = self._call(
            headers={
                "x-forwarded-proto": "https",
                "x-forwarded-host": "localhost",
            },
            frontend_url_override="/app",
        )
        assert "https://localhost/app/reset-password?token=" in captured["html"]
        assert "https://localhost/app/reset-password?token=" in captured["text"]

    def test_no_triple_slash_in_reset_url(self):
        """Regression: path-only FRONTEND_URL must NOT produce 'http:///app/…'."""
        captured = self._call(
            headers={
                "x-forwarded-proto": "https",
                "x-forwarded-host": "localhost",
            },
            frontend_url_override="/app",
        )
        assert ":///" not in captured["html"]
        assert ":///" not in captured["text"]


# ─────────────────────────────────────────────────────────────
# reset_password — uncovered branches
# ─────────────────────────────────────────────────────────────


class TestResetPasswordExtraBranches:
    def test_profile_data_has_token_but_no_expires_returns_400(self):
        """Token matches but expires key is absent → 400."""
        db_user = _make_db_user(
            profile_data={"password_reset_token": "tok-no-exp"}
            # Note: no "password_reset_expires"
        )
        mock_db = _make_mock_db(all_results=[db_user])
        with patch("database.db.get_db_session", return_value=mock_db):
            r = client.post("/v1/auth/reset-password", json={"token": "tok-no-exp", "password": "newpass123"})
        assert r.status_code == 400
        assert "invalid" in r.json()["detail"].lower() or "expired" in r.json()["detail"].lower()

    def test_malformed_isoformat_expires_returns_400(self):
        """Non-parseable expires string → ValueError caught → 400."""
        db_user = _make_db_user(
            profile_data={
                "password_reset_token": "tok-bad-date",
                "password_reset_expires": "not-a-date!!",
            }
        )
        mock_db = _make_mock_db(all_results=[db_user])
        with patch("database.db.get_db_session", return_value=mock_db):
            r = client.post("/v1/auth/reset-password", json={"token": "tok-bad-date", "password": "newpass123"})
        assert r.status_code == 400
        assert "invalid" in r.json()["detail"].lower()

    def test_naive_datetime_in_expires_is_treated_as_utc(self):
        """Naive (no tzinfo) expires string is assumed UTC and processed correctly."""
        from datetime import datetime, timedelta

        # Naive datetime far in the future
        future_naive = (datetime.utcnow() + timedelta(hours=1)).isoformat()
        db_user = _make_db_user(
            profile_data={
                "password_reset_token": "tok-naive",
                "password_reset_expires": future_naive,  # no +00:00 suffix
            }
        )
        mock_db = _make_mock_db(all_results=[db_user])
        with (
            patch("database.db.get_db_session", return_value=mock_db),
            patch("utils.security.hash_password", return_value="$2b$12$x"),
        ):
            r = client.post("/v1/auth/reset-password", json={"token": "tok-naive", "password": "newpass123"})
        assert r.status_code == 200

    def test_no_users_have_matching_token_returns_400(self):
        """All users queried; none has the submitted token → 400."""
        users_without_token = [
            _make_db_user(id=1, profile_data={"password_reset_token": "other"}),
            _make_db_user(id=2, profile_data={}),
        ]
        mock_db = _make_mock_db(all_results=users_without_token)
        with patch("database.db.get_db_session", return_value=mock_db):
            r = client.post("/v1/auth/reset-password", json={"token": "nonexistent", "password": "newpass123"})
        assert r.status_code == 400


# ─────────────────────────────────────────────────────────────
# change_password — uncovered branches
# ─────────────────────────────────────────────────────────────


class TestChangePasswordExtraBranches:
    def test_user_not_found_returns_404(self):
        """If the authenticated user ID does not exist in the DB → 404."""
        app.dependency_overrides[get_current_user] = _override_user
        try:
            mock_db = _make_mock_db(first_result=None)
            with patch("database.db.get_db_session", return_value=mock_db):
                r = client.post("/v1/auth/change-password", json={"new_password": "newpass123"})
            assert r.status_code == 404
            assert "not found" in r.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    def test_null_password_hash_treated_as_incorrect(self):
        """User has no password_hash yet; treating it as an incorrect password."""
        app.dependency_overrides[get_current_user] = _override_user
        try:
            db_user = _make_db_user(must_change_password=False, password_hash=None)
            mock_db = _make_mock_db(first_result=db_user)
            with (
                patch("database.db.get_db_session", return_value=mock_db),
                patch("utils.security.verify_password", return_value=False),
            ):
                r = client.post(
                    "/v1/auth/change-password",
                    json={"current_password": "any", "new_password": "newpass123"},
                )
            assert r.status_code == 400
        finally:
            app.dependency_overrides.pop(get_current_user, None)
