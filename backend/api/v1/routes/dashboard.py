"""Executive Dashboard routes.

Exposes a single aggregated endpoint that returns all tiered widget
data for the CognitivTrust decision-engine dashboard.
"""

from fastapi import APIRouter, Depends, Query

from database.db import get_db_session
from services.dashboard_service import DashboardService
from services.rbac import get_current_user

router = APIRouter(
    prefix="/dashboard",
    tags=["Dashboard"],
)


@router.get("/executive-metrics")
async def get_executive_metrics(
    period_days: int = Query(7, ge=1, le=90),
    user: dict = Depends(get_current_user),
):
    """Single aggregated payload for the tiered executive dashboard.

    Returns:
    - **Tier 1** (Immediate): ``risk_score``, ``release_gate``, ``attention_queue``
    - **Tier 2** (Trends): ``severity_trend``, ``finding_churn``, ``time_to_release``
    - **Tier 3** (Diagnostics): ``run_health``, ``top_risky_projects``

    All data is scoped to the authenticated user's org and the given
    ``period_days`` window (default 7).
    """
    org_id = user.get("org_id")
    with get_db_session() as db:
        return DashboardService.get_executive_metrics(db, org_id, period_days=period_days)
