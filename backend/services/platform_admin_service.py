"""
Platform / org subscription helpers for API routes.
"""

from typing import Any, Dict, Optional

from database.db import SessionLocal
from database.models.subscription_models import OrgSubscription, SubscriptionPlan


class PlatformAdminService:
    @staticmethod
    def get_org_subscription(org_id: int) -> Optional[Dict[str, Any]]:
        """Subscription row + derived effective_monthly_limit for UI."""
        with SessionLocal() as db:
            row = db.query(OrgSubscription).filter(OrgSubscription.organization_id == org_id).first()
            if not row:
                return None
            plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.id == row.plan_id).first()
            effective_monthly = row.custom_monthly_limit_usd
            if effective_monthly is None and plan is not None:
                effective_monthly = plan.monthly_usage_limit_usd
            return {
                "id": row.id,
                "organization_id": row.organization_id,
                "plan_id": row.plan_id,
                "plan_type": plan.plan_type if plan else None,
                "status": row.status,
                "billing_cycle": row.billing_cycle,
                "current_period_start": row.current_period_start,
                "current_period_end": row.current_period_end,
                "effective_monthly_limit": effective_monthly,
            }
