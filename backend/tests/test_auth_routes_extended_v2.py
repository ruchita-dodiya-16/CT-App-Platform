"""Extended coverage tests for api/v1/routes/auth.py.

Covers previously untested paths:
- POST /v1/auth/forgot-password  — user found, user not found, oauth user skip, no email
- POST /v1/auth/reset-password   — success, missing fields, short password, bad token,
                                   no expiry, malformed expiry, expired token
- POST /v1/auth/change-password  — success (voluntary + forced), missing fields,
                                   wrong current password, user not found
"""

from __future__ import annotations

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

client = TestClient(app, raise_server_exceptions=False)

BASE = "/v1/auth"

MOCK_USER = {
    "id": 5,
    "email": "user@example.com",
    "user_name": "User One",
    "org_id": 1,
    "roles": [],
}


def _db_user(
    id=5,
    email="user@example.com",
    auth_provider="password",
    must_change_password=False,
    password_hash="hashed",
    profile_data=None,
):
    u = MagicMock()
    u.id = id
    u.email = email
    u.user_name = "User One"
    u.is_active = True
    u.auth_provider = auth_provider
    u.must_change_password = must_change_password
    u.password_hash = password_hash
    u.profile_data = profile_data or {}
    return u


def _make_fluent_session(users=None, first_result=None):
    session = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.all.return_value = users or []
    q.first.return_value = first_result
    session.query.return_value = q
    return session, q


@contextmanager
def _mock_db(session=None, q=None):
    if session is None:
        session, q = _make_fluent_session()
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    # get_db_session is imported inside the function body in auth routes,
    # so patch at the source module level.
    with patch("database.db.get_db_session", return_value=ctx):
        yield session, q


@contextmanager
def _auth(user=None):
    if user is None:
        user = MOCK_USER
    app.dependency_overrides[get_current_user] = lambda: user
    yield
    app.dependency_overrides.pop(get_current_user, None)


# ─── POST /forgot-password ────────────────────────────────────────────────────


class TestForgotPassword:
    def test_returns_generic_message_when_user_found(self):
        user = _db_user()
        session, q = _make_fluent_session(first_result=user)

        with _mock_db(session, q):
            with patch("shared.email.send_email"):
                resp = client.post(
                    f"{BASE}/forgot-password",
                    json={"email": "user@example.com"},
                )

        assert resp.status_code == 200
        assert "reset link" in resp.json()["message"].lower()

    def test_returns_generic_message_when_user_not_found(self):
        session, q = _make_fluent_session(first_result=None)

        with _mock_db(session, q):
            resp = client.post(
                f"{BASE}/forgot-password",
                json={"email": "nobody@example.com"},
            )

        assert resp.status_code == 200
        assert "reset link" in resp.json()["message"].lower()

    def test_skips_email_for_oauth_user(self):
        user = _db_user(auth_provider="github")
        session, q = _make_fluent_session(first_result=user)

        with _mock_db(session, q):
            with patch("shared.email.send_email") as mock_send:
                resp = client.post(
                    f"{BASE}/forgot-password",
                    json={"email": "githubber@example.com"},
                )

        assert resp.status_code == 200
        mock_send.assert_not_called()

    def test_400_when_no_email_provided(self):
        resp = client.post(f"{BASE}/forgot-password", json={})
        assert resp.status_code == 400

    def test_stores_reset_token_in_profile(self):
        user = _db_user()
        session, q = _make_fluent_session(first_result=user)

        with _mock_db(session, q):
            with patch("shared.email.send_email"):
                client.post(
                    f"{BASE}/forgot-password",
                    json={"email": "user@example.com"},
                )

        # The profile_data should have been updated with a reset token
        assert "password_reset_token" in user.profile_data


# ─── POST /reset-password ─────────────────────────────────────────────────────


