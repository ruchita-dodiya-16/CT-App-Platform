"""
Unit tests for authentication service.
"""

import pytest

from database.models import User
from services.auth_service import AuthService, hash_password, verify_password


class TestPasswordHashing:
    """Test password hashing functionality."""

    def test_hash_password(self):
        """Test password hashing."""
        password = "SecurePassword123!"
        hashed = hash_password(password)

        assert hashed is not None
        assert hashed != password
        assert hashed.startswith("$2b$")  # bcrypt prefix

    def test_verify_password_correct(self):
        """Test password verification with correct password."""
        password = "SecurePassword123!"
        hashed = hash_password(password)

        assert verify_password(password, hashed) is True

    def test_verify_password_incorrect(self):
        """Test password verification with incorrect password."""
        password = "SecurePassword123!"
        wrong_password = "WrongPassword123!"
        hashed = hash_password(password)

        assert verify_password(wrong_password, hashed) is False

    def test_hash_different_each_time(self):
        """Test that same password produces different hashes."""
        password = "SecurePassword123!"
        hash1 = hash_password(password)
        hash2 = hash_password(password)

        assert hash1 != hash2
        assert verify_password(password, hash1)
        assert verify_password(password, hash2)


class TestUserCreation:
    """Test user creation functionality."""

    def test_create_user_with_password(self, db_session):
        """Test creating user with password."""
        email = "create_user_test@example.com"
        user_data = AuthService.create_user(
            email=email, user_name="New User", password="SecurePass123!", auth_provider="password"
        )

        assert user_data["email"] == email
        assert user_data["user_name"] == "New User"
        assert user_data["roles"] == []

        user = db_session.query(User).filter(User.email == email).first()
        assert user is not None
        assert user.password_hash is not None
        assert user.password_hash.startswith("$2b$")

    def test_create_user_duplicate_email(self, db_session, test_user):
        """Test creating user with duplicate email."""
        with pytest.raises(Exception):
            AuthService.create_user(email=test_user.email, user_name="Duplicate User", password="SecurePass123!")

    def test_create_user_with_custom_role(self, db_session):
        """default_role is ignored; platform roles removed."""
        user_data = AuthService.create_user(
            email="analyst_role_test@example.com",
            user_name="Security Analyst",
            password="SecurePass123!",
            default_role="SecurityAnalyst",
        )

        assert user_data["roles"] == []


class TestPasswordAuthentication:
    """Test password-based authentication."""

    def test_authenticate_valid_credentials(self, db_session, test_user):
        """Test authentication with valid credentials."""
        user_data = AuthService.authenticate_password(email=test_user.email, password="TestPass123!")

        assert user_data is not None
        assert user_data["email"] == test_user.email
        assert user_data["user_name"] == test_user.user_name
        assert "roles" in user_data

    def test_authenticate_invalid_password(self, db_session, test_user):
        """Test authentication with invalid password."""
        user_data = AuthService.authenticate_password(email=test_user.email, password="WrongPassword123!")

        assert user_data is None

    def test_authenticate_nonexistent_user(self, db_session):
        """Test authentication with nonexistent user."""
        user_data = AuthService.authenticate_password(email="nonexistent@example.com", password="AnyPassword123!")

        assert user_data is None

    def test_authenticate_inactive_user(self, db_session):
        """Test authentication with inactive user."""
        # Create inactive user
        user_data = AuthService.create_user(
            email="inactive@example.com", user_name="Inactive User", password="SecurePass123!"
        )

        # Deactivate user
        user = db_session.query(User).filter(User.email == "inactive@example.com").first()
        user.is_active = False
        db_session.commit()

        # Try to authenticate
        result = AuthService.authenticate_password(email="inactive@example.com", password="SecurePass123!")

        assert result is None


