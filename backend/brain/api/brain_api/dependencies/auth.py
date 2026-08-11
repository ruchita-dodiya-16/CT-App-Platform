"""FastAPI Depends callables for authentication and authorization.

This module is the single source of truth for auth-related dependencies
injected into route handlers. Pure JWT decode/verify logic lives in
``brain_api.auth.jwt``; governance-specific Cypher guards stay in
``brain_api.governance.rbac``.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from brain_api.auth.jwt import JWTClaims as LegacyJWTClaims, verify_jwt
from brain_api.config import Settings, get_settings
from brain_api.security import (
    decode_access_context_header,
    verify_access_context_signature,
    verify_service_request,
)


class BrainAccessContext(BaseModel):
    """User authorization context stamped by the trusted platform backend."""

    org_id: int = Field(..., ge=1)
    user_id: int | str | None = None
    sub: str | None = None
    role: str = "member"
    org_role: str | None = None
    repo_scopes: list[str] = Field(default_factory=list)
    repo_access_mode: str = "all"
    channel_scopes: list[str] = Field(default_factory=list)
    channel_access_mode: str = "all"
    permissions: dict[str, list[str]] = Field(default_factory=dict)
    request_id: str | None = None

    @property
    def effective_subject(self) -> str:
        return str(self.sub or self.user_id or "unknown")

    def has_permission(self, resource: str, action: str) -> bool:
        if self.role in {"admin", "owner", "service", "system"} or self.org_role in {
            "admin",
            "owner",
        }:
            return True
        actions = self.permissions.get(resource) or self.permissions.get("*") or []
        return "*" in actions or action in actions


JWTClaims = BrainAccessContext


def _access_context_from_body(raw_body: bytes) -> dict[str, Any] | None:
    if not raw_body:
        return None
    try:
        decoded = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(decoded, dict):
        return None
    context = decoded.get("_access_context")
    return context if isinstance(context, dict) else None


async def get_access_context(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    x_brain_access_context: Annotated[str | None, Header(alias="X-Brain-Access-Context")] = None,
    x_brain_access_context_sig: Annotated[
        str | None, Header(alias="X-Brain-Access-Context-Sig")
    ] = None,
    x_request_id: Annotated[str | None, Header()] = None,
    settings: Settings = Depends(get_settings),
) -> BrainAccessContext:
    """Extract the signed Platform AccessContext, with flagged JWT fallback."""
    context_payload: dict[str, Any] | None = None
    require_signature = settings.BRAIN_ACCESS_CONTEXT_REQUIRE_SIGNATURE
    if x_brain_access_context:
        if require_signature:
            trusted = verify_access_context_signature(
                header_value=x_brain_access_context,
                signature_header=x_brain_access_context_sig,
                secrets=settings.access_context_hmac_secrets,
                max_skew_seconds=settings.BRAIN_ACCESS_CONTEXT_MAX_SKEW_SECONDS,
            )
            if not trusted:
                # The service-to-service bridge (BrainBridgeClient) binds the
                # access-context header into the full X-Brain-Signature instead
                # of the lightweight sig header. Accept that too — it is an even
                # stronger proof of trust — so MCP context fetches keep working.
                try:
                    verify_service_request(request, await request.body())
                    trusted = True
                except HTTPException:
                    trusted = False
            if not trusted:
                # An unsigned (or badly signed) header is the documented forgery
                # vector — reject it outright so only the trusted platform
                # backend can assert a user's org/role/scopes.
                raise HTTPException(
                    status.HTTP_401_UNAUTHORIZED,
                    "access context signature missing or invalid",
                )
        context_payload = decode_access_context_header(x_brain_access_context)
    if context_payload is None:
        raw_body = await request.body()
        body_context = _access_context_from_body(raw_body)
        if body_context is not None:
            # The body-embedded context is only integrity-protected when the
            # request also carries a valid service signature (the platform
            # client signs every POST body). Verify it before trusting, so the
            # body cannot be used to bypass the header-signature requirement.
            if require_signature:
                try:
                    verify_service_request(request, raw_body)
                except HTTPException as exc:
                    raise HTTPException(
                        status.HTTP_401_UNAUTHORIZED,
                        "access context body is not signed by a trusted service",
                    ) from exc
            context_payload = body_context
    if context_payload is not None:
        try:
            ctx = BrainAccessContext.model_validate(context_payload)
        except Exception as exc:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                f"invalid access context: {exc}",
            ) from exc
        if x_request_id:
            ctx = ctx.model_copy(update={"request_id": x_request_id})
        return ctx

    if not settings.BRAIN_ACCEPT_USER_JWT:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing access context")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    claims: LegacyJWTClaims = verify_jwt(token, settings)
    ctx = BrainAccessContext(
        org_id=claims.org_id,
        user_id=claims.sub,
        sub=claims.sub,
        role=claims.role,
        repo_scopes=list(claims.repo_scopes or []),
        repo_access_mode=claims.repo_access_mode or "all",
        permissions={"*": ["*"]} if claims.role in {"admin", "service"} else {},
    )
    if x_request_id:
        ctx = ctx.model_copy(update={"request_id": x_request_id})
    return ctx


get_jwt_claims = get_access_context


def require_admin(claims: BrainAccessContext) -> None:
    """Raise 403 if the caller does not have admin role."""
    if claims.role not in {"admin", "service", "system"}:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "this endpoint requires admin role"
        )


def require_org_access(claims: BrainAccessContext, requested_org_id: int | None) -> int:
    """Return the effective org_id; raise 403 on cross-org access for non-admins.

    Service/system roles do not widen tenant access for user-facing reads.
    """
    effective_org = requested_org_id or claims.org_id
    if claims.role in {"admin", "system"}:
        return effective_org
    if effective_org != claims.org_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"access context org_id {claims.org_id} cannot access org_id {effective_org}",
        )
    return claims.org_id


def require_access(claims: BrainAccessContext, resource: str, action: str) -> None:
    """Raise 403 unless the access context grants the requested permission."""
    if claims.has_permission(resource, action):
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        f"missing permission {resource}:{action}",
    )


def require_repo_access(claims: BrainAccessContext, repo_name: str | None) -> None:
    """Raise 403 if ``repo_name`` is not in the JWT's ``repo_scopes`` allowlist.

    Skips enforcement when:

    * ``repo_name`` is falsy (no repo context to gate on).
    * Caller is admin / service (cross-repo bypass — these tokens are
      already gated upstream by ``require_admin`` / service-token mint).
    * Claims have no ``repo_access_mode`` set, or mode == "all".

    Otherwise the canonical ``owner/repo`` string must appear in
    ``claims.repo_scopes`` (case-insensitive). Mirrors the Platform-side
    ``services.rbac.require_repo_access`` so a flag-gated rollback on the
    Brain side cannot ever widen access — Platform is the source of truth.
    """
    if not repo_name:
        return
    if claims.role in ("admin", "service", "system"):
        return
    mode = (claims.repo_access_mode or "all").lower()
    if mode != "allowlist":
        return
    allowed = [str(r).lower() for r in (claims.repo_scopes or [])]
    if str(repo_name).lower() in allowed:
        return
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        f"access context repo_scopes does not permit access to repo {repo_name}",
    )
