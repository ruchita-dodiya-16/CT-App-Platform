"""Seed the polished multi-industry Brain graph demo.

This script runs inside the ``brain-api`` container. The wrapper script copies a
JSON payload to ``/tmp/full_demo_seed_payload.json`` before invoking it.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from neo4j import GraphDatabase


STATUSES = ["approved", "reviewing", "blocked", "deployed", "intent"]
BANDS = ["ready", "warn", "blocked", "ready", "warn"]
READINESS = [91, 68, 24, 96, 73]
VERDICTS = ["pass", "warn", "block", "pass", "warn"]

CYPHER = """
MERGE (c:Atom:ChangeAtom {id:$change_id, org_id:$org_id})
SET c.change_id=$change_id, c.atom_id=$change_id, c.type='change', c.status=$status,
    c.display_title=$title, c.title=$title, c.summary=$summary, c.repo_name=$repo,
    c.repository=$repo, c.repo=$repo, c.pr_number=$pr_number, c.pr_url=$pr_url,
    c.branch=$branch, c.owner=$owner, c.primary_owner=$owner,
    c.readiness_score=$score, c.readiness_band=$band, c.readiness_missing_signals=$missing,
    c.readiness_confidence=0.88,
    c.readiness_blocker=CASE WHEN $band='blocked' THEN 'approval_required' ELSE null END,
    c.risk_count=$risk_count, c.decision_count=$decision_count,
    c.last_event_at=datetime($ts), c.updated_at=datetime($ts),
    c.created_at=datetime($ts), c.event_time=datetime($ts),
    c.demo_seed=true, c.demo_full_seed=true, c.demo_industry=$industry,
    c.source_system='demo_full_seed', c.superseded_by=null, c.hidden_for_demo=false
MERGE (v:Atom:VerificationAtom {id:$verification_id, org_id:$org_id})
SET v.atom_id=$verification_id, v.type='verification', v.title='Verification for '+$title,
    v.summary='Automated evidence, policy, and readiness verification for demo change.',
    v.verdict=$verdict, v.score=toFloat($score)/100.0, v.reasons=$missing,
    v.created_at=datetime($ts), v.event_time=datetime($ts),
    v.demo_seed=true, v.demo_full_seed=true, v.demo_industry=$industry,
    v.superseded_by=null, v.hidden_for_demo=false
MERGE (p:Atom:PolicyAtom {id:$policy_id, org_id:$org_id})
SET p.atom_id=$policy_id, p.type='policy', p.title=$policy_title, p.name=$policy_title,
    p.version='demo-1',
    p.summary='Company-specific policy mapped to this change for demo governance review.',
    p.created_at=datetime($ts), p.event_time=datetime($ts),
    p.demo_seed=true, p.demo_full_seed=true, p.demo_industry=$industry,
    p.superseded_by=null, p.hidden_for_demo=false
MERGE (gt:Atom:GovernanceTraceAtom {id:$trace_id, org_id:$org_id})
SET gt.atom_id=$trace_id, gt.type='governance_trace', gt.title='Governance trace for '+$title,
    gt.policy_id=$policy_id, gt.result=CASE WHEN $band='blocked' THEN 'block' ELSE 'allow' END,
    gt.pass_rate=CASE WHEN $band='blocked' THEN 0.42 ELSE 0.96 END,
    gt.summary='Policy execution trace used for compliance control evidence.',
    gt.created_at=datetime($ts), gt.event_time=datetime($ts),
    gt.demo_seed=true, gt.demo_full_seed=true, gt.demo_industry=$industry,
    gt.superseded_by=null, gt.hidden_for_demo=false
MERGE (d:Atom:DecisionAtom {id:$decision_id, org_id:$org_id})
SET d.atom_id=$decision_id, d.type='decision', d.title=$decision_title,
    d.summary='Release decision with owner, evidence, and policy context.', d.repo=$repo,
    d.verdict=CASE WHEN $band='blocked' THEN 'blocked' ELSE 'approved' END,
    d.payload='{ "pr_number": '+toString($pr_number)+' }', d.change_id=$change_id,
    d.created_at=datetime($ts), d.event_time=datetime($ts),
    d.demo_seed=true, d.demo_full_seed=true, d.demo_industry=$industry,
    d.superseded_by=null, d.hidden_for_demo=false
