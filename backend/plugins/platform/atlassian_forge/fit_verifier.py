"""Forge Invocation Token (FIT) verification.

Every inbound request from the Forge platform to this backend carries a
JWT in the ``Authorization: Bearer <FIT>`` header.  This module verifies
the token signature, expiry, and issuer before any payload processing.

Security requirements:
- FORGE_REMOTE_SIGNING_SECRET must be set and non-empty in production.
- Expired tokens are always rejected (no clock skew leeway beyond 30 s).
- Verification failures return generic messages to prevent info leakage.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import jwt

from core.config import get_settings

logger = logging.getLogger(__name__)

_FORGE_ISS = "ari:cloud:ecosystem"
_CLOCK_LEEWAY_SECONDS = 30


@dataclass
class FITClaims:
    """Decoded and validated Forge Invocation Token claims."""

    installation_id: str
    app_id: str
    api_base_url: str
    context: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


class ForgeInvocationVerifier:
    """Verifies Forge Invocation Tokens sent by the Forge platform.

    Usage::

        verifier = ForgeInvocationVerifier()
        claims = await verifier.verify(token)
        # claims.installation_id → route to correct org
        # claims.api_base_url   → Atlassian REST API base for this site
    """

    def __init__(self) -> None:
        self._settings = get_settings()

    async def verify(self, token: str) -> FITClaims:
        """Verify a FIT JWT and return its claims.

        Raises:
            FITVerificationError: if the token is invalid, expired, or the
                signing secret is not configured.
        """
        secret = self._settings.FORGE_REMOTE_SIGNING_SECRET
        if not secret:
            raise FITVerificationError("FORGE_REMOTE_SIGNING_SECRET is not configured")

        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                secret,
                algorithms=["HS256"],
                options={
                    "verify_exp": True,
                    "verify_aud": False,  # Forge FIT audience varies; we verify iss instead
                    "leeway": _CLOCK_LEEWAY_SECONDS,
                },
            )
        except jwt.ExpiredSignatureError:
            raise FITVerificationError("token_expired")
        except jwt.InvalidTokenError as exc:
            raise FITVerificationError(f"invalid_token: {type(exc).__name__}")

        # Validate issuer prefix
        iss: str = payload.get("iss", "")
        if not iss.startswith(_FORGE_ISS):
            raise FITVerificationError("invalid_issuer")

        installation_id = payload.get("ari") or payload.get("installationId") or ""
        app_id = payload.get("app", {}).get("id") or self._settings.FORGE_APP_ID
        api_base_url = payload.get("context", {}).get("apiBaseUrl") or payload.get("apiBaseUrl") or ""

        return FITClaims(
            installation_id=installation_id,
            app_id=app_id,
            api_base_url=api_base_url,
            context=payload.get("context", {}),
            raw=payload,
        )


class FITVerificationError(Exception):
    """Raised when FIT verification fails.

    Always use generic messages externally; the internal message is for
    logging only and must not be forwarded to the caller.
    """
