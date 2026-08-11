"""Shared helpers for Layer 7 fusion strategies (plan §4.7).

The fusion strategies (``ship_now``, ``design_history``,
``incident_response``, ``expert_finder``, ``org_context``, ``pr_value``)
each pull a per-strategy mix of atom types out of Neo4j, categorise
them into the typed :class:`BrainContextBundle` blocks, and render a
deterministic markdown answer.

To keep individual strategies small and predictable they share:

* :func:`fetch_atoms_by_type` — single-query vector + filter expander
  bounded by a soft per-strategy timeout; never raises.
* :func:`bucket_into_bundle` — atom-type → bundle-block dispatcher
  matching :class:`BrainContextBundle`'s field names.
* :func:`render_facts` — a deterministic line-by-line markdown
  renderer; per-strategy ``build()`` adds the header + verdict.

Citations are emitted by lifting the top-ranked atoms from each
strategy's bundle into a flat list; the platform-side ``ask_brain``
bridge passes them through to :class:`BrainAskResponse`.
"""

from __future__ import annotations

import asyncio
from typing import Any, Iterable

from brain_assembler.clients import embedder, neo4j
from brain_assembler.graph_util import decode_stored_payload

# Mapping from the canonical ``AtomType`` value (n.type) to the bundle
# block + field name. Strategies use this to bucket atoms without
# re-introducing the per-strategy switch statements the contract was
# meant to eliminate.
_TYPE_TO_BLOCK: dict[str, tuple[str, str]] = {
    # work
    "change": ("work", "changes"),
    "ticket": ("work", "tickets"),
    "epic": ("work", "epics"),
    "sprint": ("work", "sprints"),
    "okr": ("work", "okrs"),
    "roadmap_item": ("work", "roadmap_items"),
    # security
    "threat": ("security", "threats"),
    "external_intel": ("security", "external_intel"),
    "known_exploited": ("security", "known_exploited"),
    "exploitability": ("security", "exploitability"),
    "cwe": ("security", "cwes"),
    "mitre_technique": ("security", "mitre_techniques"),
    "secret_leak": ("security", "secret_leaks"),
    "license": ("security", "licenses"),
    "sbom": ("security", "sboms"),
    "architecture_rule": ("security", "architecture_rules"),
    # history
    "decision": ("history", "decisions"),
    "meeting_decision": ("history", "meeting_decisions"),
    "rfc": ("history", "rfcs"),
    "adr": ("history", "adrs"),
    "document": ("history", "documents"),
    "postmortem": ("history", "postmortems"),
    "runbook": ("history", "runbooks"),
    "pattern": ("history", "patterns"),
    "antipattern": ("history", "antipatterns"),
    "library_recommendation": ("history", "library_recommendations"),
    "governance_trace": ("history", "governance_trace_recurrence"),
    "discussion": ("history", "documents"),  # narrative bucket
    # ownership
    "person": ("ownership", "people"),
    "team": ("ownership", "teams"),
    "expertise": ("ownership", "expertise"),
    "on_call": ("ownership", "on_call"),
    "presence": ("ownership", "presence"),
    "live_activity": ("ownership", "live_activity"),
    "access_grant": ("ownership", "access_grants"),
    "jit_access": ("ownership", "jit_access"),
    "permission_request": ("ownership", "permission_requests"),
    # operating
    "time_window": ("operating", "time_windows"),
    "capacity": ("operating", "capacity"),
    "slo_budget": ("operating", "slo_budgets"),
    "incident": ("operating", "incidents"),
    "runtime_error": ("operating", "runtime_errors"),
    "alert": ("operating", "alerts"),
    "performance": ("operating", "performance"),
    "feature_flag": ("operating", "feature_flags"),
    "deploy": ("operating", "deploys"),
    "release": ("operating", "releases"),
    "rollback": ("operating", "rollbacks"),
    "canary": ("operating", "canaries"),
    "build_artifact": ("operating", "build_artifacts"),
    "ci_run": ("operating", "ci_runs"),
    "cost": ("operating", "cost"),
    # business
    "customer": ("business", "customers"),
    "customer_impact": ("business", "customer_impacts"),
    "commitment": ("business", "commitments"),
    "business_metric": ("business", "business_metrics"),
    # compliance
    "compliance_evidence": ("compliance", "evidence"),
    "provenance": ("compliance", "provenance"),
    "policy_exception": ("compliance", "policy_exceptions"),
    "data_classification": ("compliance", "data_classifications"),
    "review": ("compliance", "reviews"),
    "agent": ("compliance", "agents"),
    "verification": ("compliance", "verifications"),
    "compliance_framework": ("compliance", "compliance_frameworks"),
    "policy": ("compliance", "reviews"),  # bucket org policies as review items
}