MERGE (r:Atom {id:$risk_id, org_id:$org_id})
SET r:ReviewAtom:RiskAtom,
    r.atom_id=$risk_id, r.type='risk', r.title=$risk_title,
    r.reviewer=$owner, r.is_human=true,
    r.summary=CASE WHEN $risk_count=0
        THEN 'No active risk after verification.'
        ELSE 'Open risk requires governance attention before promotion.' END,
    r.severity=CASE WHEN $risk_count>=5 THEN 'critical'
        WHEN $risk_count>0 THEN 'medium' ELSE 'low' END,
    r.created_at=datetime($ts), r.event_time=datetime($ts),
    r.demo_seed=true, r.demo_full_seed=true, r.demo_industry=$industry,
    r.superseded_by=null, r.hidden_for_demo=false
MERGE (t:Atom:TicketAtom {id:$ticket_id, org_id:$org_id})
SET t.atom_id=$ticket_id, t.type='ticket', t.title=$ticket_title, t.key=$ticket_key,
    t.summary='Provider ticket connected to repo, policy, and Brain change.',
    t.created_at=datetime($ts), t.event_time=datetime($ts),
    t.demo_seed=true, t.demo_full_seed=true, t.demo_industry=$industry,
    t.superseded_by=null, t.hidden_for_demo=false
MERGE (doc:Atom:KnowledgeAtom {id:$doc_id, org_id:$org_id})
SET doc.atom_id=$doc_id, doc.type='knowledge', doc.title=$doc_title,
    doc.summary='Runbook or design evidence linked to this governed change.',
    doc.created_at=datetime($ts), doc.event_time=datetime($ts),
    doc.demo_seed=true, doc.demo_full_seed=true, doc.demo_industry=$industry,
    doc.superseded_by=null, doc.hidden_for_demo=false
MERGE (a:Atom:AgentAtom {id:$agent_id, org_id:$org_id})
SET a.atom_id=$agent_id, a.type='agent', a.name=$agent_name, a.title=$agent_name,
    a.agent_kind='governance',
    a.summary='Agent activity source for demo governance and Brain readiness.',
    a.created_at=datetime($ts), a.event_time=datetime($ts),
    a.demo_seed=true, a.demo_full_seed=true, a.demo_industry=$industry,
    a.superseded_by=null, a.hidden_for_demo=false
MERGE (c)-[:HAS_VERIFICATION]->(v)
MERGE (c)-[:HAS_PLAN_CHECK]->(gt)
MERGE (c)-[:HAS_DECISION]->(d)
MERGE (c)-[:HAS_REVIEW]->(r)
MERGE (c)-[:TRACKED_BY]->(t)
MERGE (c)-[:CONSUMED_CONTEXT]->(doc)
MERGE (c)-[:PRODUCED_BY_AGENT]->(a)
MERGE (d)-[:BASED_ON_POLICY]->(p)
MERGE (v)-[:VERIFIES_POLICY]->(p)
MERGE (gt)-[:APPLIED_POLICY]->(p)
MERGE (r)-[:MITIGATED_BY]->(doc)
"""

GAP_CYPHER = """
MERGE (c:Atom:ChangeAtom {id:$change_id, org_id:$org_id})
SET c.change_id=$change_id, c.atom_id=$change_id, c.type='change',
    c.status='blocked', c.display_title=$title, c.title=$title,
    c.summary=$summary, c.repo_name=$repo, c.repository=$repo, c.repo=$repo,
    c.pr_number=99, c.pr_url=$pr_url, c.branch=$branch,
    c.owner=$owner, c.primary_owner=$owner,
    c.readiness_score=18, c.readiness_band='blocked',
    c.readiness_missing_signals=['review_id', 'human_reviewer', 'rollback_plan'],
    c.readiness_confidence=0.91,
    c.readiness_blocker='Missing human review and rollback evidence.',
    c.risk_count=3, c.decision_count=1,
    c.last_event_at=datetime($ts), c.updated_at=datetime($ts),
    c.created_at=datetime($ts), c.event_time=datetime($ts),
    c.demo_seed=true, c.demo_full_seed=true, c.demo_gap_seed=true,
    c.demo_industry=$industry, c.source_system='demo_full_seed',
    c.superseded_by=null, c.hidden_for_demo=false
