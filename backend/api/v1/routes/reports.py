"""
Internal reports API — manual trigger for the daily digest.

Route: POST /v1/internal/reports/daily-digest
Guard: platform-admin role (CTAdmin only).

This lets the team re-run or backfill a digest without touching Celery
directly.  The task is dispatched asynchronously; the response returns the
Celery task ID for polling.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from api.v1.routes.platform_admin import require_platform_admin

router = APIRouter(prefix="/internal/reports", tags=["Internal Reports"])


class DigestRequest(BaseModel):
    report_date: Optional[date] = None


class DigestResponse(BaseModel):
    task_id: str
    report_date: str
    message: str


@router.post(
    "/daily-digest",
    response_model=DigestResponse,
    summary="Manually trigger the daily digest",
)
async def trigger_daily_digest(
    body: DigestRequest = DigestRequest(),
    _admin: dict = Depends(require_platform_admin),
) -> DigestResponse:
    """Enqueue a daily digest run.

    Defaults to yesterday UTC when ``report_date`` is not provided.
    The task runs in the ``low_priority`` queue and completes in < 2 min
    under normal conditions.
    """
    try:
        from tasks.reporting_tasks import daily_digest
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Reporting tasks not available: {exc}",
        ) from exc

    report_date = body.report_date or (date.today() - timedelta(days=1))

    result = daily_digest.apply_async(
        kwargs={"report_date_iso": report_date.isoformat()},
        queue="low_priority",
    )

    return DigestResponse(
        task_id=result.id,
        report_date=str(report_date),
        message=(f"Daily digest for {report_date} queued. Check task {result.id} for status."),
    )
