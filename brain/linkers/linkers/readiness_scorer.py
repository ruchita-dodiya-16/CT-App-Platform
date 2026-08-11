"""Pure function readiness scorer — addendum §2.2 (ADR-015).

THE ONLY place where weights live. LLM never touches the score.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from linkers.metrics import READINESS_LATENCY, READINESS_RECOMPUTES
from linkers.neo4j_client import neo

# === The constants ===========================================================
PLAN_CHECK_W = 0.40
RISK_W = 0.25
HUMAN_REVIEW_W = 0.20
PRECEDENT_W = 0.15

SEVERITY_WEIGHT: dict[str, float] = {
    "critical": 1.0,
    "high": 0.5,
    "medium": 0.2,
    "low": 0.05,
}

READY_THRESHOLD = 0.80
WARN_THRESHOLD = 0.60
KNN_K = 10
KNN_MIN_SIM = 0.7


@dataclass(frozen=True)
class ReadinessComponents:
    plan_check_pass_rate: float
    risk_score: float
    human_review_coverage: float
    precedent_safety: float
    sample_sizes: dict[str, int]


@dataclass(frozen=True)
class ReadinessResult:
    score: float
    band: str
    components: ReadinessComponents


def _band(score: float, *, has_critical_risk: bool) -> str:
    if has_critical_risk or score < WARN_THRESHOLD:
        return "blocked"
    if score < READY_THRESHOLD:
        return "warn"
    return "ready"


def score_components(
    *,
    plan_checks_total: int,
    plan_checks_pass: int,
    risks: list[dict[str, Any]],
    actions_total: int,
    actions_reviewed: int,
    precedents_total: int,
    precedents_incident: int,
) -> ReadinessResult:
    plan_check_pass_rate = plan_checks_pass / max(1, plan_checks_total)

    risk_burden = sum(
        SEVERITY_WEIGHT.get(str(r.get("severity", "low")).lower(), 0.05) for r in risks
    )
    risk_score = max(0.0, 1.0 - min(1.0, risk_burden / 5.0))
    has_critical = any(str(r.get("severity", "")).lower() == "critical" for r in risks)

    human_review_coverage = actions_reviewed / max(1, actions_total)
    precedent_safety = 1.0 - (precedents_incident / max(1, precedents_total))

    score = (
        PLAN_CHECK_W * plan_check_pass_rate
        + RISK_W * risk_score
        + HUMAN_REVIEW_W * human_review_coverage
        + PRECEDENT_W * precedent_safety
    )
    score = max(0.0, min(1.0, score))
    band = _band(score, has_critical_risk=has_critical)

    components = ReadinessComponents(
        plan_check_pass_rate=plan_check_pass_rate,
        risk_score=risk_score,
        human_review_coverage=human_review_coverage,
        precedent_safety=precedent_safety,
        sample_sizes={
            "n_plan_checks": plan_checks_total,
            "n_risks": len(risks),
            "n_actions": actions_total,
            "n_precedents": precedents_total,
        },
    )
    return ReadinessResult(score=score, band=band, components=components)


async def compute_for_change(*, change_id: str, org_id: int) -> ReadinessResult:
    """Read counts directly from Neo4j for a single Change. ~1 round-trip."""
    t0 = time.perf_counter()
    rows = await neo.run(
        """
        MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})

        OPTIONAL MATCH (c)-[:HAS_PLAN_CHECK]->(g:Atom)
        WITH c,
             count(g) AS plan_total,
             sum(CASE WHEN apoc.convert.fromJsonMap(coalesce(g.payload, '{}')).verdict = 'pass' THEN 1 ELSE 0 END) AS plan_pass

        OPTIONAL MATCH (c)-[:INTRODUCES_RISK]->(r:Atom)
        WITH c, plan_total, plan_pass, collect(DISTINCT coalesce(r.severity, apoc.convert.fromJsonMap(coalesce(r.payload, '{}')).severity)) AS r_sevs

        OPTIONAL MATCH (c)-[:HAS_DECISION|HAS_VERIFICATION]->(act:Atom)
        WITH c, plan_total, plan_pass, r_sevs,
             count(DISTINCT act) AS act_total,
             sum(CASE WHEN exists((act)<-[:RATES|HAS_REVIEW]-(:Atom {type:'review'}))
                      THEN 1 ELSE 0 END) AS act_reviewed

        OPTIONAL MATCH (c)-[s:SIMILAR_CHANGE]->(other:Atom {type: 'change'})
        WHERE s.similarity >= $min_sim
        WITH c, plan_total, plan_pass, r_sevs, act_total, act_reviewed,
             collect(other) AS precedents

        RETURN
            plan_total, plan_pass,
            [sev IN r_sevs WHERE sev IS NOT NULL] AS risk_severities,
            act_total, act_reviewed,
            size(precedents) AS prec_total,
            size([p IN precedents
                  WHERE exists((p)-[:CAUSED_INCIDENT]->(:Atom {type:'incident'}))]) AS prec_inc
        """,
        {"cid": change_id, "org_id": org_id, "min_sim": KNN_MIN_SIM},
    )
    if not rows:
        result = score_components(
            plan_checks_total=0,
            plan_checks_pass=0,
            risks=[],
            actions_total=0,
            actions_reviewed=0,
            precedents_total=0,
            precedents_incident=0,
        )
    else:
        r = rows[0]
        risks = [{"severity": s} for s in (r.get("risk_severities") or [])]
        result = score_components(
            plan_checks_total=int(r.get("plan_total") or 0),
            plan_checks_pass=int(r.get("plan_pass") or 0),
            risks=risks,
            actions_total=int(r.get("act_total") or 0),
            actions_reviewed=int(r.get("act_reviewed") or 0),
            precedents_total=int(r.get("prec_total") or 0),
            precedents_incident=int(r.get("prec_inc") or 0),
        )
    READINESS_LATENCY.observe(time.perf_counter() - t0)
    READINESS_RECOMPUTES.labels(result.band).inc()
    return result
