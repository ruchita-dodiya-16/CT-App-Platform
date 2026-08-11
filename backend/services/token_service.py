"""
Token encryption, decryption, and refresh service.
"""

import base64
import os
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from cryptography.fernet import Fernet

from services.oauth_providers import OAuthProviderRegistry

# Load encryption key from environment
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY")
if not ENCRYPTION_KEY:
    raise ValueError("ENCRYPTION_KEY must be set in environment")

# Ensure key is properly formatted
try:
    # If key is hex string, convert to bytes and base64
    if len(ENCRYPTION_KEY) == 64:  # 32 bytes as hex
        key_bytes = bytes.fromhex(ENCRYPTION_KEY)
        ENCRYPTION_KEY = base64.urlsafe_b64encode(key_bytes).decode()
    cipher = Fernet(ENCRYPTION_KEY.encode())
except Exception as e:
    raise ValueError(f"Invalid ENCRYPTION_KEY format: {e}")


class TokenService:
    """Service for token encryption, decryption, and refresh."""

    @staticmethod
    def encrypt_token(token: str) -> str:
        """Encrypt a token for storage."""
        if not token:
            return ""
        try:
            encrypted = cipher.encrypt(token.encode())
            return encrypted.decode()
        except Exception as e:
            raise ValueError(f"Token encryption failed: {e}")

    @staticmethod
    def decrypt_token(encrypted_token: str) -> str:
        """Decrypt a stored token."""
        if not encrypted_token:
            return ""
        try:
            decrypted = cipher.decrypt(encrypted_token.encode())
            return decrypted.decode()
        except Exception as e:
            raise ValueError(f"Token decryption failed: {e}")

    @staticmethod
    def is_token_expired(expires_at: Optional[datetime], buffer_minutes: int = 5) -> bool:
        """
        Check if a token is expired or will expire soon.

        Args:
            expires_at: Token expiration datetime
            buffer_minutes: Refresh if expiring within this many minutes
        """
        if not expires_at:
            return False

        now = datetime.utcnow()
        buffer = timedelta(minutes=buffer_minutes)
        return expires_at <= (now + buffer)

    @staticmethod
    async def ensure_fresh_token(
        access_token: str,
        refresh_token: Optional[str],
        expires_at: Optional[datetime],
        provider: str,
        oauth_scopes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Ensure token is fresh, refresh if needed.

        Returns:
            Dict with 'access_token', 'refresh_token', 'refreshed' flag
        """
        # Check if token needs refresh
        if not TokenService.is_token_expired(expires_at):
            return {"access_token": access_token, "refresh_token": refresh_token, "refreshed": False}

        # Attempt refresh based on provider
        provider_name = provider
        prov = OAuthProviderRegistry.get(provider_name)
        if not prov:
            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "refreshed": False,
                "error": "Provider not found",
            }

        try:
            if provider_name == "azure_devops" and oauth_scopes:
                new_tokens = await prov.refresh_access_token(refresh_token, scope=oauth_scopes)
            else:
                new_tokens = await prov.refresh_access_token(refresh_token)
            if new_tokens:
                return {
                    "access_token": new_tokens["access_token"],
                    "refresh_token": new_tokens["refresh_token"],
                    "refreshed": True,
                    "expires_in": new_tokens.get("expires_in"),
                }
            # Refresh returned None (not supported or no refresh token)
            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "refreshed": False,
                "error": "Token refresh not available",
            }
        except Exception as e:
            print(f"Token refresh failed: {e}")
            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "refreshed": False,
                "error": "Token refresh failed",
            }


class SecureStorage:
    """Helper for secure storage of sensitive data."""

    @staticmethod
    def encrypt_dict(data: Dict[str, Any]) -> str:
        """Encrypt a dictionary to string."""
        import json

        json_str = json.dumps(data)
        return TokenService.encrypt_token(json_str)

    @staticmethod
    def decrypt_dict(encrypted: str) -> Dict[str, Any]:
        """Decrypt string to dictionary."""
        import json

        json_str = TokenService.decrypt_token(encrypted)
        return json.loads(json_str) if json_str else {}

    @staticmethod
    def mask_token(token: str, visible_chars: int = 4) -> str:
        """Mask a token for logging/display."""
        if not token or len(token) <= visible_chars:
            return "***"
        return f"{token[:visible_chars]}...{token[-visible_chars:]}"
