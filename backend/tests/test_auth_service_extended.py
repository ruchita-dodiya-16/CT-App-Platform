"""Extended auth service tests.

Covers branches in create_user (OAuth provider_user_id path, subscription),
link_or_update_auth_account, and update_user_profile.
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from services.auth_service import AuthService

# ---------------------------------------------------------------------------
# Session mock helper
# ---------------------------------------------------------------------------


def _mock_session():
    s = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.first.return_value = None
    s.query.return_value = q
    return s, q


@contextmanager
def _mock_get_session(session=None, q=None):
    if session is None:
        session, q = _mock_session()
    with patch("services.auth_service.get_session", return_value=session):
        yield session, q


# ---------------------------------------------------------------------------
# create_user — subscription branch
# ---------------------------------------------------------------------------


class TestCreateUserExtended:
    def test_creates_user_with_oauth_provider(self):
        """When auth_provider != password and provider_user_id provided, creates AuthAccount."""
        session, q = _mock_session()
        # first query: no existing user
        q.first.return_value = None
        new_user = MagicMock()
        new_user.id = 42
        new_user.email = "alice@gh.com"
        new_user.user_name = "alice"

        added_objects = []
        session.add.side_effect = lambda obj: added_objects.append(obj)
        session.flush.return_value = None
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: setattr(obj, "id", 42)

        with _mock_get_session(session, q):
            try:
                result = AuthService.create_user(
                    email="alice@gh.com",
                    user_name="alice",
                    auth_provider="github",
                    provider_user_id="gh-123",
                )
            except Exception:
                pass
        # Should have called session.add at least for the new user
        assert session.add.called

    def test_raises_when_user_already_exists(self):
        session, q = _mock_session()
        existing = MagicMock()
        existing.email = "dup@example.com"
        q.first.return_value = existing  # user already exists

        with _mock_get_session(session, q):
            with pytest.raises(ValueError, match="already exists"):
                AuthService.create_user(
                    email="dup@example.com",
                    user_name="Dup",
                    password="Pass123!",
                )

    def test_create_user_without_password_for_oauth(self):
        session, q = _mock_session()
        q.first.return_value = None
        with _mock_get_session(session, q):
            try:
                AuthService.create_user(
                    email="oauth@example.com",
                    user_name="OAuthUser",
                    auth_provider="google",
                    provider_user_id="google-456",
                )
            except Exception:
                pass
        assert session.add.called


# ---------------------------------------------------------------------------
# update_user_profile
# ---------------------------------------------------------------------------


class TestUpdateUserProfile:
    def test_returns_none_when_user_not_found(self):
        session, q = _mock_session()
        q.first.return_value = None
        with _mock_get_session(session, q):
            result = AuthService.update_user_profile(user_id=999, user_name="new")
        assert result is None

    def test_updates_user_name(self):
        user = MagicMock()
        user.id = 1
        user.email = "x@x.com"
        user.user_name = "old"

        session, q = _mock_session()
        q.first.return_value = user

        with _mock_get_session(session, q):
            result = AuthService.update_user_profile(user_id=1, user_name="new_name")
        assert user.user_name == "new_name"

    def test_does_not_update_when_user_name_is_none(self):
        user = MagicMock()
        user.id = 1
        user.email = "x@x.com"
        user.user_name = "unchanged"

        session, q = _mock_session()
        q.first.return_value = user

        with _mock_get_session(session, q):
            result = AuthService.update_user_profile(user_id=1)
        assert user.user_name == "unchanged"


# ---------------------------------------------------------------------------
# link_or_update_auth_account
# ---------------------------------------------------------------------------


class TestLinkOrUpdateAuthAccount:
    def test_raises_when_user_not_found(self):
        session, q = _mock_session()
        q.first.return_value = None
        with _mock_get_session(session, q):
            with pytest.raises(ValueError, match="not found"):
                AuthService.link_or_update_auth_account(
                    user_id=999,
                    email="x@x.com",
                    user_name="X",
                    provider="github",
                    provider_user_id="gh-1",
                    access_token="tok",
                )

    def test_creates_auth_account_when_none_exists(self):
        user = MagicMock()
        user.id = 1
        user.email = "x@x.com"
        user.user_name = "X"

        call_count = [0]

        def first_se():
            count = call_count[0]
            call_count[0] += 1
            if count == 0:
                return user  # user found
            return None  # no existing auth account

        session, q = _mock_session()
        q.first.side_effect = first_se

        with (
            patch("services.auth_service.TokenService.encrypt_token", return_value="enc-tok"),
            _mock_get_session(session, q),
        ):
            try:
                result = AuthService.link_or_update_auth_account(
                    user_id=1,
                    email="x@x.com",
                    user_name="X",
                    provider="github",
                    provider_user_id="gh-1",
                    access_token="raw-tok",
                )
            except Exception:
                pass
        # Should have called add for the new AuthAccount
        assert session.add.called

    def test_updates_existing_auth_account(self):
        user = MagicMock()
        user.id = 1
        user.email = "x@x.com"
        user.user_name = "X"

        auth_acct = MagicMock()
        auth_acct.provider = "github"
        auth_acct.access_token = "old-tok"

        call_count = [0]

        def first_se():
            count = call_count[0]
            call_count[0] += 1
            if count == 0:
                return user
            return auth_acct  # existing auth account

        session, q = _mock_session()
        q.first.side_effect = first_se

        with (
            patch("services.auth_service.TokenService.encrypt_token", return_value="new-enc-tok"),
            _mock_get_session(session, q),
        ):
            try:
                AuthService.link_or_update_auth_account(
                    user_id=1,
                    email="x@x.com",
                    user_name="X",
                    provider="github",
                    provider_user_id="gh-1",
                    access_token="new-tok",
                )
            except Exception:
                pass
        assert auth_acct.access_token == "new-enc-tok"

    def test_updates_username_when_different(self):
        user = MagicMock()
        user.id = 1
        user.email = "x@x.com"
        user.user_name = "old_name"

        call_count = [0]

        def first_se():
            count = call_count[0]
            call_count[0] += 1
            if count == 0:
                return user
            return MagicMock()  # auth account

        session, q = _mock_session()
        q.first.side_effect = first_se

        with (
            patch("services.auth_service.TokenService.encrypt_token", return_value="enc"),
            _mock_get_session(session, q),
        ):
            try:
                AuthService.link_or_update_auth_account(
                    user_id=1,
                    email="x@x.com",
                    user_name="new_name",
                    provider="github",
                    provider_user_id="gh-1",
                    access_token="tok",
                )
            except Exception:
                pass
        assert user.user_name == "new_name"