class TestOAuthUserManagement:
    """Test OAuth user creation and management."""

    def test_create_oauth_user(self, db_session):
        """Test creating OAuth user."""
        user_data = AuthService.get_or_create_oauth_user(
            email="oauth@example.com",
            user_name="OAuth User",
            provider="github",
            provider_user_id="12345",
            access_token="github_token_123",
            refresh_token=None,
            scopes="repo,user",
        )

        assert user_data["email"] == "oauth@example.com"
        assert user_data["provider"] == "github"
        assert user_data["roles"] == []

    def test_get_existing_oauth_user(self, db_session):
        """Test getting existing OAuth user."""
        # Create user first
        AuthService.get_or_create_oauth_user(
            email="oauth2@example.com",
            user_name="OAuth User 2",
            provider="google",
            provider_user_id="67890",
            access_token="google_token_123",
        )

        # Get same user again
        user_data = AuthService.get_or_create_oauth_user(
            email="oauth2@example.com",
            user_name="OAuth User 2",
            provider="google",
            provider_user_id="67890",
            access_token="google_token_456",  # New token
        )

        assert user_data["email"] == "oauth2@example.com"


class TestRoleManagement:
    """Legacy assign/remove are no-ops (platform roles removed)."""

    def test_assign_role(self, db_session, test_user):
        success = AuthService.assign_role(test_user.id, "SecurityAnalyst")
        assert success is True

    def test_assign_nonexistent_role(self, db_session, test_user):
        success = AuthService.assign_role(test_user.id, "NonexistentRole")
        assert success is True

    def test_assign_duplicate_role(self, db_session, test_user):
        AuthService.assign_role(test_user.id, "SecurityAnalyst")
        success = AuthService.assign_role(test_user.id, "SecurityAnalyst")
        assert success is True

    def test_remove_role(self, db_session, test_user):
        AuthService.assign_role(test_user.id, "SecurityAnalyst")
        success = AuthService.remove_role(test_user.id, "SecurityAnalyst")
        assert success is True


class TestUserRetrieval:
    """Test user retrieval methods."""

    def test_get_user_by_id(self, db_session, test_user):
        """Test getting user by ID."""
        user_data = AuthService.get_user_by_id(test_user.id)

        assert user_data is not None
        assert user_data["id"] == test_user.id
        assert user_data["email"] == test_user.email
        assert "roles" in user_data

    def test_get_user_by_id_nonexistent(self, db_session):
        """Test getting nonexistent user by ID."""
        user_data = AuthService.get_user_by_id(99999)

        assert user_data is None

    def test_get_user_by_email(self, db_session, test_user):
        """Test getting user by email."""
        user_data = AuthService.get_user_by_email(test_user.email)

        assert user_data is not None
        assert user_data["email"] == test_user.email
        assert "roles" in user_data

    def test_get_user_by_email_nonexistent(self, db_session):
        """Test getting nonexistent user by email."""
        user_data = AuthService.get_user_by_email("nonexistent@example.com")

        assert user_data is None


class TestTokenRetrieval:
    """Test OAuth token retrieval."""

    def test_get_user_token(self, db_session):
        """Test getting OAuth token for user."""
        # Create OAuth user
        user_data = AuthService.get_or_create_oauth_user(
            email="tokentest@example.com",
            user_name="Token Test",
            provider="github",
            provider_user_id="token123",
            access_token="test_token_123",
            refresh_token="refresh_token_123",
        )

        # Get token
        token_data = AuthService.get_user_token(user_data["id"], "github")

        assert token_data is not None
        assert "access_token" in token_data
        assert "refresh_token" in token_data

    def test_get_token_nonexistent_provider(self, db_session, test_user):
        """Test getting token for provider user doesn't have."""
        token_data = AuthService.get_user_token(test_user.id, "github")

        assert token_data is None


