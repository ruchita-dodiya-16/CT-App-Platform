"""
Unified authentication service with password hashing and OAuth support.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Optional

from passlib.context import CryptContext
from sqlalchemy.orm import Session

from core.cache import user_cache
from database.db import SessionLocal
from database.models.auth_models import AuthAccount
from database.models.user_models import User
from services.oauth_providers import OAuthProviderRegistry
from services.token_service import TokenService

# Password hashing context
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """Hash a password using bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    return pwd_context.verify(plain_password, hashed_password)


def get_session() -> Session:
    """Get a new database session."""
    return SessionLocal()


class AuthService:
    """Centralized authentication service."""

    @staticmethod
    def _provision_personal_org(user_id: int, user_name: str, email: str):
        """
        Auto-create a personal workspace org for a new user so
        governance, hooks, and policies are available immediately.
        """
        import logging
        import re

        from services.organization_service import OrganizationService

        logger = logging.getLogger(__name__)
        name = user_name or email.split("@")[0]
        slug = re.sub(r"[^a-z0-9-]", "-", name.lower())[:80]
        slug = re.sub(r"-+", "-", slug).strip("-") or "user"
        slug = f"{slug}-personal"

        try:
            org = OrganizationService.create_organization(
                name=f"{name}'s Workspace",
                slug=slug,
                owner_user_id=user_id,
                subscription_tier="free",
            )
            logger.info(
                "Auto-created personal org id=%s for user=%s",
                org.id,
                user_id,
            )
        except Exception as exc:
            logger.warning(
                "Could not auto-create org for user=%s: %s",
                user_id,
                exc,
            )

    @staticmethod
    def create_user(
        email: str,
        user_name: str,
        password: Optional[str] = None,
        auth_provider: str = "password",
        provider_user_id: Optional[str] = None,
        provider_data: Optional[Dict[str, Any]] = None,
        default_role: str = "Default Role",
    ) -> Dict[str, Any]:
        """
        Create a new user with optional password or OAuth provider.

        Args:
            email: User email
            user_name: Display name
            password: Plain password (will be hashed) or None for OAuth
            auth_provider: 'password', 'github', 'google', etc.
            provider_user_id: External provider user ID
            provider_data: Additional provider metadata
            default_role: Default role to assign (default: Viewer)

        Returns:
            Dict with user info: {id, email, user_name, roles}
        """
        session = get_session()
        try:
            # Check if user already exists
            existing = session.query(User).filter(User.email == email).first()
            if existing:
                raise ValueError(f"User with email {email} already exists")

            # Create user
            password_hash = hash_password(password) if password else None
            new_user = User(
                email=email,
                user_name=user_name,
                password_hash=password_hash,
                auth_provider=auth_provider,
                is_active=True,
                is_verified=False,
                profile_data={},
            )
            session.add(new_user)
            session.flush()  # Get user ID

            # Platform-level roles removed; org RBAC is enforced via OrgMember.

            # Create auth account if OAuth provider
            if auth_provider != "password" and provider_user_id:
                auth_account = AuthAccount(
                    user_id=new_user.id,
                    provider=auth_provider,
                    provider_user_id=provider_user_id,
                    provider_data=provider_data or {},
                )
                session.add(auth_account)

            # Assign free trial subscription
            try:
                from database.models.subscription_models import SubscriptionPlan, UserSubscription

                free_plan = session.query(SubscriptionPlan).filter(SubscriptionPlan.plan_type == "free").first()
                if free_plan:
                    user_sub = UserSubscription(
                        user_id=new_user.id,
                        plan_id=free_plan.id,
                        status="active",
                        billing_cycle="monthly",
                    )
                    session.add(user_sub)
            except Exception:
                pass  # Subscription tables may not exist yet

            session.commit()
            session.refresh(new_user)

            AuthService._provision_personal_org(
                new_user.id,
                new_user.user_name,
                new_user.email,
            )

            return {
                "id": new_user.id,
                "email": new_user.email,
                "user_name": new_user.user_name,
                "roles": [],
            }
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def authenticate_password(email: str, password: str) -> Optional[Dict[str, Any]]:
        """
        Authenticate user with email and password.

        Returns:
            User dict if successful, None otherwise
        """
        session = get_session()
        try:
            user = (
                session.query(User)
                .filter(
                    User.email == email,
                    User.is_active == True,  # noqa: E712
                )
                .first()
            )

            if not user or not user.password_hash:
                return None

            if not verify_password(password, user.password_hash):
                return None

            return {
                "id": user.id,
                "email": user.email,
                "user_name": user.user_name,
                "roles": [],
                "provider": "password",
                "must_change_password": bool(getattr(user, "must_change_password", False)),
            }
        finally:
            session.close()

    @staticmethod
    def get_or_create_oauth_user(
        email: str,
        user_name: str,
        provider: str,
        provider_user_id: str,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        scopes: Optional[str] = None,
        provider_data: Optional[Dict[str, Any]] = None,
        expires_in: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get existing user or create new one for OAuth login.

        Resolution order (EMAIL-FIRST approach):
        1. Find User by provider's email → login as that user
        2. If no user with that email → create new user with provider's email

        The same provider account (provider_user_id) can be linked to multiple
        platform users. Each user identified by their email can independently
        link the same GitHub/Google/etc account.

        Returns:
            User dict with roles
        """
        session = get_session()
        try:
            # STEP 1: Find user by provider's email (EMAIL-FIRST approach)
            user = session.query(User).filter(User.email == email).first()

            if user:
                # User exists with this email - check if they have this provider linked
                auth_account = (
                    session.query(AuthAccount)
                    .filter(AuthAccount.user_id == user.id, AuthAccount.provider == provider)
                    .first()
                )

                # Calculate token expiration
                token_expires_at = None
                if expires_in is not None:
                    try:
                        token_expires_at = datetime.now(UTC) + timedelta(seconds=int(expires_in))
                    except Exception:
                        pass

                if auth_account:
                    # Update existing auth account for this user+provider
                    auth_account.provider_user_id = str(provider_user_id)
                    auth_account.access_token = TokenService.encrypt_token(access_token) if access_token else None
                    auth_account.refresh_token = TokenService.encrypt_token(refresh_token) if refresh_token else None
                    auth_account.scopes = scopes
                    auth_account.provider_data = provider_data or {}
                    auth_account.last_sync = datetime.now(UTC)
                    if token_expires_at:
                        auth_account.token_expires_at = token_expires_at
                else:
                    # Create new auth account linking this provider to existing user
                    encrypted_access = TokenService.encrypt_token(access_token)
                    encrypted_refresh = TokenService.encrypt_token(refresh_token) if refresh_token else None
                    auth_account = AuthAccount(
                        user_id=user.id,
                        provider=provider,
                        provider_user_id=str(provider_user_id),
                        access_token=encrypted_access,
                        refresh_token=encrypted_refresh,
                        scopes=scopes,
                        provider_data=provider_data or {},
                        last_sync=datetime.now(UTC),
                        token_expires_at=token_expires_at,
                    )
                    session.add(auth_account)

                session.commit()
            else:
                # STEP 2: No user with this email - create new user
                user = User(
                    email=email,
                    user_name=user_name,
                    auth_provider=provider,
                    is_active=True,
                    is_verified=True,  # OAuth emails are pre-verified
                    profile_data={},
                )
                session.add(user)
                session.flush()

                # Assign free trial subscription
                try:
                    from database.models.subscription_models import SubscriptionPlan, UserSubscription

                    free_plan = session.query(SubscriptionPlan).filter(SubscriptionPlan.plan_type == "free").first()
                    if free_plan:
                        user_sub = UserSubscription(
                            user_id=user.id,
                            plan_id=free_plan.id,
                            status="active",
                            billing_cycle="monthly",
                        )
                        session.add(user_sub)
                except Exception:
                    pass  # Subscription tables may not exist yet

                # Create auth account with encrypted tokens
                token_expires_at = None
                if expires_in is not None:
                    try:
                        token_expires_at = datetime.now(UTC) + timedelta(seconds=int(expires_in))
                    except Exception:
                        pass

                encrypted_access = TokenService.encrypt_token(access_token)
                encrypted_refresh = TokenService.encrypt_token(refresh_token) if refresh_token else None
                auth_account = AuthAccount(
                    user_id=user.id,
                    provider=provider,
                    provider_user_id=str(provider_user_id),
                    access_token=encrypted_access,
                    refresh_token=encrypted_refresh,
                    scopes=scopes,
                    provider_data=provider_data or {},
                    last_sync=datetime.now(UTC),
                    token_expires_at=token_expires_at,
                )
                session.add(auth_account)
                session.commit()

                AuthService._provision_personal_org(
                    user.id,
                    user.user_name,
                    user.email,
                )

            session.refresh(user)

            return {"id": user.id, "email": user.email, "user_name": user.user_name, "roles": [], "provider": provider}
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def update_user_profile(
        user_id: int,
        user_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update user profile information."""
        session = get_session()
        try:
            user = session.query(User).filter(User.id == user_id).first()
            if not user:
                return None

            if user_name is not None:
                user.user_name = user_name

            session.commit()
            session.refresh(user)

            return {
                "id": user.id,
                "email": user.email,
                "user_name": user.user_name,
                "roles": [],
            }
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
        """Get user by ID with roles. Cached for 60s."""
        cache_key = f"user:{user_id}"
        cached = user_cache.get(cache_key)
        if cached is not None:
            return cached

        session = get_session()
        try:
            user = session.query(User).filter(User.id == user_id).first()

            if not user:
                return None

            profile = user.profile_data or {}
            platform_role = profile.get("platform_role")
            result = {
                "id": user.id,
                "email": user.email,
                "user_name": user.user_name,
                "auth_provider": user.auth_provider,
                "roles": [],
                "is_active": user.is_active,
                "is_verified": user.is_verified,
                "platform_role": platform_role,
                "must_change_password": bool(getattr(user, "must_change_password", False)),
            }
            user_cache.set(cache_key, result)
            return result
        finally:
            session.close()

    @staticmethod
    def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
        """Get user by email with roles."""
        session = get_session()
        try:
            user = session.query(User).filter(User.email == email).first()

            if not user:
                return None

            return {
                "id": user.id,
                "email": user.email,
                "user_name": user.user_name,
                "auth_provider": user.auth_provider,
                "roles": [],
                "is_active": user.is_active,
                "is_verified": user.is_verified,
            }
        finally:
            session.close()

    @staticmethod
    def get_user_by_provider(provider: str, provider_user_id: str) -> Optional[Dict[str, Any]]:
        """Find a user by their linked OAuth provider account."""
        session = get_session()
        try:
            auth_account = (
                session.query(AuthAccount)
                .filter(
                    AuthAccount.provider == provider,
                    AuthAccount.provider_user_id == provider_user_id,
                )
                .first()
            )

            if not auth_account:
                return None

            user = session.query(User).filter(User.id == auth_account.user_id).first()

            if not user:
                return None

            return {
                "id": user.id,
                "email": user.email,
                "user_name": user.user_name,
                "auth_provider": user.auth_provider,
                "roles": [],
                "is_active": user.is_active,
                "is_verified": user.is_verified,
            }
        finally:
            session.close()

    @staticmethod
    def assign_role(user_id: int, role_name: str) -> bool:
        """Legacy platform roles removed; use org RBAC. No-op success for compatibility."""
        return True

    @staticmethod
    def remove_role(user_id: int, role_name: str) -> bool:
        """Legacy platform roles removed; use org RBAC. No-op success for compatibility."""
        return True

    @staticmethod
    def get_user_token(user_id: int, provider: str) -> Optional[Dict[str, Any]]:
        """Get decrypted access token for a user's provider account."""
        session = get_session()
        try:
            auth_account = (
                session.query(AuthAccount)
                .filter(AuthAccount.user_id == user_id, AuthAccount.provider == provider)
                .first()
            )

            if not auth_account:
                return None

            # Decrypt tokens before returning
            try:
                decrypted_access = TokenService.decrypt_token(auth_account.access_token)
            except Exception:
                decrypted_access = auth_account.access_token

            if auth_account.refresh_token:
                try:
                    decrypted_refresh = TokenService.decrypt_token(auth_account.refresh_token)
                except Exception:
                    decrypted_refresh = auth_account.refresh_token
            else:
                decrypted_refresh = None

            return {
                "access_token": decrypted_access,
                "refresh_token": decrypted_refresh,
                "scopes": auth_account.scopes,
                "expires_at": auth_account.token_expires_at,
            }
        finally:
            session.close()

    @staticmethod
    def link_or_update_auth_account(
        user_id: int,
        email: str,
        user_name: str,
        provider: str,
        provider_user_id: str,
        access_token: Optional[str],
        refresh_token: Optional[str] = None,
        scopes: Optional[str] = None,
        provider_data: Optional[Dict[str, Any]] = None,
        expires_in: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Link or update an auth account for an existing user.
        This is used by provider token endpoints and OAuth callbacks to keep
        auth_accounts synchronized with encrypted provider credentials.
        """
        session = get_session()
        try:
            user = session.query(User).filter(User.id == user_id).first()
            if not user:
                raise ValueError(f"User {user_id} not found")

            if user_name and user.user_name != user_name:
                user.user_name = user_name

            auth_account = (
                session.query(AuthAccount)
                .filter(
                    AuthAccount.user_id == user_id,
                    AuthAccount.provider == provider,
                )
                .first()
            )

            encrypted_access = TokenService.encrypt_token(access_token) if access_token else None
            encrypted_refresh = TokenService.encrypt_token(refresh_token) if refresh_token else None

            token_expires_at = None
            if expires_in is not None:
                try:
                    token_expires_at = datetime.utcnow() + timedelta(seconds=int(expires_in))
                except Exception:
                    token_expires_at = None

            if auth_account:
                if provider_user_id:
                    auth_account.provider_user_id = str(provider_user_id)
                auth_account.access_token = encrypted_access
                auth_account.refresh_token = encrypted_refresh
                auth_account.scopes = scopes
                auth_account.provider_data = provider_data or {}
                auth_account.last_sync = datetime.utcnow()
                if token_expires_at is not None:
                    auth_account.token_expires_at = token_expires_at
            else:
                auth_account = AuthAccount(
                    user_id=user_id,
                    provider=provider,
                    provider_user_id=str(provider_user_id or email),
                    access_token=encrypted_access,
                    refresh_token=encrypted_refresh,
                    scopes=scopes,
                    provider_data=provider_data or {},
                    last_sync=datetime.utcnow(),
                    token_expires_at=token_expires_at,
                )
                session.add(auth_account)

            session.commit()
            session.refresh(auth_account)

            return {
                "id": auth_account.id,
                "user_id": auth_account.user_id,
                "provider": auth_account.provider,
                "provider_user_id": auth_account.provider_user_id,
                "scopes": auth_account.scopes,
                "expires_at": auth_account.token_expires_at,
            }
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def link_provider_to_user(
        user_id: int,
        provider: str,
        provider_user_id: str,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        scopes: Optional[str] = None,
        provider_data: Optional[Dict[str, Any]] = None,
        expires_in: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Link an OAuth provider to an existing user.

        This method is used when a logged-in user wants to connect a provider
        account (e.g., GitHub, Azure DevOps) to their existing platform account.

        Unlike get_or_create_oauth_user, this method:
        - Does NOT look up users by email from the provider
        - Always links to the specified user_id
        - Does NOT change the user's platform email

        Note: The same provider account (provider_user_id) CAN be linked to
        multiple platform users. This allows scenarios like:
        - User A (user1@example.com) links their GitHub account
        - User B (user2@example.com) also links the SAME GitHub account
        Both users can access repositories through the same GitHub credentials.

        Args:
            user_id: The platform user ID to link the provider to
            provider: Provider name (github, google, azure_devops)
            provider_user_id: The user's ID on the provider platform
            access_token: OAuth access token
            refresh_token: OAuth refresh token (if available)
            scopes: OAuth scopes granted
            provider_data: Additional provider profile data
            expires_in: Token expiration time in seconds

        Returns:
            Dict with linked account info

        Raises:
            ValueError: If user not found
        """
        session = get_session()
        try:
            # Verify user exists
            user = session.query(User).filter(User.id == user_id).first()
            if not user:
                raise ValueError(f"User {user_id} not found")

            # Encrypt tokens
            encrypted_access = TokenService.encrypt_token(access_token) if access_token else None
            encrypted_refresh = TokenService.encrypt_token(refresh_token) if refresh_token else None

            # Calculate token expiration
            token_expires_at = None
            if expires_in is not None:
                try:
                    token_expires_at = datetime.utcnow() + timedelta(seconds=int(expires_in))
                except Exception:
                    token_expires_at = None

            # Check if user already has this provider linked
            user_provider_account = (
                session.query(AuthAccount)
                .filter(AuthAccount.user_id == user_id, AuthAccount.provider == provider)
                .first()
            )

            if user_provider_account:
                # Update existing link
                user_provider_account.provider_user_id = str(provider_user_id)
                user_provider_account.access_token = encrypted_access
                user_provider_account.refresh_token = encrypted_refresh
                user_provider_account.scopes = scopes
                user_provider_account.provider_data = provider_data or {}
                user_provider_account.last_sync = datetime.utcnow()
                if token_expires_at is not None:
                    user_provider_account.token_expires_at = token_expires_at
                auth_account = user_provider_account
            else:
                # Create new link
                auth_account = AuthAccount(
                    user_id=user_id,
                    provider=provider,
                    provider_user_id=str(provider_user_id),
                    access_token=encrypted_access,
                    refresh_token=encrypted_refresh,
                    scopes=scopes,
                    provider_data=provider_data or {},
                    last_sync=datetime.utcnow(),
                    token_expires_at=token_expires_at,
                )
                session.add(auth_account)

            session.commit()
            session.refresh(auth_account)

            return {
                "linked": True,
                "id": auth_account.id,
                "user_id": auth_account.user_id,
                "provider": auth_account.provider,
                "provider_user_id": auth_account.provider_user_id,
                "scopes": auth_account.scopes,
                "expires_at": auth_account.token_expires_at,
            }
        except ValueError:
            session.rollback()
            raise
        except Exception as e:
            session.rollback()
            raise ValueError(f"Failed to link {provider} account: {str(e)}")
        finally:
            session.close()

    @staticmethod
    async def get_user_token_fresh(
        user_id: int,
        provider: str,
        *,
        force_refresh: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Get a provider token for a user, refreshing if supported and needed.

        This is a higher-level helper over get_user_token that:
        - Detects expiry using TokenService.is_token_expired
        - For providers that support refresh tokens (supports_refresh = True)
          and have a refresh token, invokes TokenService.ensure_fresh_token
          to obtain a new access token and persists it in the database.
        - For providers that do not support refresh:
          * If not expired, returns the existing token.
          * If expired, returns a payload marking the token as expired so
            callers can force re-login or re-run the OAuth flow.

        If *force_refresh* is True, the refresh is attempted even when the
        stored ``expires_at`` has not passed yet (useful when the provider
        has revoked the token server-side).
        """
        # First, get the current decrypted tokens and expiry
        basic = AuthService.get_user_token(user_id, provider)
        if not basic:
            return None

        access_token = basic.get("access_token")
        refresh_token = basic.get("refresh_token")
        expires_at = basic.get("expires_at")

        provider_obj = OAuthProviderRegistry.get(provider)
        is_expired = TokenService.is_token_expired(expires_at)
        needs_refresh = is_expired or force_refresh

        # No provider object registered: return raw token info
        if not provider_obj:
            return {
                **basic,
                "provider": provider,
                "supports_refresh": False,
                "expired": is_expired,
                "refreshed": False,
            }

        # Providers without refresh support
        if not getattr(provider_obj, "supports_refresh", False):
            if not needs_refresh:
                return {
                    **basic,
                    "provider": provider,
                    "supports_refresh": False,
                    "expired": False,
                    "refreshed": False,
                }

            return {
                **basic,
                "provider": provider,
                "supports_refresh": False,
                "expired": True,
                "refreshed": False,
            }

        # Providers with refresh support
        if not needs_refresh or not refresh_token:
            return {
                **basic,
                "provider": provider,
                "supports_refresh": True,
                "expired": is_expired,
                "refreshed": False,
            }

        # Attempt to refresh via TokenService.ensure_fresh_token, which will
        # dispatch to the provider's refresh_access_token implementation.
        result = await TokenService.ensure_fresh_token(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            provider=provider,
            oauth_scopes=basic.get("scopes"),
        )

        if not result or not result.get("refreshed"):
            # Refresh not available or failed; surface status so callers can
            # decide whether to prompt for re-login.
            return {
                **basic,
                "provider": provider,
                "supports_refresh": True,
                "expired": is_expired,
                "refreshed": False,
                "error": result.get("error") if isinstance(result, dict) else "refresh_failed",
            }

        new_access = result.get("access_token") or access_token
        new_refresh = result.get("refresh_token") or refresh_token

        # Compute new expiry if provider returned expires_in
        new_expires_at = expires_at
        expires_in = result.get("expires_in")
        if expires_in is not None:
            try:
                # expires_in is in seconds per OAuth spec
                new_expires_at = datetime.utcnow() + timedelta(seconds=int(expires_in))
            except Exception:
                # If parsing fails, keep previous expiry
                pass

        # Persist the new tokens and expiry in the database
        session = get_session()
        try:
            auth_account = (
                session.query(AuthAccount)
                .filter(
                    AuthAccount.user_id == user_id,
                    AuthAccount.provider == provider,
                )
                .first()
            )

            if auth_account:
                auth_account.access_token = TokenService.encrypt_token(new_access)
                auth_account.refresh_token = TokenService.encrypt_token(new_refresh) if new_refresh else None
                auth_account.token_expires_at = new_expires_at
                auth_account.last_sync = datetime.utcnow()
                session.commit()
        finally:
            session.close()

        return {
            "access_token": new_access,
            "refresh_token": new_refresh,
            "scopes": basic.get("scopes"),
            "expires_at": new_expires_at,
            "provider": provider,
            "supports_refresh": True,
            "expired": False,
            "refreshed": True,
        }

    @staticmethod
    def get_linked_providers(user_id: int) -> List[Dict[str, Any]]:
        """
        Get all linked OAuth providers for a user.

        Args:
            user_id: The user's ID

        Returns:
            List of dicts with provider info (provider, provider_user_id, linked_at, etc.)
        """
        session = get_session()
        try:
            auth_accounts = session.query(AuthAccount).filter(AuthAccount.user_id == user_id).all()

            return [
                {
                    "provider": acc.provider,
                    "provider_user_id": acc.provider_user_id,
                    "scopes": acc.scopes,
                    "linked_at": acc.created_at.isoformat() if acc.created_at else None,
                    "last_sync": acc.last_sync.isoformat() if acc.last_sync else None,
                    "has_token": bool(acc.access_token),
                    "has_refresh_token": bool(acc.refresh_token),
                    "token_expires_at": acc.token_expires_at.isoformat() if acc.token_expires_at else None,
                }
                for acc in auth_accounts
            ]
        finally:
            session.close()

    @staticmethod
    async def connect_plugin_after_oauth_link(
        plugin_id: str,
        org_id: int,
        user_id: int,
        access_token: str,
        refresh_token: Optional[str],
        scopes: str,
    ) -> None:
        """Persist OAuth token to org plugin integration after account link.

        Resolves the plugin from the registry and calls its connect method,
        passing the OAuth credentials for storage in plugin_configs.
        """
        import logging

        from plugins.registry import PluginRegistry

        _logger = logging.getLogger(__name__)
        p = PluginRegistry.get(plugin_id)
        if not p:
            _logger.warning("Unknown plugin_id after OAuth link: %s", plugin_id)
            return
        cfg: dict = {"access_token": access_token}
        if refresh_token:
            cfg["refresh_token"] = refresh_token
        if scopes:
            cfg["scope"] = scopes
        try:
            result = await p.connect(org_id, cfg, user={"id": user_id})
            if result.get("status") == "error":
                _logger.warning(
                    "Plugin connect failed after OAuth link: %s plugin_id=%s org_id=%s",
                    result.get("error"),
                    plugin_id,
                    org_id,
                )
        except Exception as e:
            _logger.exception("Plugin connect exception after OAuth link: %s", e)

    @staticmethod
    def unlink_provider(user_id: int, provider: str) -> Dict[str, Any]:
        """
        Unlink/disconnect a provider from a user's account.

        Removes the AuthAccount record from the database.
        Returns info about what was unlinked.

        Args:
            user_id: The user's ID
            provider: The provider name (e.g., 'github', 'azure_devops')

        Returns:
            Dict with unlinked status and provider info

        Raises:
            ValueError: If the provider is not linked to this user
        """
        session = get_session()
        try:
            auth_account = (
                session.query(AuthAccount)
                .filter(AuthAccount.user_id == user_id, AuthAccount.provider == provider)
                .first()
            )

            if not auth_account:
                raise ValueError(f"Provider '{provider}' is not linked to this user")

            provider_user_id = auth_account.provider_user_id

            # Delete the auth account
            session.delete(auth_account)
            session.commit()

            return {
                "unlinked": True,
                "provider": provider,
                "provider_user_id": provider_user_id,
                "user_id": user_id,
            }
        except ValueError:
            session.rollback()
            raise
        except Exception as e:
            session.rollback()
            raise ValueError(f"Failed to unlink {provider}: {str(e)}")
        finally:
            session.close()
