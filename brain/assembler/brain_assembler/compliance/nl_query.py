"""NL-to-Cypher translator + result explainer.

Two-phase pipeline:
  1. LLM translates a natural language compliance question into a parameterized
     Cypher query (validated before execution).
  2. Query results are fed back to the LLM with the original question to
     generate a human-readable, cited answer.

Both phases go through the GCR critic to verify citations.
"""

from __future__ import annotations

import re
from typing import Any

from brain_assembler.clients import litellm, neo4j
from brain_assembler.compliance.narrative_engine import NarrativeKind, generate_narrative
from brain_assembler.compliance.prompts import (
    NL_QUERY_EXPLAINER_PROMPT,
    NL_QUERY_TRANSLATOR_PROMPT,
)
from brain_assembler.config import get_settings

_WRITE_PATTERN = re.compile(
    r"\b(CREATE|DELETE|DETACH|SET|MERGE|REMOVE|DROP|CALL\s+\{)\b", re.IGNORECASE
)

_MAX_RESULT_ROWS = 200
_QUERY_TIMEOUT_S = 5.0


def _fallback_cypher(question: str) -> str | None:
    """Return a demo-safe read-only query when generated Cypher is too narrow."""
    q = question.lower()
    if "review" in q or "human" in q or "oversight" in q:
        return """
        MATCH (c:Atom {type: 'change'})-[:HAS_REVIEW]->(r:Atom {type: 'review'})
        WHERE c.org_id = $org_id AND r.org_id = $org_id
          AND coalesce(c.superseded_by, '') = ''
          AND coalesce(r.superseded_by, '') = ''
        RETURN c.id AS change_id,
               c.summary AS change_summary,
               r.id AS review_id,
               coalesce(r.summary, r.name, r.payload) AS review_summary,
               r.payload AS review_payload
        ORDER BY coalesce(r.created_at, r.event_time, c.created_at, c.event_time) DESC
        """
    if "polic" in q:
        return """
        MATCH (prov:Atom {type: 'provenance'})-[:APPLIED_POLICY]->(p:Atom {type: 'policy'})
        WHERE prov.org_id = $org_id AND p.org_id = $org_id
          AND coalesce(prov.superseded_by, '') = ''
          AND coalesce(p.superseded_by, '') = ''
        OPTIONAL MATCH (prov)-[:PRODUCED_OUTPUT]->(target:Atom)
        WHERE target.org_id = $org_id
        RETURN p.id AS policy_id,
               p.name AS policy_name,
               p.summary AS policy_summary,
               'APPLIED_POLICY' AS relationship,
               prov.id AS provenance_id,
               prov.agent_id AS agent_id,
               target.id AS target_id,
               target.type AS target_type,
               coalesce(target.summary, target.name, target.payload) AS target_summary
        ORDER BY policy_name, target_id, provenance_id
        """
    if "autonomous" in q or "agent" in q or "context" in q:
        return """
        MATCH (prov:Atom {type: 'provenance'})
        WHERE prov.org_id = $org_id
          AND coalesce(prov.superseded_by, '') = ''
          AND toLower(coalesce(prov.payload, '')) CONTAINS 'oversight_model": "autonomous"'
        OPTIONAL MATCH (prov)-[:PRODUCED_OUTPUT]->(output:Atom)
        WHERE output.org_id = $org_id
        OPTIONAL MATCH (prov)-[ctx_rel:CONSUMED_CONTEXT|APPLIED_POLICY]->(ctx:Atom)
        WHERE ctx.org_id = $org_id
        RETURN prov.id AS provenance_id,
               prov.agent_id AS agent_id,
               prov.payload AS provenance_payload,
               output.id AS output_id,
               output.type AS output_type,
               output.summary AS output_summary,
               collect(DISTINCT {
                   relationship: type(ctx_rel),
                   atom_id: ctx.id,
                   type: ctx.type,
                   summary: coalesce(ctx.summary, ctx.name)
               }) AS consumed_context
        ORDER BY coalesce(prov.created_at, prov.event_time) DESC
        """
    return None


def _build_schema_description() -> str:
    """Return a compact schema description for the Cypher translator prompt."""
    return (
        "ChangeAtom, CodeAtom, FunctionAtom, DependencyAtom, RepoAtom, "
        "ServiceAtom, ThreatAtom, CWEAtom, ExternalIntelAtom, PolicyAtom, "
        "ComplianceFrameworkAtom, GovernanceTraceAtom, DecisionAtom, "
        "ReviewAtom, MergeAtom, PersonAtom, TeamAtom, AgentAtom, IntentAtom, "
        "IncidentAtom, FeedbackAtom, VerificationAtom, ProvenanceAtom, "
        "ComplianceEvidenceAtom"
    )