class TestLinkProviderToUser:
    """Test linking OAuth providers to existing users."""

    def test_link_provider_to_user_new_link(self, db_session, test_user):
        """Test linking a new provider to an existing user."""
        result = AuthService.link_provider_to_user(
            user_id=test_user.id,
            provider="github",
            provider_user_id="github123",
            access_token="test_access_token",
            refresh_token="test_refresh_token",
            scopes="repo user:email",
            provider_data={"login": "testuser"},
        )

        assert result is not None
        assert result["linked"] is True
        assert result["provider"] == "github"
        assert result["user_id"] == test_user.id
        assert result["provider_user_id"] == "github123"

    def test_link_provider_updates_existing(self, db_session, test_user):
        """Test that linking the same provider updates the existing link."""
        # First link
        AuthService.link_provider_to_user(
            user_id=test_user.id, provider="github", provider_user_id="github123", access_token="old_token"
        )

        # Update link
        result = AuthService.link_provider_to_user(
            user_id=test_user.id, provider="github", provider_user_id="github456", access_token="new_token"
        )

        assert result["linked"] is True
        assert result["provider_user_id"] == "github456"

        # Verify token was updated
        token_data = AuthService.get_user_token(test_user.id, "github")
        assert token_data is not None
        assert token_data["access_token"] == "new_token"

    def test_link_same_provider_account_to_multiple_users(self, db_session, test_user):
        """Test that the same provider account can be linked to multiple users.

        This allows scenarios like:
        - User A links their GitHub account
        - User B also links the SAME GitHub account
        Both users can access repositories through the same GitHub credentials.
        """
        # Create another user and link the provider to them
        other_user = AuthService.create_user(email="other@example.com", user_name="Other User", password="password123")
        AuthService.link_provider_to_user(
            user_id=other_user["id"],
            provider="github",
            provider_user_id="github999",
            access_token="token_for_other_user",
        )

        # Link the SAME provider_user_id to our test user - this should succeed
        result = AuthService.link_provider_to_user(
            user_id=test_user.id, provider="github", provider_user_id="github999", access_token="token_for_test_user"
        )

        assert result["linked"] is True
        assert result["provider_user_id"] == "github999"
        assert result["user_id"] == test_user.id

        # Verify both users have the same GitHub provider_user_id linked
        other_user_token = AuthService.get_user_token(other_user["id"], "github")
        test_user_token = AuthService.get_user_token(test_user.id, "github")

        assert other_user_token is not None
        assert test_user_token is not None
        # Each user has their own token (even though same provider account)
        assert other_user_token["access_token"] == "token_for_other_user"
        assert test_user_token["access_token"] == "token_for_test_user"

    def test_link_provider_nonexistent_user(self, db_session):
        """Test linking provider to nonexistent user fails."""
        with pytest.raises(ValueError) as exc_info:
            AuthService.link_provider_to_user(
                user_id=99999, provider="github", provider_user_id="github123", access_token="token"
            )

        assert "not found" in str(exc_info.value)

    def test_link_provider_preserves_user_email(self, db_session, test_user):
        """Test that linking a provider doesn't change the user's email."""
        original_email = test_user.email

        # Link provider (with different email in provider_data)
        AuthService.link_provider_to_user(
            user_id=test_user.id,
            provider="github",
            provider_user_id="github123",
            access_token="token",
            provider_data={"email": "different@github.com"},
        )

        # Verify user's email hasn't changed
        user_data = AuthService.get_user_by_id(test_user.id)
        assert user_data["email"] == original_email

    def test_link_multiple_providers(self, db_session, test_user):
        """Test linking multiple providers to the same user."""
        # Link GitHub
        AuthService.link_provider_to_user(
            user_id=test_user.id, provider="github", provider_user_id="github123", access_token="github_token"
        )

        # Link Azure DevOps
        AuthService.link_provider_to_user(
            user_id=test_user.id, provider="azure_devops", provider_user_id="ado456", access_token="ado_token"
        )

        # Verify both are linked
        github_token = AuthService.get_user_token(test_user.id, "github")
        ado_token = AuthService.get_user_token(test_user.id, "azure_devops")

        assert github_token is not None
        assert github_token["access_token"] == "github_token"
        assert ado_token is not None
        assert ado_token["access_token"] == "ado_token"