MERGE (v:Atom:VerificationAtom {id:$verification_id, org_id:$org_id})
SET v.atom_id=$verification_id, v.type='verification',
    v.title='Automated verification for '+$title,
    v.summary='Automated checks passed, but human review is still missing.',
    v.verdict='warn', v.score=0.74, v.reasons=['human_review_missing'],
    v.created_at=datetime($ts), v.event_time=datetime($ts),
    v.demo_seed=true, v.demo_full_seed=true, v.demo_gap_seed=true,
    v.demo_industry=$industry, v.superseded_by=null, v.hidden_for_demo=false
MERGE (p:Atom:PolicyAtom {id:$policy_id, org_id:$org_id})
SET p.atom_id=$policy_id, p.type='policy', p.title=$policy_title, p.name=$policy_title,
    p.version='demo-1',
    p.summary='Policy requires human review before this change can be released.',
    p.created_at=datetime($ts), p.event_time=datetime($ts),
    p.demo_seed=true, p.demo_full_seed=true, p.demo_gap_seed=true,
    p.demo_industry=$industry, p.superseded_by=null, p.hidden_for_demo=false
MERGE (gt:Atom:GovernanceTraceAtom {id:$trace_id, org_id:$org_id})
SET gt.atom_id=$trace_id, gt.type='governance_trace',
    gt.title='Governance trace for '+$title,
    gt.policy_id=$policy_id, gt.result='warn', gt.pass_rate=0.72,
    gt.summary='Policy checks ran, but the human-review evidence field is missing.',
    gt.created_at=datetime($ts), gt.event_time=datetime($ts),
    gt.demo_seed=true, gt.demo_full_seed=true, gt.demo_gap_seed=true,
    gt.demo_industry=$industry, gt.superseded_by=null, gt.hidden_for_demo=false
MERGE (d:Atom:DecisionAtom {id:$decision_id, org_id:$org_id})
SET d.atom_id=$decision_id, d.type='decision', d.title=$decision_title,
    d.summary='Release decision is waiting for human review evidence.',
    d.repo=$repo, d.verdict='pending_review',
    d.payload='{ "pr_number": 99 }', d.change_id=$change_id,
    d.created_at=datetime($ts), d.event_time=datetime($ts),
    d.demo_seed=true, d.demo_full_seed=true, d.demo_gap_seed=true,
    d.demo_industry=$industry, d.superseded_by=null, d.hidden_for_demo=false
MERGE (t:Atom:TicketAtom {id:$ticket_id, org_id:$org_id})
SET t.atom_id=$ticket_id, t.type='ticket', t.title=$ticket_title, t.key=$ticket_key,
    t.summary='Open compliance gap demo ticket requiring evidence remediation.',
    t.created_at=datetime($ts), t.event_time=datetime($ts),
    t.demo_seed=true, t.demo_full_seed=true, t.demo_gap_seed=true,
    t.demo_industry=$industry, t.superseded_by=null, t.hidden_for_demo=false
MERGE (doc:Atom:KnowledgeAtom {id:$doc_id, org_id:$org_id})
SET doc.atom_id=$doc_id, doc.type='knowledge', doc.title=$doc_title,
    doc.summary='Rollback runbook exists, but human review evidence has not been attached.',
    doc.created_at=datetime($ts), doc.event_time=datetime($ts),
    doc.demo_seed=true, doc.demo_full_seed=true, doc.demo_gap_seed=true,
    doc.demo_industry=$industry, doc.superseded_by=null, doc.hidden_for_demo=false