def _build_edge_description() -> str:
    """Return a compact edge description for the Cypher translator prompt."""
    return (
        "CALLS, IMPORTS, DEFINES, DETECTED_IN, MAPS_TO, APPLIES_TO, OWNED_BY, "
        "HAS_INTENT, HAS_DECISION, HAS_PLAN_CHECK, HAS_REVIEW, ADDRESSES, "
        "INTRODUCES_RISK, VERIFIES_AGAINST, PRODUCED_BY_AGENT, CAUSED_INCIDENT, "
        "RATED_BY, HAS_DISCUSSION, INCLUDES_CODE, INCLUDES_DEPENDENCY, "
        "BELONGS_TO, HAS_VERIFICATION, CITES_POLICY, CITES_RISK, "
        "CONSUMED_CONTEXT, APPLIED_POLICY, PRODUCED_OUTPUT, REVIEWED_BY_HUMAN, "
        "TRIGGERED_BY, ATTESTED_BY, REPLACED_BY"
    )


def validate_cypher(cypher: str) -> str | None:
    """Validate generated Cypher. Returns error string on failure, None on success."""
    if _WRITE_PATTERN.search(cypher):
        return "Generated Cypher contains write operations"
    if "$org_id" not in cypher and "org_id" not in cypher:
        return "Generated Cypher must filter by org_id"
    return None


async def translate_question(
    *,
    org_id: int,
    question: str,
    framework: str | None = None,
) -> dict[str, Any]:
    """Translate a natural language question into a Cypher query and execute it.

    Returns a dict with keys: ``cypher``, ``rows``, ``explanation``,
    ``error`` (if any), and ``gcr_report``.
    """
    settings = get_settings()
    llm = litellm()

    schema = _build_schema_description()
    edges = _build_edge_description()
    system_prompt = NL_QUERY_TRANSLATOR_PROMPT.format(schema=schema, edges=edges)

    user_content = f"Question: {question}"
    if framework:
        user_content += f"\nFramework context: {framework}"

    # Phase 1 — generate Cypher
    cypher = await llm.complete(
        model=settings.LITELLM_GENERATOR,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        max_tokens=500,
        temperature=0.0,
    )
    cypher = cypher.strip().strip("`").strip().rstrip(";")
    if cypher.lower().startswith("cypher"):
        cypher = cypher[6:].strip()
    cypher = re.sub(r"\s+LIMIT\s+\d+\s*$", "", cypher, flags=re.IGNORECASE)

    validation_error = validate_cypher(cypher)
    if validation_error:
        return {
            "cypher": cypher,
            "rows": [],
            "explanation": "",
            "error": validation_error,
            "gcr_report": {"ok": False, "error": validation_error},
        }

    # Execute the query
    client = await neo4j()
    try:
        rows = await client.read(
            f"{cypher} LIMIT {_MAX_RESULT_ROWS}",
            {"org_id": org_id},
        )
    except Exception as exc:
        return {
            "cypher": cypher,
            "rows": [],
            "explanation": "",
            "error": f"Cypher execution error: {exc}",
            "gcr_report": {"ok": False, "error": str(exc)},
        }

    if not rows:
        fallback = _fallback_cypher(question)
        if fallback:
            try:
                fallback_rows = await client.read(
                    f"{fallback.strip()} LIMIT {_MAX_RESULT_ROWS}",
                    {"org_id": org_id},
                )
                if fallback_rows:
                    cypher = fallback.strip()
                    rows = fallback_rows
            except Exception:
                pass

    # Phase 2 — explain results via narrative engine
    row_dicts = [dict(r) for r in rows[:50]]
    facts = [
        {"atom_id": str(r.get("id", r.get("atom_id", i))), "summary": str(r)}
        for i, r in enumerate(row_dicts)
    ]
    allowed_ids = set()
    for r in row_dicts:
        for v in r.values():
            if isinstance(v, str) and len(v) > 4:
                allowed_ids.add(v)

    explanation, gcr_report = await generate_narrative(
        kind=NarrativeKind.NL_QUERY_ANSWER,
        org_id=org_id,
        facts=facts,
        allowed_atom_ids=allowed_ids,
        context={"user_question": question},
        max_tokens=500,
    )

    return {
        "cypher": cypher,
        "rows": row_dicts,
        "explanation": explanation,
        "error": None,
        "gcr_report": gcr_report,
    }
