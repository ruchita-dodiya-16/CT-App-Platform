"""
Admin management routes — API version info and rate-limit CRUD.

All rate-limit management routes require org-admin permission.
"""

from __future__ import annotations

from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from pydantic import BaseModel, Field

from services.rate_limit_service import RateLimitService
from services.rbac import require_org_role_jwt

router = APIRouter(prefix="/admin", tags=["Admin"])

# ──────────────── API version ────────────────────────────

API_VERSION = "1.0.0"
PLATFORM_VERSION = "4.0.0"


class VersionResponse(BaseModel):
    api_version: str
    platform_version: str
    deprecations: list[str] = []


@router.get("/version", response_model=VersionResponse)
async def get_api_version():
    """Public — returns current API and platform version."""
    return VersionResponse(
        api_version=API_VERSION,
        platform_version=PLATFORM_VERSION,
        deprecations=[],
    )


# ──────────────── Rate-limit management ──────────────────

_require_admin = require_org_role_jwt(["owner", "admin"])

_TYPE_RE = r"^(global|prefix|exact|regex)$"


class RateLimitRuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    limit_type: str = Field(..., pattern=_TYPE_RE)
    pattern: str = Field(default="*")
    requests_per_window: int = Field(
        default=100,
        ge=1,
        le=100_000,
    )
    window_seconds: int = Field(
        default=60,
        ge=1,
        le=86400,
    )
    user_requests_per_window: Optional[int] = Field(
        default=None,
        ge=1,
        le=100_000,
    )
    user_window_seconds: Optional[int] = Field(
        default=None,
        ge=1,
        le=86400,
    )
    enabled: bool = True
    priority: int = Field(default=0, ge=0, le=1000)
    description: str = ""


class RateLimitRuleUpdate(BaseModel):
    limit_type: Optional[str] = Field(
        default=None,
        pattern=_TYPE_RE,
    )
    pattern: Optional[str] = None
    requests_per_window: Optional[int] = Field(
        default=None,
        ge=1,
        le=100_000,
    )
    window_seconds: Optional[int] = Field(
        default=None,
        ge=1,
        le=86400,
    )
    user_requests_per_window: Optional[int] = Field(
        default=None,
        ge=1,
        le=100_000,
    )
    user_window_seconds: Optional[int] = Field(
        default=None,
        ge=1,
        le=86400,
    )
    enabled: Optional[bool] = None
    priority: Optional[int] = Field(
        default=None,
        ge=0,
        le=1000,
    )
    description: Optional[str] = None


class RateLimitRuleResponse(BaseModel):
    id: Optional[int] = None
    name: str
    limit_type: str
    pattern: str
    requests_per_window: int
    window_seconds: int
    user_requests_per_window: Optional[int] = None
    user_window_seconds: Optional[int] = None
    enabled: bool
    priority: int
    description: str


@router.get(
    "/rate-limits",
    response_model=list[RateLimitRuleResponse],
)
async def list_rate_limits(ctx=Depends(_require_admin)):
    """List all active rate-limit rules (priority desc)."""
    configs = RateLimitService.get_all_configs()
    configs.sort(
        key=lambda c: c.get("priority", 0),
        reverse=True,
    )
    return configs


@router.get(
    "/rate-limits/{name}",
    response_model=RateLimitRuleResponse,
)
async def get_rate_limit(
    name: str,
    ctx=Depends(_require_admin),
):
    """Get a single rate-limit rule by name."""
    rule = RateLimitService.get_config_by_name(name)
    if not rule:
        raise HTTPException(
            status_code=404,
            detail=f"Rule '{name}' not found",
        )
    return rule


@router.post(
    "/rate-limits",
    response_model=RateLimitRuleResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_rate_limit(
    body: RateLimitRuleCreate,
    ctx=Depends(_require_admin),
):
    """Create a new rate-limit rule."""
    try:
        return RateLimitService.create_config(
            body.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )


@router.put(
    "/rate-limits/{name}",
    response_model=RateLimitRuleResponse,
)
async def update_rate_limit(
    name: str,
    body: RateLimitRuleUpdate,
    ctx=Depends(_require_admin),
):
    """Update an existing rate-limit rule."""
    update_data = body.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(
            status_code=422,
            detail="Nothing to update",
        )
    existing = RateLimitService.get_config_by_name(name)
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=f"Rule '{name}' not found",
        )
    merged = {**existing, **update_data}
    result = RateLimitService.update_config(name, merged)
    if not result:
        raise HTTPException(
            status_code=500,
            detail="Failed to update rule",
        )
    return result


@router.delete(
    "/rate-limits/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_rate_limit(
    name: str,
    ctx=Depends(_require_admin),
):
    """Delete a rate-limit rule by name."""
    if not RateLimitService.delete_config(name):
        raise HTTPException(
            status_code=404,
            detail=f"Rule '{name}' not found",
        )


@router.get("/rate-limits-stats")
async def rate_limit_stats(ctx=Depends(_require_admin)):
    """Current Redis counter stats for all buckets."""
    return RateLimitService.get_usage_stats()


@router.post(
    "/rate-limits/reset-user/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def reset_user_rate_limits(
    user_id: int,
    ctx=Depends(_require_admin),
):
    """Reset all rate-limit counters for a user."""
    if not RateLimitService.reset_user_limits(user_id):
        raise HTTPException(
            status_code=500,
            detail="Failed to reset (Redis error)",
        )


@router.post(
    "/rate-limits/reset-all",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def reset_all_rate_limits(
    ctx=Depends(_require_admin),
):
    """Reset ALL rate-limit counters. Use with caution."""
    if not RateLimitService.reset_all_limits():
        raise HTTPException(
            status_code=500,
            detail="Failed to reset (Redis error)",
        )


@router.post(
    "/rate-limits/invalidate-cache",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def invalidate_rate_limit_cache(
    ctx=Depends(_require_admin),
):
    """Force reload of configs from Redis on next request."""
    RateLimitService.invalidate_config_cache()
