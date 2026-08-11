"""
Usage limits and consumption endpoints.

Provides the authenticated user's current limits (plan, org, member)
and their aggregated usage so consumption-aware UI elements (sidebar
indicator, canRunAgent checks) work correctly.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func

from core.cache import plan_cache
from services.rbac import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/usage", tags=["Usage"])

COST_PER_TOKEN_USD = 0.00003


def _get_plan_cached(db, plan_id: int):
    """Fetch a SubscriptionPlan with in-process caching (10min TTL)."""
    from database.models.subscription_models import SubscriptionPlan

    cache_key = f"plan:{plan_id}"
    cached = plan_cache.get(cache_key)
    if cached is not None:
        return cached

    plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == plan_id).first()
    if plan:
        plan_cache.set(cache_key, plan)
    return plan


def _get_redis():
    """Safely get a Redis connection, returns None if unavailable."""
    try:
        from core.redis_pool import get_redis

        return get_redis()
    except Exception:
        return None


def _get_cached_usage(redis_client, cache_key: str) -> Optional[dict]:
    if not redis_client:
        return None
    try:
        raw = redis_client.get(cache_key)
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return None


def _set_cached_usage(redis_client, cache_key: str, data: dict, ttl: int = 30):
    if not redis_client:
        return
    try:
        redis_client.setex(cache_key, ttl, json.dumps(data))
    except Exception:
        pass


def _safe_limit_dict(
    monthly: Optional[float] = None,
    daily: Optional[float] = None,
    caa: Optional[float] = None,
    pea: Optional[float] = None,
    taa: Optional[float] = None,
) -> dict:
    return {
        "monthly_limit_usd": monthly,
        "daily_limit_usd": daily,
        "caa_limit_usd": caa,
        "pea_limit_usd": pea,
        "taa_limit_usd": taa,
    }


def _aggregate_usage(db, org_id: Optional[int], user_id: Optional[int], period_start: datetime) -> dict:
    """Aggregate token_usage from agent_traces into USD totals.

    Uses Redis cache (30s TTL) to avoid expensive aggregation on every
    page load. Cache key: ``ct:usage:{org_id}:{user_id}:{period}``.
    """
    period_key = period_start.strftime("%Y%m%d")
    scope = f"{org_id or 0}:{user_id or 0}"
    cache_key = f"ct:usage:{scope}:{period_key}"

    redis_client = _get_redis()
    cached = _get_cached_usage(redis_client, cache_key)
    if cached is not None:
        return cached

    from database.models.governance_models import AgentTrace

    base = db.query(func.coalesce(func.sum(AgentTrace.token_usage), 0))
    if org_id:
        base = base.filter(AgentTrace.org_id == org_id)
    if user_id:
        base = base.filter(AgentTrace.user_id == user_id)

    monthly_tokens = base.filter(AgentTrace.created_at >= period_start).scalar() or 0

    daily_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    daily_tokens = (
        db.query(func.coalesce(func.sum(AgentTrace.token_usage), 0))
        .filter(
            *([AgentTrace.org_id == org_id] if org_id else []),
            *([AgentTrace.user_id == user_id] if user_id else []),
            AgentTrace.created_at >= daily_start,
        )
        .scalar()
        or 0
    )

    result = {
        "monthly_usage_usd": round(monthly_tokens * COST_PER_TOKEN_USD, 4),
        "daily_usage_usd": round(daily_tokens * COST_PER_TOKEN_USD, 4),
        "monthly_tokens": monthly_tokens,
        "daily_tokens": daily_tokens,
    }
    _set_cached_usage(redis_client, cache_key, result, ttl=30)
    return result


@router.get("/limits")
async def get_usage_limits(
    user: dict = Depends(get_current_user),
):
    """
    Return the effective limits and current usage for the
    authenticated user, scoped to their active organization.

    Field names returned match what the frontend reads:
    ``monthly_usage_usd``, ``daily_usage_usd``.
    """
    from database.db import SessionLocal
    from database.models.organization_models import OrgMember
    from database.models.subscription_models import (
        OrgMemberUsageLimit,
        OrgSubscription,
        UserSubscription,
    )

    user_id: int = user["id"]
    org_id: Optional[int] = user.get("org_id")

    user_limit: Optional[dict] = None
    org_limit: Optional[dict] = None
    member_limit: Optional[dict] = None
    user_usage: Optional[dict] = None
    org_usage: Optional[dict] = None

    try:
        with SessionLocal() as db:
            period_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

            user_sub = db.query(UserSubscription).filter(UserSubscription.user_id == user_id).first()
            if user_sub:
                plan = _get_plan_cached(db, user_sub.plan_id)
                if plan:
                    user_limit = _safe_limit_dict(
                        monthly=user_sub.custom_monthly_limit_usd or plan.monthly_usage_limit_usd,
                        daily=user_sub.custom_daily_limit_usd or plan.daily_usage_limit_usd,
                        caa=getattr(plan, "caa_limit_usd", None),
                        pea=getattr(plan, "pea_limit_usd", None),
                        taa=getattr(plan, "taa_limit_usd", None),
                    )
                    if user_sub.current_period_start:
                        period_start = user_sub.current_period_start

            if org_id:
                org_sub = (
                    db.query(OrgSubscription)
                    .filter(
                        OrgSubscription.organization_id == org_id,
                    )
                    .first()
                )
                if org_sub:
                    org_plan = _get_plan_cached(db, org_sub.plan_id)
                    if org_plan:
                        org_limit = _safe_limit_dict(
                            monthly=org_sub.custom_monthly_limit_usd or org_plan.monthly_usage_limit_usd,
                            daily=org_sub.custom_daily_limit_usd or org_plan.daily_usage_limit_usd,
                            caa=getattr(org_plan, "caa_limit_usd", None),
                            pea=getattr(org_plan, "pea_limit_usd", None),
                            taa=getattr(org_plan, "taa_limit_usd", None),
                        )

                    member = (
                        db.query(OrgMember)
                        .filter(
                            OrgMember.organization_id == org_id,
                            OrgMember.user_id == user_id,
                        )
                        .first()
                    )
                    if member and org_sub:
                        ml = (
                            db.query(OrgMemberUsageLimit)
                            .filter(
                                OrgMemberUsageLimit.org_subscription_id == org_sub.id,
                                OrgMemberUsageLimit.member_id == member.id,
                            )
                            .first()
                        )
                        if ml:
                            member_limit = _safe_limit_dict(
                                monthly=ml.monthly_limit_usd,
                                daily=ml.daily_limit_usd,
                                caa=ml.caa_limit_usd,
                                pea=ml.pea_limit_usd,
                                taa=ml.taa_limit_usd,
                            )

            user_usage = _aggregate_usage(db, org_id, user_id, period_start)
            org_usage = _aggregate_usage(db, org_id, None, period_start)

    except Exception:
        logger.exception("Error fetching usage limits")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch usage limits",
        )

    return {
        "user_limit": user_limit,
        "org_limit": org_limit,
        "member_limit": member_limit,
        "user_usage": user_usage,
        "org_usage": org_usage,
    }


@router.get("/org/{org_id}")
async def get_org_usage(
    org_id: int,
    user: dict = Depends(get_current_user),
):
    """Aggregate org-level usage from agent_traces."""
    from database.db import SessionLocal

    try:
        with SessionLocal() as db:
            period_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            return _aggregate_usage(db, org_id, None, period_start)
    except Exception:
        logger.exception("Error fetching org usage")
        raise HTTPException(status_code=500, detail="Failed to fetch org usage")


@router.get("/my-usage")
async def get_my_usage(
    user: dict = Depends(get_current_user),
):
    """Current user's personal usage breakdown."""
    from database.db import SessionLocal

    user_id = user["id"]
    org_id = user.get("org_id")

    try:
        with SessionLocal() as db:
            period_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            return _aggregate_usage(db, org_id, user_id, period_start)
    except Exception:
        logger.exception("Error fetching user usage")
        raise HTTPException(status_code=500, detail="Failed to fetch usage")
