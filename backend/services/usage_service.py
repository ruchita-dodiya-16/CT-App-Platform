"""
Organization and user usage aggregation from agent_traces.

Provides real cost breakdowns based on token usage recorded in
``AgentTrace.token_usage``.  Results are cached in Redis for 30s
to avoid expensive SUM queries on every request.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import func

from database.db import SessionLocal
from database.models.governance_models import AgentTrace
from database.models.organization_models import OrgMember
from database.models.user_models import User

logger = logging.getLogger(__name__)

COST_PER_TOKEN_USD = 0.00003


def _get_redis():
    try:
        from core.redis_pool import get_redis

        return get_redis()
    except Exception:
        return None


class UsageService:
    @staticmethod
    def get_org_usage(
        org_id: int,
        period: str = "monthly",
    ) -> Dict[str, Any]:
        """Aggregate org-level cost breakdown by member.

        ``period``: ``'monthly'`` or ``'daily'``.
        """
        redis_client = _get_redis()
        cache_key = f"ct:usage_svc:org:{org_id}:{period}"

        if redis_client:
            try:
                cached = redis_client.get(cache_key)
                if cached:
                    return json.loads(cached)
            except Exception:
                pass

        now = datetime.utcnow()
        if period == "daily":
            since = now.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            since = now.replace(
                day=1,
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )

        with SessionLocal() as db:
            rows = (
                db.query(
                    AgentTrace.user_id,
                    func.coalesce(func.sum(AgentTrace.token_usage), 0),
                )
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.created_at >= since,
                )
                .group_by(AgentTrace.user_id)
                .all()
            )

            user_ids = [r[0] for r in rows if r[0]]
            user_map: Dict[int, str] = {}
            if user_ids:
                users = db.query(User.id, User.email).filter(User.id.in_(user_ids)).all()
                user_map = {u.id: u.email for u in users}

            by_member = []
            total_tokens = 0
            for user_id, tokens in rows:
                total_tokens += tokens
                by_member.append(
                    {
                        "user_id": user_id,
                        "email": user_map.get(user_id, "unknown"),
                        "tokens": tokens,
                        "cost_usd": round(tokens * COST_PER_TOKEN_USD, 4),
                    }
                )

            result = {
                "organization_id": org_id,
                "period": period,
                "since": since.isoformat(),
                "by_member": by_member,
                "total_tokens": total_tokens,
                "total_cost_usd": round(total_tokens * COST_PER_TOKEN_USD, 4),
            }

        if redis_client:
            try:
                redis_client.setex(cache_key, 30, json.dumps(result))
            except Exception:
                pass

        return result

    @staticmethod
    def get_user_usage(
        user_id: int,
        org_id: Optional[int] = None,
        period: str = "monthly",
    ) -> Dict[str, Any]:
        """Aggregate usage for a single user."""
        now = datetime.utcnow()
        if period == "daily":
            since = now.replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )
        else:
            since = now.replace(
                day=1,
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )

        with SessionLocal() as db:
            q = db.query(func.coalesce(func.sum(AgentTrace.token_usage), 0)).filter(
                AgentTrace.user_id == user_id,
                AgentTrace.created_at >= since,
            )
            if org_id:
                q = q.filter(AgentTrace.org_id == org_id)

            tokens = q.scalar() or 0

        return {
            "user_id": user_id,
            "period": period,
            "since": since.isoformat(),
            "tokens": tokens,
            "cost_usd": round(tokens * COST_PER_TOKEN_USD, 4),
        }

    @staticmethod
    def check_usage_limit(
        org_id: int,
        user_id: int,
    ) -> Dict[str, Any]:
        """Server-side usage limit enforcement check.

        Returns ``{"allowed": True/False, "reason": ...}``.
        Uses cached plan limits and Redis-cached usage totals.
        """
        from database.models.subscription_models import (
            OrgMemberUsageLimit,
            OrgSubscription,
        )

        with SessionLocal() as db:
            org_sub = db.query(OrgSubscription).filter(OrgSubscription.organization_id == org_id).first()
            if not org_sub:
                return {"allowed": True, "reason": None}

            from api.v1.routes.usage import _get_plan_cached

            plan = _get_plan_cached(db, org_sub.plan_id)
            if not plan:
                return {"allowed": True, "reason": None}

            monthly_limit = org_sub.custom_monthly_limit_usd or plan.monthly_usage_limit_usd
            daily_limit = org_sub.custom_daily_limit_usd or plan.daily_usage_limit_usd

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
                    if ml.monthly_limit_usd:
                        monthly_limit = ml.monthly_limit_usd
                    if ml.daily_limit_usd:
                        daily_limit = ml.daily_limit_usd

            now = datetime.utcnow()
            period_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            daily_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

            monthly_tokens = (
                db.query(func.coalesce(func.sum(AgentTrace.token_usage), 0))
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.user_id == user_id,
                    AgentTrace.created_at >= period_start,
                )
                .scalar()
                or 0
            )
            daily_tokens = (
                db.query(func.coalesce(func.sum(AgentTrace.token_usage), 0))
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.user_id == user_id,
                    AgentTrace.created_at >= daily_start,
                )
                .scalar()
                or 0
            )

            monthly_usd = monthly_tokens * COST_PER_TOKEN_USD
            daily_usd = daily_tokens * COST_PER_TOKEN_USD

            if monthly_limit and monthly_usd >= monthly_limit:
                return {
                    "allowed": False,
                    "reason": "monthly_limit_exceeded",
                    "monthly_usage_usd": round(monthly_usd, 4),
                    "monthly_limit_usd": monthly_limit,
                }
            if daily_limit and daily_usd >= daily_limit:
                return {
                    "allowed": False,
                    "reason": "daily_limit_exceeded",
                    "daily_usage_usd": round(daily_usd, 4),
                    "daily_limit_usd": daily_limit,
                }

        return {"allowed": True, "reason": None}