async def fetch_atoms_by_type(
    *,
    org_id: int,
    types: Iterable[str],
    query: str | None = None,
    limit_per_type: int = 12,
    timeout_s: float = 0.8,
) -> list[dict[str, Any]]:
    """Pull recent atoms matching ``types`` plus an optional vector top-N.

    The strategies don't all need both signals — ``query`` is optional.
    The function NEVER raises; on any timeout / Neo4j outage it returns
    whatever it managed to collect before the deadline (possibly an
    empty list). Callers should treat an empty result as "no data"
    not "Brain is down" — the per-strategy ``degraded`` flag is set by
    the calling pipeline based on the bundle as a whole.
    """
    types = list({(t or "").lower() for t in types if t})
    if not types:
        return []
    out: list[dict[str, Any]] = []
    client = await neo4j()
    try:
        # Recent-by-type pull (matches the strategy doc "always include
        # the latest few of each type" pattern). Bounded by the soft
        # per-strategy timeout.
        rows = await asyncio.wait_for(
            client.read(
                """
                MATCH (n:Atom)
                WHERE n.org_id IN [0, $org_id]
                  AND n.superseded_by IS NULL
                  AND n.type IN $types
                RETURN n {.id, .type, .source_system, .confidence,
                           .event_time, .summary, .change_id, .repo,
                           .payload} AS atom
                ORDER BY n.event_time DESC
                LIMIT $limit
                """,
                {"org_id": org_id, "types": types, "limit": limit_per_type * len(types)},
            ),
            timeout=timeout_s,
        )
        for r in rows:
            atom = r["atom"]
            if not atom:
                continue
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            out.append(atom)
    except (asyncio.TimeoutError, Exception):
        # Best-effort. The caller's pipeline marks degraded; we
        # specifically swallow here to keep the fusion answer renderable.
        pass

    if not query:
        return out

    try:
        vectors = await embedder().embed([query])
    except Exception:
        vectors = None
    if not vectors:
        return out
    qv = vectors[0]
    try:
        sim_rows = await asyncio.wait_for(
            client.read(
                """
                CALL db.index.vector.queryNodes('atom_embedding', 200, $qv)
                YIELD node, score
                WITH node AS n, score
                WHERE n.org_id IN [0, $org_id]
                  AND n.superseded_by IS NULL
                  AND n.type IN $types
                RETURN n {.id, .type, .source_system, .confidence,
                           .event_time, .summary, .change_id, .repo,
                           .payload} AS atom,
                       score
                ORDER BY score DESC
                LIMIT 30
                """,
                {"qv": qv, "org_id": org_id, "types": types},
            ),
            timeout=timeout_s,
        )
        seen = {a.get("atom_id") for a in out}
        for r in sim_rows:
            atom = r["atom"]
            if not atom:
                continue
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            if atom["atom_id"] in seen:
                continue
            seen.add(atom["atom_id"])
            atom["confidence"] = max(
                float(atom.get("confidence") or 0.5), float(r["score"])
            )
            out.append(atom)
    except (asyncio.TimeoutError, Exception):
        pass

    return out


def bucket_into_bundle(atoms: list[dict[str, Any]]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Categorise atoms into the BrainContextBundle block shape.

    Returns a dict matching ``BrainContextBundle.model_dump()['work']``
    etc. so consumers can ``bundle = BrainContextBundle(work=…,
    security=…)`` without further translation. Unknown atom types are
    dropped; the strategy's renderer decides whether to surface them
    elsewhere.
    """
    blocks: dict[str, dict[str, list[dict[str, Any]]]] = {
        "work": {},
        "security": {},
        "history": {},
        "ownership": {},
        "operating": {},
        "business": {},
        "compliance": {},
    }
    for atom in atoms:
        t = (atom.get("type") or "").lower()
        target = _TYPE_TO_BLOCK.get(t)
        if not target:
            continue
        block, field = target
        blocks[block].setdefault(field, []).append(_project_atom(atom))
    return blocks


def _project_atom(atom: dict[str, Any]) -> dict[str, Any]:
    """Trim an atom down to the BundleSlice citation shape.

    We keep the fields the renderer + Platform-side citation builder
    use, and drop the heavy payload by default. Strategies that need
    payload-level detail can re-include it via ``payload_keys``.
    """
    out = {
        "atom_id": atom.get("atom_id") or atom.get("id"),
        "type": atom.get("type"),
        "summary": atom.get("summary"),
        "confidence": atom.get("confidence"),
        "event_time": str(atom.get("event_time") or ""),
        "source_system": atom.get("source_system"),
        "change_id": atom.get("change_id"),
        "repo": atom.get("repo"),
    }
    payload = atom.get("payload")
    if isinstance(payload, dict):
        # Surface the common URL-like fields so citations get a clickable
        # link without forcing every renderer to sniff payloads.
        for key in ("url", "html_url", "permalink", "pr_url", "channel_url"):
            if payload.get(key):
                out["url"] = payload[key]
                break
        for key in ("title", "name", "headline"):
            if payload.get(key):
                out.setdefault("headline", payload[key])
                break
    out.setdefault("headline", out.get("summary") or out.get("atom_id"))
    return out


def render_facts(blocks: dict[str, dict[str, list[dict[str, Any]]]]) -> str:
    """Render a deterministic markdown bullet list from the bundle blocks.

    Strategies use this for the "Evidence" section of the answer. It's
    deliberately format-stable so a smoke test can grep for "On-call:"
    etc. without depending on LLM output.
    """
    lines: list[str] = []
    for block_name, fields in blocks.items():
        for field, items in fields.items():
            if not items:
                continue
            heading = field.replace("_", " ").capitalize()
            lines.append(f"- **{heading}** ({block_name}):")
            for item in items[:5]:
                head = item.get("headline") or item.get("summary") or item.get("atom_id")
                lines.append(f"  - {head}")
    if not lines:
        return "_No evidence available in Brain for this query._"
    return "\n".join(lines)


def collect_citations(
    blocks: dict[str, dict[str, list[dict[str, Any]]]],
    *,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Flatten the block dict into a flat citation list, capped at ``limit``.

    Citations preserve the headline + url + type so the Platform
    response can render them without re-reading payloads.
    """
    out: list[dict[str, Any]] = []
    for fields in blocks.values():
        for items in fields.values():
            for item in items:
                aid = item.get("atom_id")
                if not aid:
                    continue
                out.append(
                    {
                        "atom_id": aid,
                        "headline": item.get("headline")
                        or item.get("summary")
                        or aid,
                        "url": item.get("url"),
                        "type": item.get("type"),
                        "confidence": item.get("confidence"),
                    }
                )
                if len(out) >= limit:
                    return out
    return out
