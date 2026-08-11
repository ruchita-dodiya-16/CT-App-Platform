"""JWT validation. Reuses the platform's existing JWT signing key.

The platform issues HS256 (or RS256) JWTs with at least these claims:
    sub        — user id
    org_id     — int, multi-tenant scope
    role       — "admin" | "member" | "agent" | "service"
    aud, iss, exp, iat
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

import jwt
from fastapi import HTTPException, status
from pydantic import BaseModel, Field

from brain_api.config import Settings, get_settings

Role = Literal["admin", "member", "agent", "service"]


class JWTClaims(BaseModel):
    """Validated subset of the JWT claims we use. Extra fields tolerated."""

    sub: str
    org_id: int = Field(..., ge=1)
    role: Role = "member"
    iss: str | None = None
    aud: str | None = None
    exp: int | None = None
    iat: int | None = None
    request_id: str | None = None


def _decode(token: str, settings: Settings) -> dict:
    options = {"verify_aud": True, "verify_iss": True, "verify_exp": True}
    return jwt.decode(
        token,
        settings.BRAIN_JWT_SECRET,
        algorithms=[settings.BRAIN_JWT_ALGORITHM],
        audience=settings.BRAIN_JWT_AUDIENCE,
        issuer=settings.BRAIN_JWT_ISSUER,
        options=options,
    )


def verify_jwt(token: str, settings: Settings | None = None) -> JWTClaims:
    settings = settings or get_settings()
    try:
        decoded = _decode(token, settings)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "jwt expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, f"invalid jwt: {exc}"
        ) from exc

    try:
        return JWTClaims.model_validate(decoded)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, f"jwt missing claims: {exc}"
        ) from exc


def _now_epoch() -> int:
    return int(datetime.utcnow().timestamp())
