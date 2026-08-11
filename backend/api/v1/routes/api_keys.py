"""API Key management routes.

Provides CRUD endpoints for org-scoped API tokens used by
MCP, CI/CD pipelines, and external integrations.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core.config import get_settings
from core.security import API_KEY_SCOPES
from database.db import get_db_session
from database.models.api_token_models import ApiToken
from services.rbac import get_current_user, require_org_permission

router = APIRouter(prefix="/api-keys", tags=["API Keys"])

_ak_read = Depends(require_org_permission("api_keys", "read"))
_ak_write = Depends(require_org_permission("api_keys", "write"))
_ak_delete = Depends(require_org_permission("api_keys", "delete"))


def _require_feature_enabled() -> None:
    """Raise 404 when the API-Keys feature flag is disabled."""
    if not get_settings().FEATURE_API_KEYS:
        raise HTTPException(status_code=404, detail="API key management is not enabled")


class CreateKeyRequest(BaseModel):
    name: str
    scopes: list[str] = ["full"]
    expires_in_days: Optional[int] = 90


class ApiKeyResponse(BaseModel):
    id: int
    name: str
    prefix: str
    scopes: list[str]
    is_active: bool
    created_at: str
    last_used_at: Optional[str] = None
    expires_at: Optional[str] = None


def _mask_key(prefix: str) -> str:
    return f"{prefix}{'*' * 20}"


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@router.get("/scopes")
async def get_scopes(_ctx=_ak_read):
    """Return available API key scopes with descriptions."""
    _require_feature_enabled()
    return {"scopes": API_KEY_SCOPES}


@router.get("")
async def list_keys(
    user: dict = Depends(get_current_user),
    _ctx=_ak_read,
):
    """List all API keys for the user's organization (tokens masked)."""
    _require_feature_enabled()
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        keys = (
            db.query(ApiToken)
            .filter(ApiToken.org_id == org_id, ApiToken.is_active == True)  # noqa: E712
            .order_by(ApiToken.created_at.desc())
            .all()
        )
        return {
            "keys": [
                ApiKeyResponse(
                    id=k.id,
                    name=k.name,
                    prefix=_mask_key(k.prefix),
                    scopes=k.scopes.split(",") if k.scopes else [],
                    is_active=k.is_active,
                    created_at=(k.created_at.isoformat() if k.created_at else ""),
                    last_used_at=(k.last_used_at.isoformat() if k.last_used_at else None),
                    expires_at=(k.expires_at.isoformat() if k.expires_at else None),
                ).model_dump()
                for k in keys
            ],
            "count": len(keys),
        }


@router.get("/{key_id}")
async def get_key(
    key_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_ak_read,
):
    """Get a single API key's metadata."""
    _require_feature_enabled()
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        key = db.query(ApiToken).filter(ApiToken.id == key_id, ApiToken.org_id == org_id).first()
        if not key:
            raise HTTPException(status_code=404, detail="API key not found")
        return ApiKeyResponse(
            id=key.id,
            name=key.name,
            prefix=_mask_key(key.prefix),
            scopes=key.scopes.split(",") if key.scopes else [],
            is_active=key.is_active,
            created_at=key.created_at.isoformat() if key.created_at else "",
            last_used_at=(key.last_used_at.isoformat() if key.last_used_at else None),
            expires_at=(key.expires_at.isoformat() if key.expires_at else None),
        ).model_dump()


@router.post("", status_code=201)
async def create_key(
    body: CreateKeyRequest,
    user: dict = Depends(get_current_user),
    _ctx=_ak_write,
):
    """Create a new API key. The raw token is returned ONCE."""
    _require_feature_enabled()
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    for scope in body.scopes:
        if scope not in API_KEY_SCOPES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid scope: {scope}",
            )

    raw_token = f"ct_sk_{secrets.token_urlsafe(32)}"
    prefix = raw_token[:12]
    token_hash = _hash_token(raw_token)

    expires_at = None
    if body.expires_in_days:
        expires_at = datetime.utcnow() + timedelta(days=body.expires_in_days)

    with get_db_session() as db:
        token = ApiToken(
            org_id=org_id,
            created_by=user.get("id"),
            name=body.name,
            token_hash=token_hash,
            prefix=prefix,
            scopes=",".join(body.scopes),
            expires_at=expires_at,
        )
        db.add(token)
        db.commit()
        db.refresh(token)
        return {
            "id": token.id,
            "name": token.name,
            "token": raw_token,
            "prefix": prefix,
            "scopes": body.scopes,
            "expires_at": expires_at.isoformat() if expires_at else None,
        }


@router.delete("/{key_id}", status_code=204)
async def revoke_key(
    key_id: int,
    user: dict = Depends(get_current_user),
    _ctx=_ak_delete,
):
    """Revoke (soft-delete) an API key."""
    _require_feature_enabled()
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(status_code=403, detail="Organization required")

    with get_db_session() as db:
        key = db.query(ApiToken).filter(ApiToken.id == key_id, ApiToken.org_id == org_id).first()
        if not key:
            raise HTTPException(status_code=404, detail="API key not found")
        key.is_active = False
        token_hash = key.token_hash
        db.commit()

    # Immediately invalidate Redis mapping so the key cannot be used after revocation.
    # Best-effort: failure here does not roll back the DB soft-delete.
    try:
        from services.api_key_service import revoke_api_key_by_hash

        revoke_api_key_by_hash(token_hash)
    except Exception:
        import logging

        logging.getLogger(__name__).warning("revoke_key: failed to clear Redis mapping for key_id=%s", key_id)
