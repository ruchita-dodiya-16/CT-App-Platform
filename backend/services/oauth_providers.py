"""
OAuth provider abstraction for multi-provider authentication.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Dict, Optional, Set

import httpx

from core.config import get_settings

logger = logging.getLogger(__name__)


class OAuthCapability(Enum):
    """Capabilities that OAuth providers may support."""

    REFRESH_TOKEN = auto()  # Provider supports token refresh
    LINK_MODE = auto()  # Provider can be linked to existing user accounts
    LOGIN_MODE = auto()  # Provider can be used for primary login/signup


@dataclass
class UserIdentity:
    """User identity information extracted from OAuth provider."""

    user_id: str
    display_name: str


class OAuthProvider(ABC):
    """Abstract base class for OAuth providers."""

    # Legacy attribute for backward compatibility
    supports_refresh: bool = False

    # Set of capabilities this provider supports
    capabilities: Set[OAuthCapability] = field(default_factory=set)

    def supports(self, capability: OAuthCapability) -> bool:
        """Check if this provider supports a given capability."""
        return capability in self.capabilities

    @abstractmethod
    def get_authorize_url(self, redirect_uri: str, state: str) -> str:
        """Get OAuth authorization URL."""
        pass

    @abstractmethod
    async def exchange_code(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        """Exchange authorization code for access token."""
        pass

    @abstractmethod
    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """Get user information from provider."""
        pass

    @abstractmethod
    async def get_user_email(self, access_token: str) -> str:
        """Get primary verified email from provider."""
        pass

    @abstractmethod
    def extract_user_identity(self, user_info: Dict[str, Any], email: str) -> UserIdentity:
        """Extract provider user ID and display name from user info.

        Args:
            user_info: Raw user info dict from the provider's API
            email: User's email from the provider

        Returns:
            UserIdentity with user_id and display_name
        """
        pass

    async def refresh_access_token(
        self,
        refresh_token: str,
    ) -> Optional[Dict[str, Any]]:
        """Optional hook for providers that support refresh tokens.

        Default implementation returns None, indicating that refresh is not
        supported. Providers that do support refresh (e.g. Google) should
        override this method and set supports_refresh = True.
        """
        return None


class GitHubProvider(OAuthProvider):
    """GitHub OAuth provider."""

    def __init__(self):
        settings = get_settings()
        self.client_id = settings.GH_CLIENT_ID
        self.client_secret = settings.GH_CLIENT_SECRET
        self.authorize_url = "https://github.com/login/oauth/authorize"
        self.token_url = "https://github.com/login/oauth/access_token"
        self.api_base = "https://api.github.com"
        # Identity-only scopes for platform login.
        # Repo/org/webhook access is NOT needed for login -- those are
        # handled by the GitHub App integration (see GitHubPlugin).
        self.scopes = "read:user user:email"

        self.capabilities = {
            OAuthCapability.LOGIN_MODE,
            OAuthCapability.LINK_MODE,
        }

    def get_authorize_url(self, redirect_uri: str, state: str) -> str:
        """Get GitHub authorization URL."""
        from urllib.parse import urlencode

        params = {"client_id": self.client_id, "redirect_uri": redirect_uri, "scope": self.scopes, "state": state}
        return f"{self.authorize_url}?{urlencode(params)}"

    async def exchange_code(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        """Exchange code for access token."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.token_url,
                headers={"Accept": "application/json"},
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            response.raise_for_status()
            return response.json()

    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """Get GitHub user info."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.api_base}/user",
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
            )
            response.raise_for_status()
            return response.json()

    async def get_user_email(self, access_token: str) -> str:
        """Get primary verified email from GitHub."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.api_base}/user/emails",
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"},
            )
            response.raise_for_status()
            emails = response.json()

            # Find primary verified email
            for email in emails:
                if email.get("primary") and email.get("verified"):
                    return email.get("email")

            # Fallback to first email
            if emails:
                return emails[0].get("email")

            raise ValueError("No email found for GitHub user")

    def extract_user_identity(self, user_info: Dict[str, Any], email: str) -> UserIdentity:
        """Extract user identity from GitHub user info."""
        display_name = user_info.get("name") or user_info.get("login") or email.split("@")[0]
        user_id = str(user_info.get("id"))
        return UserIdentity(user_id=user_id, display_name=display_name)


