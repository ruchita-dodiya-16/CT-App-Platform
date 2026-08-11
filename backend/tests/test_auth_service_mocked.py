"""Mock-based tests for services/auth_service.py — no live DB required."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_session():
    """Return a (session_mock, query_mock) pair with common fluent chain stubs."""
    session = MagicMock()
    q = MagicMock()
    session.query.return_value = q
    q.filter.return_value = q
    q.filter_by.return_value = q
    q.first.return_value = None
    q.all.return_value = []
    return session, q


def _patch_session(session):
    return patch("services.auth_service.get_session", return_value=session)


# ---------------------------------------------------------------------------
# hash_password / verify_password  (pure functions, no DB)
# ---------------------------------------------------------------------------


class TestPasswordHelpers:
    def test_hash_and_verify_roundtrip(self):
        from services.auth_service import hash_password, verify_password

        hashed = hash_password("MySecret1!")
        assert verify_password("MySecret1!", hashed) is True

    def test_wrong_password_fails(self):
        from services.auth_service import hash_password, verify_password

        hashed = hash_password("correct")
        assert verify_password("wrong", hashed) is False


# ---------------------------------------------------------------------------
# AuthService.get_user_by_id
# ---------------------------------------------------------------------------


class TestGetUserById:
    def test_returns_none_when_not_found(self):
        from core.cache import user_cache
        from services.auth_service import AuthService

        user_cache.delete("user:999")
        session, q = _mock_session()
        q.first.return_value = None
        with _patch_session(session):
            result = AuthService.get_user_by_id(999)
        assert result is None

    def test_returns_user_dict_when_found(self):
        from core.cache import user_cache
        from services.auth_service import AuthService

        user_cache.delete("user:1")
        mock_user = MagicMock()
        mock_user.id = 1
        mock_user.email = "a@b.com"
        mock_user.user_name = "alice"
        mock_user.auth_provider = "password"
        mock_user.is_active = True
        mock_user.is_verified = False
        mock_user.profile_data = {}

        session, q = _mock_session()
        q.first.return_value = mock_user
        with _patch_session(session):
            result = AuthService.get_user_by_id(1)
        assert result["email"] == "a@b.com"
        assert result["id"] == 1

    def test_serves_from_cache_on_second_call(self):
        from core.cache import user_cache
        from services.auth_service import AuthService

        user_cache.delete("user:42")
        mock_user = MagicMock()
        mock_user.id = 42
        mock_user.email = "cached@example.com"
        mock_user.user_name = "cached"
        mock_user.auth_provider = "password"
        mock_user.is_active = True
        mock_user.is_verified = True
        mock_user.profile_data = {}

        session, q = _mock_session()
        q.first.return_value = mock_user
        with _patch_session(session):
            AuthService.get_user_by_id(42)
            result = AuthService.get_user_by_id(42)
        assert result["email"] == "cached@example.com"
        # Only one DB hit expected
        assert session.query.call_count == 1


# ---------------------------------------------------------------------------
# AuthService.get_user_by_email
# ---------------------------------------------------------------------------


class TestGetUserByEmail:
    def test_returns_none_when_not_found(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.first.return_value = None
        with _patch_session(session):
            result = AuthService.get_user_by_email("nope@example.com")
        assert result is None

    def test_returns_user_dict_when_found(self):
        from services.auth_service import AuthService

        mock_user = MagicMock()
        mock_user.id = 2
        mock_user.email = "bob@example.com"
        mock_user.user_name = "bob"
        mock_user.auth_provider = "google"
        mock_user.is_active = True
        mock_user.is_verified = True

        session, q = _mock_session()
        q.first.return_value = mock_user
        with _patch_session(session):
            result = AuthService.get_user_by_email("bob@example.com")
        assert result["email"] == "bob@example.com"


# ---------------------------------------------------------------------------
# AuthService.authenticate_password
# ---------------------------------------------------------------------------


class TestAuthenticatePassword:
    def test_returns_none_when_user_not_found(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.first.return_value = None
        with _patch_session(session):
            result = AuthService.authenticate_password("x@x.com", "pass")
        assert result is None

    def test_returns_none_when_no_password_hash(self):
        from services.auth_service import AuthService

        mock_user = MagicMock()
        mock_user.password_hash = None

        session, q = _mock_session()
        q.first.return_value = mock_user
        with _patch_session(session):
            result = AuthService.authenticate_password("x@x.com", "pass")
        assert result is None

    def test_returns_none_when_wrong_password(self):
        from services.auth_service import AuthService, hash_password

        mock_user = MagicMock()
        mock_user.password_hash = hash_password("correct_password")

        session, q = _mock_session()
        q.first.return_value = mock_user
        with _patch_session(session):
            result = AuthService.authenticate_password("x@x.com", "wrong")
        assert result is None

    def test_returns_user_dict_on_success(self):
        from services.auth_service import AuthService, hash_password

        mock_user = MagicMock()
        mock_user.id = 3
        mock_user.email = "carol@example.com"
        mock_user.user_name = "carol"
        mock_user.password_hash = hash_password("secret123")

        session, q = _mock_session()
        q.first.return_value = mock_user
        with _patch_session(session):
            result = AuthService.authenticate_password("carol@example.com", "secret123")
        assert result is not None
        assert result["email"] == "carol@example.com"


# ---------------------------------------------------------------------------
# AuthService.create_user
# ---------------------------------------------------------------------------


class TestCreateUser:
    def test_raises_when_email_already_exists(self):
        from services.auth_service import AuthService

        existing = MagicMock()
        session, q = _mock_session()
        q.first.return_value = existing  # existing user found
        with _patch_session(session):
            with pytest.raises(ValueError, match="already exists"):
                AuthService.create_user(email="dup@x.com", user_name="dup")

    def test_creates_user_successfully(self):
        from services.auth_service import AuthService

        new_user = MagicMock()
        new_user.id = 10
        new_user.email = "new@x.com"
        new_user.user_name = "newuser"

        session, q = _mock_session()
        # First call (duplicate check) returns None; flush sets user attributes
        q.first.return_value = None
        session.flush.side_effect = lambda: None
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.AuthService._provision_personal_org"):
                with patch("services.auth_service.User") as MockUser:
                    instance = MagicMock()
                    instance.id = 10
                    instance.email = "new@x.com"
                    instance.user_name = "newuser"
                    MockUser.return_value = instance
                    result = AuthService.create_user(email="new@x.com", user_name="newuser", password="Pass123!")
        assert result["email"] == "new@x.com"


# ---------------------------------------------------------------------------
# AuthService.get_user_token
# ---------------------------------------------------------------------------


class TestGetUserToken:
    def test_returns_none_when_no_auth_account(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.first.return_value = None
        with _patch_session(session):
            result = AuthService.get_user_token(user_id=1, provider="github")
        assert result is None

    def test_returns_decrypted_token(self):
        from services.auth_service import AuthService

        mock_acc = MagicMock()
        mock_acc.access_token = "enc_access"
        mock_acc.refresh_token = "enc_refresh"
        mock_acc.scopes = "repo"
        mock_acc.token_expires_at = None

        session, q = _mock_session()
        q.first.return_value = mock_acc

        with _patch_session(session):
            with patch("services.auth_service.TokenService.decrypt_token", side_effect=lambda t: f"dec_{t}"):
                result = AuthService.get_user_token(user_id=1, provider="github")
        assert result["access_token"] == "dec_enc_access"
        assert result["refresh_token"] == "dec_enc_refresh"

    def test_returns_raw_token_when_decrypt_fails(self):
        from services.auth_service import AuthService

        mock_acc = MagicMock()
        mock_acc.access_token = "raw_token"
        mock_acc.refresh_token = None
        mock_acc.scopes = "read"
        mock_acc.token_expires_at = None

        session, q = _mock_session()
        q.first.return_value = mock_acc

        with _patch_session(session):
            with patch("services.auth_service.TokenService.decrypt_token", side_effect=Exception("fail")):
                result = AuthService.get_user_token(user_id=1, provider="github")
        assert result["access_token"] == "raw_token"
        assert result["refresh_token"] is None


# ---------------------------------------------------------------------------
# AuthService.link_provider_to_user
# ---------------------------------------------------------------------------


class TestLinkProviderToUser:
    def test_raises_when_user_not_found(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.first.return_value = None  # user lookup fails
        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                with pytest.raises(ValueError, match="not found"):
                    AuthService.link_provider_to_user(
                        user_id=999,
                        provider="github",
                        provider_user_id="gh123",
                    )

    def test_creates_new_link_when_none_exists(self):
        from services.auth_service import AuthService

        mock_user = MagicMock(id=5)
        mock_acc = MagicMock()
        mock_acc.id = 1
        mock_acc.user_id = 5
        mock_acc.provider = "github"
        mock_acc.provider_user_id = "gh123"
        mock_acc.scopes = "repo"
        mock_acc.token_expires_at = None

        session, q = _mock_session()
        # First query = user; second = no existing auth account
        q.first.side_effect = [mock_user, None]
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                with patch("services.auth_service.AuthAccount") as MockAcc:
                    MockAcc.return_value = mock_acc
                    result = AuthService.link_provider_to_user(
                        user_id=5,
                        provider="github",
                        provider_user_id="gh123",
                        access_token="tok",
                    )
        assert result["linked"] is True

    def test_updates_existing_link(self):
        from services.auth_service import AuthService

        mock_user = MagicMock(id=5)
        mock_existing = MagicMock()
        mock_existing.id = 1
        mock_existing.user_id = 5
        mock_existing.provider = "github"
        mock_existing.provider_user_id = "gh123"
        mock_existing.scopes = "repo"
        mock_existing.token_expires_at = None

        session, q = _mock_session()
        q.first.side_effect = [mock_user, mock_existing]
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                result = AuthService.link_provider_to_user(
                    user_id=5,
                    provider="github",
                    provider_user_id="gh123",
                    access_token="new_token",
                )
        assert result["linked"] is True
        assert mock_existing.access_token == "enc"


# ---------------------------------------------------------------------------
# AuthService.get_linked_providers
# ---------------------------------------------------------------------------


class TestGetLinkedProviders:
    def test_returns_empty_list_when_no_accounts(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.all.return_value = []
        with _patch_session(session):
            result = AuthService.get_linked_providers(user_id=1)
        assert result == []

    def test_returns_provider_list(self):
        from services.auth_service import AuthService

        acc = MagicMock()
        acc.provider = "github"
        acc.provider_user_id = "gh42"
        acc.scopes = "repo"
        acc.created_at = None
        acc.last_sync = None
        acc.access_token = "enc"
        acc.refresh_token = None
        acc.token_expires_at = None

        session, q = _mock_session()
        q.all.return_value = [acc]
        with _patch_session(session):
            result = AuthService.get_linked_providers(user_id=1)
        assert len(result) == 1
        assert result[0]["provider"] == "github"


# ---------------------------------------------------------------------------
# AuthService.unlink_provider
# ---------------------------------------------------------------------------


class TestUnlinkProvider:
    def test_raises_when_not_linked(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.first.return_value = None
        with _patch_session(session):
            with pytest.raises(ValueError, match="not linked"):
                AuthService.unlink_provider(user_id=1, provider="github")

    def test_unlinks_successfully(self):
        from services.auth_service import AuthService

        mock_acc = MagicMock()
        mock_acc.provider = "github"
        mock_acc.provider_user_id = "gh1"

        session, q = _mock_session()
        q.first.return_value = mock_acc
        with _patch_session(session):
            result = AuthService.unlink_provider(user_id=1, provider="github")
        assert result["unlinked"] is True
        session.delete.assert_called_once_with(mock_acc)


# ---------------------------------------------------------------------------
# AuthService.get_user_by_provider
# ---------------------------------------------------------------------------


class TestGetUserByProvider:
    def test_returns_none_when_no_auth_account(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.first.return_value = None
        with _patch_session(session):
            result = AuthService.get_user_by_provider("github", "gh999")
        assert result is None

    def test_returns_none_when_user_not_found(self):
        from services.auth_service import AuthService

        mock_acc = MagicMock(user_id=99)
        session, q = _mock_session()
        q.first.side_effect = [mock_acc, None]  # auth account found, user not found
        with _patch_session(session):
            result = AuthService.get_user_by_provider("github", "gh999")
        assert result is None

    def test_returns_user_dict_when_found(self):
        from services.auth_service import AuthService

        mock_acc = MagicMock(user_id=7)
        mock_user = MagicMock()
        mock_user.id = 7
        mock_user.email = "dave@x.com"
        mock_user.user_name = "dave"
        mock_user.auth_provider = "github"
        mock_user.is_active = True
        mock_user.is_verified = True

        session, q = _mock_session()
        q.first.side_effect = [mock_acc, mock_user]
        with _patch_session(session):
            result = AuthService.get_user_by_provider("github", "gh7")
        assert result["email"] == "dave@x.com"


# ---------------------------------------------------------------------------
# AuthService.assign_role / remove_role (no-op stubs)
# ---------------------------------------------------------------------------


class TestRoleStubs:
    def test_assign_role_returns_true(self):
        from services.auth_service import AuthService

        assert AuthService.assign_role(user_id=1, role_name="admin") is True

    def test_remove_role_returns_true(self):
        from services.auth_service import AuthService

        assert AuthService.remove_role(user_id=1, role_name="admin") is True


# ---------------------------------------------------------------------------
# AuthService.get_or_create_oauth_user
# ---------------------------------------------------------------------------


class TestGetOrCreateOauthUser:
    def test_updates_existing_user_with_existing_auth_account(self):
        from services.auth_service import AuthService

        mock_user = MagicMock()
        mock_user.id = 1
        mock_user.email = "a@b.com"
        mock_user.user_name = "alice"
        mock_acc = MagicMock()

        session, q = _mock_session()
        q.first.side_effect = [mock_user, mock_acc]  # user found, auth_account found
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                result = AuthService.get_or_create_oauth_user(
                    email="a@b.com",
                    user_name="alice",
                    provider="github",
                    provider_user_id="gh1",
                    access_token="tok",
                )
        assert result["email"] == "a@b.com"

    def test_creates_auth_account_for_user_without_one(self):
        from services.auth_service import AuthService

        mock_user = MagicMock()
        mock_user.id = 2
        mock_user.email = "b@b.com"
        mock_user.user_name = "bob"

        session, q = _mock_session()
        q.first.side_effect = [mock_user, None]  # user found, no auth_account
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                with patch("services.auth_service.AuthAccount"):
                    result = AuthService.get_or_create_oauth_user(
                        email="b@b.com",
                        user_name="bob",
                        provider="google",
                        provider_user_id="g2",
                        access_token="tok",
                    )
        assert result["email"] == "b@b.com"

    def test_creates_new_user_when_email_not_found(self):
        from services.auth_service import AuthService

        new_user = MagicMock()
        new_user.id = 3
        new_user.email = "new@b.com"
        new_user.user_name = "newuser"
        new_user.auth_provider = "github"

        session, q = _mock_session()
        q.first.return_value = None  # no user with this email
        session.flush.return_value = None
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                with patch("services.auth_service.User") as MockUser:
                    MockUser.return_value = new_user
                    with patch("services.auth_service.AuthAccount"):
                        with patch("services.auth_service.AuthService._provision_personal_org"):
                            result = AuthService.get_or_create_oauth_user(
                                email="new@b.com",
                                user_name="newuser",
                                provider="github",
                                provider_user_id="gh3",
                            )
        assert result["email"] == "new@b.com"


# ---------------------------------------------------------------------------
# AuthService.link_or_update_auth_account
# ---------------------------------------------------------------------------


class TestLinkOrUpdateAuthAccount:
    def test_raises_when_user_not_found(self):
        from services.auth_service import AuthService

        session, q = _mock_session()
        q.first.return_value = None
        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                with pytest.raises((ValueError, Exception)):
                    AuthService.link_or_update_auth_account(
                        user_id=999,
                        email="x@x.com",
                        user_name="x",
                        provider="github",
                        provider_user_id="gh1",
                        access_token="tok",
                    )

    def test_updates_existing_auth_account(self):
        from services.auth_service import AuthService

        mock_user = MagicMock()
        mock_user.id = 5
        mock_user.user_name = "alice"
        mock_acc = MagicMock()
        mock_acc.id = 1
        mock_acc.user_id = 5
        mock_acc.provider = "github"
        mock_acc.provider_user_id = "gh1"
        mock_acc.scopes = "repo"
        mock_acc.token_expires_at = None

        session, q = _mock_session()
        q.first.side_effect = [mock_user, mock_acc]
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                result = AuthService.link_or_update_auth_account(
                    user_id=5,
                    email="a@b.com",
                    user_name="alice",
                    provider="github",
                    provider_user_id="gh1",
                    access_token="tok",
                )
        assert result["provider"] == "github"

    def test_creates_new_auth_account_when_none_exists(self):  # noqa: E501
        from services.auth_service import AuthService

        mock_user = MagicMock()
        mock_user.id = 6
        mock_user.user_name = "charlie"
        new_acc = MagicMock()
        new_acc.id = 10
        new_acc.user_id = 6
        new_acc.provider = "google"
        new_acc.provider_user_id = "g1"
        new_acc.scopes = "profile"
        new_acc.token_expires_at = None

        session, q = _mock_session()
        q.first.side_effect = [mock_user, None]  # user found, no auth_account
        session.commit.return_value = None
        session.refresh.side_effect = lambda obj: None

        with _patch_session(session):
            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                with patch("services.auth_service.AuthAccount") as MockAcc:
                    MockAcc.return_value = new_acc
                    result = AuthService.link_or_update_auth_account(
                        user_id=6,
                        email="c@b.com",
                        user_name="charlie",
                        provider="google",
                        provider_user_id="g1",
                        access_token="tok",
                    )
        assert result["provider"] == "google"


# ---------------------------------------------------------------------------
# AuthService.get_user_token_fresh  (async)
# ---------------------------------------------------------------------------


class TestGetUserTokenFresh:
    @pytest.mark.asyncio
    async def test_returns_none_when_no_basic_token(self):
        from services.auth_service import AuthService

        with patch.object(AuthService, "get_user_token", return_value=None):
            result = await AuthService.get_user_token_fresh(user_id=1, provider="github")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_token_when_no_provider_registered(self):
        from services.auth_service import AuthService

        basic = {"access_token": "tok", "refresh_token": None, "scopes": "repo", "expires_at": None}
        with patch.object(AuthService, "get_user_token", return_value=basic):
            with patch("services.auth_service.OAuthProviderRegistry.get", return_value=None):
                with patch("services.auth_service.TokenService.is_token_expired", return_value=False):
                    result = await AuthService.get_user_token_fresh(user_id=1, provider="github")
        assert result["supports_refresh"] is False
        assert result["refreshed"] is False

    @pytest.mark.asyncio
    async def test_returns_token_when_provider_has_no_refresh(self):
        from services.auth_service import AuthService

        basic = {"access_token": "tok", "refresh_token": None, "scopes": "repo", "expires_at": None}
        provider_obj = MagicMock()
        provider_obj.supports_refresh = False

        with patch.object(AuthService, "get_user_token", return_value=basic):
            with patch("services.auth_service.OAuthProviderRegistry.get", return_value=provider_obj):
                with patch("services.auth_service.TokenService.is_token_expired", return_value=False):
                    result = await AuthService.get_user_token_fresh(user_id=1, provider="github")
        assert result["supports_refresh"] is False

    @pytest.mark.asyncio
    async def test_returns_expired_when_provider_has_no_refresh_and_expired(self):
        from services.auth_service import AuthService

        basic = {"access_token": "tok", "refresh_token": None, "scopes": "repo", "expires_at": None}
        provider_obj = MagicMock()
        provider_obj.supports_refresh = False

        with patch.object(AuthService, "get_user_token", return_value=basic):
            with patch("services.auth_service.OAuthProviderRegistry.get", return_value=provider_obj):
                with patch("services.auth_service.TokenService.is_token_expired", return_value=True):
                    result = await AuthService.get_user_token_fresh(user_id=1, provider="github")
        assert result["expired"] is True
        assert result["refreshed"] is False

    @pytest.mark.asyncio
    async def test_returns_token_when_not_expired_and_has_refresh_support(self):
        from services.auth_service import AuthService

        basic = {"access_token": "tok", "refresh_token": "ref", "scopes": "repo", "expires_at": None}
        provider_obj = MagicMock()
        provider_obj.supports_refresh = True

        with patch.object(AuthService, "get_user_token", return_value=basic):
            with patch("services.auth_service.OAuthProviderRegistry.get", return_value=provider_obj):
                with patch("services.auth_service.TokenService.is_token_expired", return_value=False):
                    result = await AuthService.get_user_token_fresh(user_id=1, provider="github")
        assert result["supports_refresh"] is True
        assert result["refreshed"] is False

    @pytest.mark.asyncio
    async def test_refreshes_token_when_expired(self):
        from services.auth_service import AuthService

        basic = {"access_token": "old_tok", "refresh_token": "ref", "scopes": "repo", "expires_at": None}
        provider_obj = MagicMock()
        provider_obj.supports_refresh = True
        refresh_result = {"refreshed": True, "access_token": "new_tok", "refresh_token": "new_ref"}

        session, q = _mock_session()
        q.first.return_value = MagicMock()  # auth account for updating

        with patch.object(AuthService, "get_user_token", return_value=basic):
            with patch("services.auth_service.OAuthProviderRegistry.get", return_value=provider_obj):
                with patch("services.auth_service.TokenService.is_token_expired", return_value=True):
                    with patch("services.auth_service.TokenService.ensure_fresh_token", return_value=refresh_result):
                        with _patch_session(session):
                            with patch("services.auth_service.TokenService.encrypt_token", return_value="enc"):
                                result = await AuthService.get_user_token_fresh(user_id=1, provider="github")
        assert result["access_token"] == "new_tok"
        assert result["refreshed"] is True
