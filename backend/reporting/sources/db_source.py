"""
Database source — fetches growth metrics directly from the platform DB.

Queries user signups and organisation creations for the given report date.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import text

logger = logging.getLogger(__name__)


@dataclass
class DbMetrics:
    report_date: date
    new_users: int = 0
    new_orgs: int = 0
    total_users: int = 0
    total_orgs: int = 0
    error: Optional[str] = None


async def fetch_db_metrics(report_date: date) -> DbMetrics:
    """Fetch signup/org metrics for *report_date* from the platform DB."""
    from database.db import SessionLocal

    start = report_date
    end = report_date + timedelta(days=1)

    session = SessionLocal()
    try:
        new_users = int(
            session.execute(
                text("SELECT COUNT(*) FROM users WHERE created_at >= :start AND created_at < :end"),
                {"start": start, "end": end},
            ).scalar()
            or 0
        )
        new_orgs = int(
            session.execute(
                text("SELECT COUNT(*) FROM organizations WHERE created_at >= :start AND created_at < :end"),
                {"start": start, "end": end},
            ).scalar()
            or 0
        )
        total_users = int(session.execute(text("SELECT COUNT(*) FROM users")).scalar() or 0)
        total_orgs = int(session.execute(text("SELECT COUNT(*) FROM organizations")).scalar() or 0)

        return DbMetrics(
            report_date=report_date,
            new_users=new_users,
            new_orgs=new_orgs,
            total_users=total_users,
            total_orgs=total_orgs,
        )

    except Exception as exc:
        logger.exception("db_source: failed to fetch metrics")
        return DbMetrics(report_date=report_date, error=str(exc))

    finally:
        session.close()