class GoogleProvider(OAuthProvider):
    """Google OAuth provider."""

    def __init__(self):
        settings = get_settings()
        self.client_id = settings.GOOGLE_CLIENT_ID
        self.client_secret = settings.GOOGLE_CLIENT_SECRET
        self.supports_refresh = True
        self.authorize_url = "https://accounts.google.com/o/oauth2/v2/auth"
        self.token_url = "https://oauth2.googleapis.com/token"
        self.userinfo_url = "https://www.googleapis.com/oauth2/v2/userinfo"
        self.scopes = "openid email profile"

        self.capabilities = {
            OAuthCapability.LOGIN_MODE,
            OAuthCapability.REFRESH_TOKEN,
        }

    def get_authorize_url(self, redirect_uri: str, state: str) -> str:
        """Get Google authorization URL."""
        from urllib.parse import urlencode

        params = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": self.scopes,
            "state": state,
            "access_type": "offline",  # Get refresh token
            "prompt": "consent",  # Force consent to get refresh token
        }
        return f"{self.authorize_url}?{urlencode(params)}"

    async def exchange_code(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        """Exchange code for access token."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.token_url,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            response.raise_for_status()
            return response.json()

    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """Get Google user info."""
        async with httpx.AsyncClient() as client:
            response = await client.get(self.userinfo_url, headers={"Authorization": f"Bearer {access_token}"})
            response.raise_for_status()
            return response.json()

    async def get_user_email(self, access_token: str) -> str:
        """Get email from Google user info."""
        user_info = await self.get_user_info(access_token)
        email = user_info.get("email")
        if not email:
            raise ValueError("No email found for Google user")
        return email

    def extract_user_identity(self, user_info: Dict[str, Any], email: str) -> UserIdentity:
        """Extract user identity from Google user info."""
        display_name = user_info.get("name") or email.split("@")[0]
        user_id = user_info.get("id")
        return UserIdentity(user_id=user_id, display_name=display_name)

    async def refresh_access_token(
        self,
        refresh_token: str,
    ) -> Optional[Dict[str, Any]]:
        if not refresh_token:
            return None

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.token_url,
                    data={
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token",
                    },
                )
                response.raise_for_status()
                data = response.json()

                return {
                    "access_token": data.get("access_token"),
                    "expires_in": data.get("expires_in"),
                    "token_type": data.get("token_type"),
                    "refresh_token": refresh_token,
                }
        except httpx.HTTPError as e:
            print(f"Google token refresh failed: {e}")
            return None


class OAuthProviderRegistry:
    """Registry for OAuth providers."""

    _providers: Dict[str, OAuthProvider] = {}

    @classmethod
    def register(cls, name: str, provider: OAuthProvider):
        """Register an OAuth provider."""
        cls._providers[name] = provider

    @classmethod
    def get(cls, name: str) -> Optional[OAuthProvider]:
        """Get an OAuth provider by name."""
        return cls._providers.get(name)

    @classmethod
    def list_providers(cls) -> list:
        """List all registered provider names."""
        return list(cls._providers.keys())


# ── Azure DevOps was intentionally removed from the global
# ── OAuthProviderRegistry. Azure DevOps is NOT a platform login
# ── provider; it exists exclusively as a VCS plugin integration.
# ── OAuth logic now lives in plugins/version_control/azure_devops/plugin.py.


# def _azure_devops_provider() -> OAuthProvider:
#     """Use Entra ID by default; set AZURE_DEVOPS_LEGACY_OAUTH=1 for legacy flow."""
#     if os.getenv("AZURE_DEVOPS_LEGACY_OAUTH", "").lower() in ("1", "true", "yes"):
#         return AzureDevOpsProvider()
#     return AzureDevOpsEntraProvider()


# Register default providers
OAuthProviderRegistry.register("github", GitHubProvider())
OAuthProviderRegistry.register("google", GoogleProvider())
# NOTE: Azure DevOps is intentionally NOT registered here.
# It is a VCS plugin, not a login provider.