MERGE (a:Atom:AgentAtom {id:$agent_id, org_id:$org_id})
SET a.atom_id=$agent_id, a.type='agent', a.name=$agent_name, a.title=$agent_name,
    a.agent_kind='governance',
    a.summary='Agent detected missing evidence but cannot approve the change.',
    a.created_at=datetime($ts), a.event_time=datetime($ts),
    a.demo_seed=true, a.demo_full_seed=true, a.demo_gap_seed=true,
    a.demo_industry=$industry, a.superseded_by=null, a.hidden_for_demo=false
MERGE (c)-[:HAS_VERIFICATION]->(v)
MERGE (c)-[:HAS_PLAN_CHECK]->(gt)
MERGE (c)-[:HAS_DECISION]->(d)
MERGE (c)-[:TRACKED_BY]->(t)
MERGE (c)-[:CONSUMED_CONTEXT]->(doc)
MERGE (c)-[:PRODUCED_BY_AGENT]->(a)
MERGE (d)-[:BASED_ON_POLICY]->(p)
MERGE (v)-[:VERIFIES_POLICY]->(p)
MERGE (gt)-[:APPLIED_POLICY]->(p)
"""


def _load_packs() -> list[dict[str, Any]]:
    with open("/tmp/full_demo_seed_payload.json", encoding="utf-8") as handle:
        return json.load(handle)


def _merge_change(tx: Any, pack: dict[str, Any], repo: dict[str, Any], idx: int) -> None:
    ticket = pack["tickets"][idx % len(pack["tickets"])] if pack["tickets"] else {}
    doc = pack["docs"][idx % len(pack["docs"])] if pack["docs"] else {}
    policy = pack["policies"][idx % len(pack["policies"])] if pack["policies"] else {}

    industry = pack["industry"]
    org_id = pack["org_id"]
    company = pack["org"]["name"]
    repo_full = f"jimil-ct/{industry}-{repo['name']}"
    status = STATUSES[idx % len(STATUSES)]
    band = BANDS[idx % len(BANDS)]
    score = READINESS[idx % len(READINESS)]
    ticket_key = ticket.get("key") or repo.get("primary_initiative") or f"{industry.upper()}-{100 + idx}"
    change_id = f"demo:{industry}:change:{repo['id']}:{ticket_key}"
    ts = (datetime.now(timezone.utc) - timedelta(hours=(idx * 6) + org_id)).isoformat()
    title = f"{ticket_key}: {repo['name']} governed delivery"
    risk_count = 0 if band == "ready" else (2 if band == "warn" else 5)
    missing = [] if band == "ready" else (
        ["human_review", "evidence_link"] if band == "warn" else ["approval", "rollback_plan", "data_scope"]
    )

    tx.run(
        CYPHER,
        {
            "org_id": org_id,
            "industry": industry,
            "repo": repo_full,
            "change_id": change_id,
            "status": status,
            "band": band,
            "score": score,
            "risk_count": risk_count,
            "decision_count": 2 if status in {"approved", "deployed"} else 1,
            "owner": f"{industry}.owner",
            "title": title,
            "summary": f"{company} demo change for {repo['name']}: {repo.get('description') or 'industry workflow'}",
            "pr_number": idx + 1,
            "pr_url": f"https://github.com/{repo_full}/pull/1",
            "branch": f"demo/{ticket_key.lower()}-{repo['name']}",
            "ts": ts,
            "missing": missing,
            "verification_id": f"{change_id}:verification",
            "verdict": VERDICTS[idx % len(VERDICTS)],
            "policy_id": f"{change_id}:policy",
            "policy_title": policy.get("title") or policy.get("name") or f"{company} policy gate",
            "trace_id": f"{change_id}:trace",
            "decision_id": f"{change_id}:decision",
            "decision_title": f"{ticket_key} release decision",
            "risk_id": f"{change_id}:risk",
            "risk_title": f"{ticket_key} risk review",
            "ticket_id": f"{change_id}:ticket",
            "ticket_key": ticket_key,
            "ticket_title": ticket.get("title") or title,
            "doc_id": f"{change_id}:doc",
            "doc_title": doc.get("title") or f"{company} runbook",
            "agent_id": f"demo:{industry}:agent:governance",
            "agent_name": "CognitivTrust Demo Governance Agent",
        },
    )


def _merge_gap_change(tx: Any, pack: dict[str, Any]) -> None:
    industry = pack["industry"]
    org_id = pack["org_id"]
    company = pack["org"]["name"]
    repo = pack["repos"][0]
    repo_full = f"jimil-ct/{industry}-{repo['name']}"
    ticket = pack["tickets"][0] if pack["tickets"] else {}
    ticket_key = ticket.get("key") or repo.get("primary_initiative") or f"{industry.upper()}-GAP"
    change_id = f"demo:{industry}:gap:missing-evidence"
    ts = (datetime.now(timezone.utc) - timedelta(minutes=org_id)).isoformat()
    title = f"GAP-DEMO: {company} missing release evidence"
    tx.run(
        GAP_CYPHER,
        {
            "org_id": org_id,
            "industry": industry,
            "repo": repo_full,
            "change_id": change_id,
            "title": title,
            "summary": (
                f"Intentional demo gap for {company}: release evidence is incomplete "
                "so Compliance Gaps can show what is missing and how remediation is explained."
            ),
            "pr_url": f"https://github.com/{repo_full}/pull/99",
            "branch": f"demo/{ticket_key.lower()}-missing-evidence",
            "owner": f"{industry}.security",
            "ts": ts,
            "ticket_id": f"{change_id}:ticket",
            "ticket_key": f"{ticket_key}-GAP",
            "ticket_title": f"{ticket_key}: complete release evidence",
            "verification_id": f"{change_id}:verification",
            "policy_id": f"{change_id}:policy",
            "policy_title": f"{company} human review policy",
            "trace_id": f"{change_id}:trace",
            "decision_id": f"{change_id}:decision",
            "decision_title": f"{ticket_key}: pending human review",
            "doc_id": f"{change_id}:doc",
            "doc_title": f"{company} rollback runbook",
            "agent_id": f"demo:{industry}:agent:gap-detector",
            "agent_name": "CognitivTrust Gap Detection Agent",
        },
    )


def main() -> None:
    uri = os.environ["NEO4J_URI"]
    user = os.environ.get("NEO4J_USER", "neo4j")
    password = os.environ["NEO4J_PASSWORD"]
    driver = GraphDatabase.driver(uri, auth=(user, password))

    with driver.session() as session:
        for pack in _load_packs():
            org_id = pack["org_id"]
            session.run(
                """
                MATCH (n:Atom {org_id:$org_id})
                WHERE coalesce(n.demo_full_seed,false)=false
                SET n.superseded_by='demo_full_seed_hidden', n.hidden_for_demo=true
                """,
                org_id=org_id,
            )
            for idx, repo in enumerate(pack["repos"]):
                session.execute_write(_merge_change, pack, repo, idx)
            session.execute_write(_merge_gap_change, pack)
            row = session.run(
                "MATCH (c:ChangeAtom {org_id:$org_id}) "
                "WHERE c.superseded_by IS NULL RETURN count(c) AS n",
                org_id=org_id,
            ).single()
            rel = session.run(
                "MATCH (:Atom {org_id:$org_id})-[r]-(:Atom {org_id:$org_id}) "
                "WHERE startNode(r).superseded_by IS NULL AND endNode(r).superseded_by IS NULL "
                "RETURN count(r) AS n",
                org_id=org_id,
            ).single()
            print(f"org {org_id} {pack['industry']} visible_changes {row['n']} visible_rels {rel['n']}")

    driver.close()


if __name__ == "__main__":
    main()
