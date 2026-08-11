"""Governance config/policy cache and trace queries."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple, Union

from sqlalchemy import func
from sqlalchemy.orm import Session

from database.db import get_db_session
from database.models.governance_models import AgentTrace, GovernanceConfig, GovernancePolicy

_policy_cache: Dict[int, Tuple[float, List[GovernancePolicy]]] = {}
_config_cache: Dict[int, Tuple[float, Dict[str, Any]]] = {}
_CACHE_TTL = 60.0


class GovernanceDataManager:
    @staticmethod
    def get_config(db: Session, org_id: int) -> Dict[str, Any]:
        """Return org governance config, auto-creating a default row if absent."""
        row = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
        if not row:
            row = GovernanceConfig(org_id=org_id)
            db.add(row)
            db.commit()
            db.refresh(row)
        return {
            "default_mode": row.default_mode,
            "fail_open": row.fail_open,
            "ide_overrides": row.ide_overrides or {},
            "blocked_commands": row.blocked_commands or [],
            "allowed_domains": row.allowed_domains or [],
        }

    @staticmethod
    def get_policies(db: Session, org_id: int) -> List[GovernancePolicy]:
        now = datetime.now(timezone.utc).timestamp()
        hit = _policy_cache.get(org_id)
        if hit and now - hit[0] < _CACHE_TTL:
            return hit[1]
        rows = (
            db.query(GovernancePolicy)
            .filter(
                GovernancePolicy.org_id == org_id,
                GovernancePolicy.is_active == True,  # noqa: E712
            )
            .order_by(GovernancePolicy.priority.desc())
            .all()
        )
        _policy_cache[org_id] = (now, rows)
        return rows

    @staticmethod
    def invalidate_policies(org_id: int) -> None:
        _policy_cache.pop(org_id, None)

    @staticmethod
    def invalidate_config(org_id: int) -> None:
        _config_cache.pop(org_id, None)

    @staticmethod
    def get_trace_history(
        *,
        db: Session,
        org_id: int,
        page: int,
        page_size: int,
        filters: Dict[str, Any],
    ) -> Tuple[Union[List[AgentTrace], List[dict]], int]:
        q = db.query(AgentTrace).filter(AgentTrace.org_id == org_id)
        if filters.get("event_type"):
            q = q.filter(AgentTrace.event_type == filters["event_type"])
        if filters.get("verdict"):
            q = q.filter(AgentTrace.verdict == filters["verdict"])
        if filters.get("agent_name"):
            q = q.filter(AgentTrace.agent_name == filters["agent_name"])
        if filters.get("repo_name"):
            q = q.filter(AgentTrace.repo_name == filters["repo_name"])
        if filters.get("branch_name"):
            q = q.filter(AgentTrace.branch_name == filters["branch_name"])
        if filters.get("user_email"):
            q = q.filter(AgentTrace.user_email == filters["user_email"])
        total = q.count()
        offset = (page - 1) * page_size
        rows = q.order_by(AgentTrace.created_at.desc()).offset(offset).limit(page_size).all()
        return rows, total

    @staticmethod
    def get_org_stats(org_id: int) -> Dict[str, Any]:
        """Return today's trace verdict counts for the org."""
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        with get_db_session() as session:
            rows = (
                session.query(AgentTrace.verdict, func.count())
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.created_at >= today_start,
                )
                .group_by(AgentTrace.verdict)
                .all()
            )
        result: Dict[str, Any] = {"allow": 0, "block": 0, "warn": 0, "total": 0}
        for verdict, count in rows:
            key = str(verdict).lower() if verdict else "allow"
            if key in result:
                result[key] = count
            result["total"] += count
        return result

    @staticmethod
    def get_recent_traces(org_id: int, limit: int = 20) -> List[dict]:
        """Return the most recent traces for the org, newest first."""
        with get_db_session() as session:
            traces = (
                session.query(AgentTrace)
                .filter(AgentTrace.org_id == org_id)
                .order_by(AgentTrace.created_at.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "id": t.id,
                    "event_type": t.event_type,
                    "agent_name": t.agent_name,
                    "verdict": t.verdict,
                    "reason": t.reason,
                    "user_email": t.user_email,
                    "created_at": t.created_at.isoformat() if t.created_at else None,
                }
                for t in traces
            ]

    @staticmethod
    def buffer_length() -> int:
        """Return the number of items currently in the Redis trace buffer."""
        try:
            from core.redis_pool import get_redis

            r = get_redis()
            return r.llen("ct:governance:trace_buffer")
        except Exception:
            return 0
