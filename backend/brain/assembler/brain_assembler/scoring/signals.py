"""Async readiness signal extractors."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from brain_assembler.clients import Neo4j


def _as_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    return datetime.now(UTC)


async def signal_plan_check(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})-[:HAS_PLAN_CHECK]->(g:Atom)
        RETURN count(g) AS total,
               sum(CASE WHEN apoc.convert.fromJsonMap(coalesce(g.payload, '{}')).verdict = 'pass' THEN 1 ELSE 0 END) AS passed,
               max(g.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    total = int(row.get("total") or 0)
    return (float(row.get("passed") or 0) / max(1, total), total, _as_dt(row.get("last_event_at")))


async def signal_ci(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime, bool]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})-[:HAS_PLAN_CHECK]->(g:Atom)
        WHERE apoc.convert.fromJsonMap(coalesce(g.payload, '{}')).ci_run_id IS NOT NULL
           OR apoc.convert.fromJsonMap(coalesce(g.payload, '{}')).pipeline IS NOT NULL
        RETURN count(g) AS total_runs,
               sum(toInteger(coalesce(apoc.convert.fromJsonMap(coalesce(g.payload, '{}')).passed, 0))) AS passed,
               sum(toInteger(coalesce(apoc.convert.fromJsonMap(coalesce(g.payload, '{}')).total, 0))) AS total,
               max(g.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    total_runs = int(row.get("total_runs") or 0)
    total = int(row.get("total") or 0)
    return (
        float(row.get("passed") or 0) / max(1, total),
        total_runs,
        _as_dt(row.get("last_event_at")),
        total_runs > 0,
    )


async def signal_risk(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime, list[str]]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})-[:INTRODUCES_RISK]->(r:Atom)
        RETURN collect(coalesce(r.severity, apoc.convert.fromJsonMap(coalesce(r.payload, '{}')).severity, 'low')) AS severities,
               max(r.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    severities = [str(item) for item in row.get("severities") or []]
    burden = sum({"critical": 1.0, "high": 0.5, "medium": 0.2, "low": 0.05}.get(item.lower(), 0.05) for item in severities)
    return (
        max(0.0, 1.0 - min(1.0, burden / 5.0)),
        len(severities),
        _as_dt(row.get("last_event_at")),
        severities,
    )


async def signal_human_review(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})
        OPTIONAL MATCH (c)-[:HAS_DECISION|INCLUDES_CODE]->(a:Atom)
        WITH c, collect(DISTINCT a) AS actions
        OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:Atom)
        RETURN size(actions) AS actions_total, count(DISTINCT r) AS reviewed, max(r.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    actions_total = int(row.get("actions_total") or 0)
    return (
        float(row.get("reviewed") or 0) / max(1, actions_total),
        actions_total,
        _as_dt(row.get("last_event_at")),
    )


async def signal_precedent(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime, list[tuple[str, float, str]]]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})-[s:SIMILAR_CHANGE]->(o:Atom {type:'change'})
        WHERE coalesce(s.similarity, 0.0) >= 0.7
        RETURN collect({
            change_id: o.id,
            similarity: coalesce(s.similarity, 0.0),
            outcome: CASE
                WHEN exists((o)-[:CAUSED_INCIDENT]->(:Atom {type:'incident'})) THEN 'incident'
                WHEN exists((:Atom)-[:ROLLBACK_OF]->(o)) THEN 'rollback'
                ELSE 'clean'
            END
        })[..10] AS precedents
        """,
        {"cid": change_id, "org_id": org_id},
    )
    items = list((rows[0] if rows else {}).get("precedents") or [])
    tuples = [
        (str(item.get("change_id")), float(item.get("similarity", 0.0)), str(item.get("outcome", "unknown")))
        for item in items
    ]
    incident_count = sum(1 for _, _, outcome in tuples if outcome == "incident")
    if not tuples:
        return 0.85, 0, datetime.now(UTC), []
    return 1.0 - incident_count / max(1, len(tuples)), len(tuples), datetime.now(UTC), tuples


async def signal_rollback(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime]:
    rows = await neo.read(
        """
        MATCH (:Atom)-[:ROLLBACK_OF]->(c:Atom {id: $cid, org_id: $org_id, type:'change'})
        RETURN count(*) AS total, max(c.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    total = int(row.get("total") or 0)
    return 1.0 - min(1.0, total / 3.0), total, _as_dt(row.get("last_event_at"))


async def signal_antipattern(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})-[:INTRODUCES_RISK]->(t:Atom {type:'threat'})
        RETURN count(t) AS total, max(t.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    total = int(row.get("total") or 0)
    return 1.0 - min(1.0, total / 3.0), total, _as_dt(row.get("last_event_at"))


async def signal_service_crit(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime, bool]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})
        WITH c, apoc.convert.fromJsonList(coalesce(c.affected_services_json, '[]')) AS services
        OPTIONAL MATCH (svc:Atom {type:'service', org_id:$org_id})
        WHERE svc.id IN services OR svc.name IN services
        RETURN head(collect(coalesce(apoc.convert.fromJsonMap(coalesce(svc.payload, '{}')).criticality, null))) AS criticality,
               count(DISTINCT svc) AS total,
               max(svc.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    criticality = row.get("criticality")
    if criticality is None:
        return 0.0, int(row.get("total") or 0), _as_dt(row.get("last_event_at")), False
    base = {"tier_0": 0.4, "tier_1": 0.6, "tier_2": 0.8, "tier_3": 1.0}.get(str(criticality), 0.6)
    return base, int(row.get("total") or 0), _as_dt(row.get("last_event_at")), True


async def signal_agent_track(
    neo: Neo4j, org_id: int, change_id: str
) -> tuple[float, int, datetime, str]:
    rows = await neo.read(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type:'change'})
        OPTIONAL MATCH (agent:Atom {type:'agent', org_id:$org_id})<-[:PRODUCED_BY_AGENT]-(:Atom {change_id:$cid, org_id:$org_id})
        WITH head(collect(agent)) AS agent
        OPTIONAL MATCH (v:Atom {type:'verification', org_id:$org_id})
        WHERE apoc.convert.fromJsonMap(coalesce(v.payload, '{}')).agent_id = coalesce(agent.name, agent.id)
          AND v.event_time >= datetime() - duration({days: 60})
        RETURN coalesce(apoc.convert.fromJsonMap(coalesce(agent.payload, '{}')).kind, 'human') AS agent_kind,
               count(v) AS total,
               sum(CASE WHEN apoc.convert.fromJsonMap(coalesce(v.payload, '{}')).verdict = 'block' THEN 1 ELSE 0 END) AS blocked,
               max(v.event_time) AS last_event_at
        """,
        {"cid": change_id, "org_id": org_id},
    )
    row = rows[0] if rows else {}
    agent_kind = str(row.get("agent_kind") or "human")
    total = int(row.get("total") or 0)
    blocked = int(row.get("blocked") or 0)
    if agent_kind == "human":
        return 1.0, total, _as_dt(row.get("last_event_at")), agent_kind
    if total < 10:
        rate = blocked / max(1, total)
        value = 0.6 + (1.0 - rate / 0.30) * (total / 10.0) * 0.4
        return max(0.0, min(1.0, value)), total, _as_dt(row.get("last_event_at")), agent_kind
    rate = blocked / max(1, total)
    return 1.0 - min(1.0, rate / 0.30), total, _as_dt(row.get("last_event_at")), agent_kind
