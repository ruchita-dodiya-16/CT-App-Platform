"""Pre-defined deterministic Cypher queries for executive summaries.

These queries collect aggregate compliance metrics from the knowledge graph.
They are deterministic (never LLM-generated) and feed into the narrative
engine's executive summary prompt.  The LLM synthesizes the numbers into
prose — it does not compute them.
"""

from __future__ import annotations

TOTAL_AGENT_ACTIONS = """
MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(a:AgentAtom)
WHERE c.org_id = $org_id
  AND c.event_time >= datetime($since_iso)
  AND c.superseded_by IS NULL
RETURN count(c) AS total_actions,
       count(DISTINCT a.id) AS distinct_agents
"""

HUMAN_OVERSIGHT_RATE = """
MATCH (c:ChangeAtom)-[:PRODUCED_BY_AGENT]->(a:AgentAtom)
WHERE c.org_id = $org_id
  AND c.event_time >= datetime($since_iso)
  AND c.superseded_by IS NULL
OPTIONAL MATCH (c)-[:HAS_REVIEW]->(r:ReviewAtom)
WHERE r.org_id = $org_id
WITH c, a, count(r) AS review_count
RETURN count(c) AS total,
       count(CASE WHEN review_count > 0 THEN 1 END) AS with_review,
       CASE WHEN count(c) > 0
            THEN toFloat(count(CASE WHEN review_count > 0 THEN 1 END)) / count(c) * 100
            ELSE 0.0
       END AS oversight_pct
"""

VERIFICATION_PASS_FAIL = """
MATCH (v:VerificationAtom)
WHERE v.org_id = $org_id
  AND v.event_time >= datetime($since_iso)
  AND v.superseded_by IS NULL
WITH v, apoc.convert.fromJsonMap(coalesce(v.payload, '{}')) AS p
RETURN p.verdict AS verdict,
       count(v) AS count
ORDER BY count DESC
"""

POLICY_VIOLATIONS_CAUGHT = """
MATCH (v:VerificationAtom)
WHERE v.org_id = $org_id
  AND v.event_time >= datetime($since_iso)
  AND v.superseded_by IS NULL
WITH v, apoc.convert.fromJsonMap(coalesce(v.payload, '{}')) AS p
WHERE p.verdict IN ['block', 'warn']
OPTIONAL MATCH (c:ChangeAtom {id: v.change_id})-[:HAS_REVIEW]->(m:MergeAtom)
WHERE c.org_id = $org_id
RETURN count(CASE WHEN m IS NULL THEN 1 END) AS caught_pre_merge,
       count(CASE WHEN m IS NOT NULL THEN 1 END) AS caught_post_merge
"""

INCIDENT_CORRELATION = """
MATCH (c:ChangeAtom)-[:CAUSED_INCIDENT]->(i:IncidentAtom)
WHERE c.org_id = $org_id
  AND c.event_time >= datetime($since_iso)
  AND c.superseded_by IS NULL
OPTIONAL MATCH (c)-[:PRODUCED_BY_AGENT]->(a:AgentAtom)
RETURN count(DISTINCT i) AS total_incidents,
       count(DISTINCT CASE WHEN a IS NOT NULL THEN i END) AS agent_related,
       count(DISTINCT CASE WHEN a IS NULL THEN i END) AS human_only
"""

AGENT_TRACK_RECORDS = """
MATCH (v:VerificationAtom)
WHERE v.org_id = $org_id
  AND v.event_time >= datetime($since_iso)
  AND v.superseded_by IS NULL
WITH v, apoc.convert.fromJsonMap(coalesce(v.payload, '{}')) AS p
RETURN p.agent_kind AS agent_kind,
       count(v) AS total,
       count(CASE WHEN p.verdict = 'approve' THEN 1 END) AS approved,
       count(CASE WHEN p.verdict = 'warn' THEN 1 END) AS warned,
       count(CASE WHEN p.verdict = 'block' THEN 1 END) AS blocked
ORDER BY total DESC
"""

AGGREGATE_QUERY_REGISTRY: dict[str, str] = {
    "total_agent_actions": TOTAL_AGENT_ACTIONS,
    "human_oversight_rate": HUMAN_OVERSIGHT_RATE,
    "verification_pass_fail": VERIFICATION_PASS_FAIL,
    "policy_violations_caught": POLICY_VIOLATIONS_CAUGHT,
    "incident_correlation": INCIDENT_CORRELATION,
    "agent_track_records": AGENT_TRACK_RECORDS,
}
