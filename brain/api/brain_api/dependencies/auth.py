"""FastAPI Depends callables for authentication and authorization.

This module is the single source of truth for auth-related dependencies
injected into route handlers. Pure JWT decode/verify logic lives in
``brain_api.auth.jwt``; governance-specific Cypher guards stay in
``brain_api.governance.rbac``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from brain_api.auth.jwt import JWTClaims, verify_jwt  # noqa: F401 — JWTClaims re-exported
from brain_api.config import Settings, get_settings


async def get_jwt_claims(
    authorization: Annotated[str | None, Header()] = None,
    x_request_id: Annotated[str | None, Header()] = None,
    settings: Settings = Depends(get_settings),
) -> JWTClaims:
    """Extract and validate JWT claims from the Authorization header."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    claims = verify_jwt(token, settings)
    if x_request_id:
        claims = claims.model_copy(update={"request_id": x_request_id})
    return claims


def require_admin(claims: JWTClaims) -> None:
    """Raise 403 if the caller does not have admin role."""
    if claims.role != "admin":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "this endpoint requires admin role"
        )


def require_org_access(claims: JWTClaims, requested_org_id: int | None) -> int:
    """Return the effective org_id; raise 403 on cross-org access for non-admins.

    Admin role MAY query any org; member / agent / service must match.
    """
    effective_org = requested_org_id or claims.org_id
    if claims.role == "admin":
        return effective_org
    if effective_org != claims.org_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"jwt org_id {claims.org_id} cannot access org_id {effective_org}",
        )
    return claims.org_id