class TestResetPassword:
    def _user_with_token(self, token="good-tok", expired=False):
        expires = datetime.now(timezone.utc) + (timedelta(minutes=-1) if expired else timedelta(hours=1))
        profile = {
            "password_reset_token": token,
            "password_reset_expires": expires.isoformat(),
        }
        return _db_user(profile_data=profile)

    def test_successful_reset(self):
        user = self._user_with_token()
        session, q = _make_fluent_session(users=[user])

        with _mock_db(session, q):
            with patch("utils.security.hash_password", return_value="newhash"):
                resp = client.post(
                    f"{BASE}/reset-password",
                    json={"token": "good-tok", "password": "NewPass1!"},
                )

        assert resp.status_code == 200
        assert "updated" in resp.json()["message"].lower()

    def test_400_when_missing_fields(self):
        resp = client.post(f"{BASE}/reset-password", json={"token": "t"})
        assert resp.status_code == 400

    def test_400_when_password_too_short(self):
        resp = client.post(
            f"{BASE}/reset-password",
            json={"token": "t", "password": "short"},
        )
        assert resp.status_code == 400

    def test_400_when_token_not_found(self):
        session, q = _make_fluent_session(users=[])

        with _mock_db(session, q):
            resp = client.post(
                f"{BASE}/reset-password",
                json={"token": "bad-tok", "password": "ValidPass1!"},
            )

        assert resp.status_code == 400
        assert "Invalid" in resp.json()["detail"]

    def test_400_when_token_expired(self):
        user = self._user_with_token(expired=True)
        session, q = _make_fluent_session(users=[user])

        with _mock_db(session, q):
            resp = client.post(
                f"{BASE}/reset-password",
                json={"token": "good-tok", "password": "ValidPass1!"},
            )

        assert resp.status_code == 400
        assert "expired" in resp.json()["detail"].lower()

    def test_400_when_no_expiry_in_profile(self):
        user = _db_user(profile_data={"password_reset_token": "tok-no-exp"})
        session, q = _make_fluent_session(users=[user])

        with _mock_db(session, q):
            resp = client.post(
                f"{BASE}/reset-password",
                json={"token": "tok-no-exp", "password": "ValidPass1!"},
            )

        assert resp.status_code == 400

    def test_400_when_malformed_expiry(self):
        user = _db_user(
            profile_data={
                "password_reset_token": "tok-bad-exp",
                "password_reset_expires": "not-a-date",
            }
        )
        session, q = _make_fluent_session(users=[user])

        with _mock_db(session, q):
            resp = client.post(
                f"{BASE}/reset-password",
                json={"token": "tok-bad-exp", "password": "ValidPass1!"},
            )

        assert resp.status_code == 400

    def test_profile_data_cleaned_after_successful_reset(self):
        user = self._user_with_token()
        session, q = _make_fluent_session(users=[user])

        with _mock_db(session, q):
            with patch("utils.security.hash_password", return_value="newhash"):
                client.post(
                    f"{BASE}/reset-password",
                    json={"token": "good-tok", "password": "NewPass1!"},
                )

        # Token should have been stripped from the profile
        assert "password_reset_token" not in (user.profile_data or {})


# ─── POST /change-password ────────────────────────────────────────────────────


class TestChangePassword:
    def test_voluntary_change_succeeds(self):
        db_user = _db_user(must_change_password=False)
        session, q = _make_fluent_session(first_result=db_user)

        with _auth():
            with _mock_db(session, q):
                with (
                    patch("utils.security.verify_password", return_value=True),
                    patch("utils.security.hash_password", return_value="newhash"),
                    patch("core.cache.user_cache"),
                ):
                    resp = client.post(
                        f"{BASE}/change-password",
                        json={"current_password": "OldPass1!", "new_password": "NewPass1!"},
                    )

        assert resp.status_code == 200
        assert "changed" in resp.json()["message"].lower()

    def test_forced_change_skips_current_password(self):
        db_user = _db_user(must_change_password=True)
        session, q = _make_fluent_session(first_result=db_user)

        with _auth():
            with _mock_db(session, q):
                with (
                    patch("utils.security.hash_password", return_value="newhash"),
                    patch("core.cache.user_cache"),
                ):
                    resp = client.post(
                        f"{BASE}/change-password",
                        json={"new_password": "NewPass1!"},
                    )

        assert resp.status_code == 200

    def test_400_when_new_password_missing(self):
        with _auth():
            resp = client.post(f"{BASE}/change-password", json={})
        assert resp.status_code == 400

    def test_400_when_new_password_too_short(self):
        with _auth():
            resp = client.post(
                f"{BASE}/change-password",
                json={"new_password": "short"},
            )
        assert resp.status_code == 400

    def test_400_when_current_password_missing_in_voluntary_mode(self):
        db_user = _db_user(must_change_password=False)
        session, q = _make_fluent_session(first_result=db_user)

        with _auth():
            with _mock_db(session, q):
                resp = client.post(
                    f"{BASE}/change-password",
                    json={"new_password": "NewPass1!"},
                )

        assert resp.status_code == 400
        assert "current_password" in resp.json()["detail"]

    def test_400_when_current_password_wrong(self):
        db_user = _db_user(must_change_password=False)
        session, q = _make_fluent_session(first_result=db_user)

        with _auth():
            with _mock_db(session, q):
                with patch("utils.security.verify_password", return_value=False):
                    resp = client.post(
                        f"{BASE}/change-password",
                        json={"current_password": "WrongPass1!", "new_password": "NewPass1!"},
                    )

        assert resp.status_code == 400
        assert "incorrect" in resp.json()["detail"].lower()

    def test_404_when_user_not_found(self):
        session, q = _make_fluent_session(first_result=None)

        with _auth():
            with _mock_db(session, q):
                resp = client.post(
                    f"{BASE}/change-password",
                    json={"current_password": "OldPass1!", "new_password": "NewPass1!"},
                )

        assert resp.status_code == 404
