"""JWT validation. Accepts the platform's existing JWTs directly.

The platform issues HS256 JWTs signed with JWT_SECRET containing:
    sub        — user id (string)
    email      — user email
    roles      — list of platform roles  (platform shape)
    org_id     — int, present when user has an org context
    org_role   — org-scoped role string  (platform shape)
    exp, iat

Brain-specific JWTs may additionally carry:
    role       — "admin" | "member" | "agent" | "service"
    aud, iss

aud / iss verification is only enforced when BRAIN_JWT_AUDIENCE /
BRAIN_JWT_ISSUER are configured to non-empty values.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal

import jwt
from fastapi import HTTPException, status
from pydantic import BaseModel, Field, model_validator

from brain_api.config import Settings, get_settings

logger = logging.getLogger(__name__)

Role = Literal["admin", "member", "agent", "service"]

# Platform org_roles that map to brain "admin"
_ADMIN_ORG_ROLES = {"owner", "admin"}
# Platform platform_roles that map to brain "admin"
_ADMIN_PLATFORM_ROLES = {"admin", "superadmin", "platform_admin"}


def _derive_role(decoded: dict) -> Role:
    """Coerce platform JWT claims to a single brain Role."""
    # Already a brain-style scalar role claim
    if "role" in decoded:
        raw = decoded["role"]
        if raw in ("admin", "member", "agent", "service"):
            return raw  # type: ignore[return-value]

    # org_role from switchOrg / login-with-org-slug
    org_role = (decoded.get("org_role") or "").lower()
    if org_role in _ADMIN_ORG_ROLES:
        return "admin"

    # platform_role
    platform_role = (decoded.get("platform_role") or "").lower()
    if platform_role in _ADMIN_PLATFORM_ROLES:
        return "admin"

    # roles array
    roles = decoded.get("roles") or []
    if isinstance(roles, list):
        normalized = {str(r).lower() for r in roles}
        if normalized & _ADMIN_PLATFORM_ROLES:
            return "admin"

    return "member"


class JWTClaims(BaseModel):
    """Validated subset of the JWT claims we use. Extra fields tolerated."""

    sub: str
    org_id: int = Field(..., ge=1)
    role: Role = "member"
    repo_scopes: list[str] | None = None
    repo_access_mode: str | None = None
    iss: str | None = None
    aud: str | None = None
    exp: int | None = None
    iat: int | None = None
    request_id: str | None = None
    # Repo RBAC (Phase H / §4.4). Optional so older tokens still validate.
    # When ``repo_access_mode == "allowlist"`` Cypher enforcement adds
    # ``AND n.repo IN $allowed_repos`` to read paths; ``"all"`` skips the
    # injection. Missing claim ≡ ``"all"`` (legacy compatibility).
    repo_scopes: list[str] | None = None
    repo_access_mode: Literal["all", "allowlist"] | None = None

    @model_validator(mode="before")
    @classmethod
    def _inject_role(cls, values: dict) -> dict:
        """Derive scalar `role` from platform JWT multi-field claims."""
        _valid = ("admin", "member", "agent", "service")
        if "role" not in values or values["role"] not in _valid:
            values["role"] = _derive_role(values)
        return values


def _decode(token: str, settings: Settings) -> dict:
    verify_aud = bool(settings.BRAIN_JWT_AUDIENCE.strip())
    verify_iss = bool(settings.BRAIN_JWT_ISSUER.strip())
    options = {
        "verify_aud": verify_aud,
        "verify_iss": verify_iss,
        "verify_exp": True,
    }
    kwargs: dict = {
        "jwt": token,
        "key": settings.BRAIN_JWT_SECRET,
        "algorithms": [settings.BRAIN_JWT_ALGORITHM],
        "options": options,
    }
    if verify_aud:
        kwargs["audience"] = settings.BRAIN_JWT_AUDIENCE
    if verify_iss:
        kwargs["issuer"] = settings.BRAIN_JWT_ISSUER
    return jwt.decode(**kwargs)


def verify_jwt(token: str, settings: Settings | None = None) -> JWTClaims:
    settings = settings or get_settings()
    try:
        decoded = _decode(token, settings)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "jwt expired") from exc
    except jwt.InvalidTokenError as exc:
        # Never surface the PyJWT exception text to clients — it can aid token
        # forgery by distinguishing wrong audience / wrong issuer / bad
        # signature / malformed payload. Log details server-side instead.
        logger.warning("brain_jwt_invalid kind=%s", type(exc).__name__)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid jwt") from exc
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"invalid jwt: {exc}") from exc

    try:
        return JWTClaims.model_validate(decoded)
    except Exception as exc:
        logger.warning("brain_jwt_missing_claims error=%s", type(exc).__name__)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "jwt missing required claims") from exc
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"jwt missing claims: {exc}") from exc


def _now_epoch() -> int:
    return int(datetime.utcnow().timestamp())
