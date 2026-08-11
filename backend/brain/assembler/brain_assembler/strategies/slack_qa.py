"""slack_qa — natural-language Q&A. Supports streaming via the gcr_loop's
generator if the caller passes streaming=True (response shape is the same; the
caller is responsible for the wire-level streaming in this V1)."""

from __future__ import annotations

from typing import Any

from brain_assembler.clients import embedder, neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import decode_stored_payload
from brain_assembler.pipeline import (
    fetch_change,
    fetch_change_neighbors,
    run_pipeline,
)
from brain_assembler.quality.gcr_loop import gcr_loop
from brain_assembler.types import AssembleRequest, ContextBundle


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    return {
        "question": req.inputs.get("question") or req.inputs.get("query", ""),
        "intent": req.inputs.get(
            "intent"
        ),  # ownership / findings / similar / why <chg>
        "subject": req.inputs.get("subject"),  # path / service / change_id / free text
    }


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    intent = (anchor.get("intent") or "").lower()
    subject = anchor.get("subject") or ""
    client = await neo4j()
    out: list[dict[str, Any]] = []

    rows = await client.read(
        """
        MATCH (d:DiscussionAtom)
        WHERE d.org_id = $org_id
        RETURN d {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .payload} AS atom
        ORDER BY d.event_time DESC LIMIT 20
        """,
        {"org_id": req.org_id},
    )
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            out.append(atom)

    # Pull discussions linked to a specific change via HAS_DISCUSSION edges
    if subject:
        linked_rows = await client.read(
            """
            MATCH (c:ChangeAtom {org_id: $org_id})-[:HAS_DISCUSSION]->(d:DiscussionAtom)
            WHERE c.id = $subject OR c.id CONTAINS $subject
            RETURN d {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            ORDER BY d.event_time DESC LIMIT 15
            """,
            {"org_id": req.org_id, "subject": subject},
        )
        seen = {a.get("atom_id") or a.get("id") for a in out}
        for r in linked_rows:
            atom = r["atom"]
            if atom:
                atom = decode_stored_payload(atom)
                atom["atom_id"] = atom.get("id")
                if atom["atom_id"] not in seen:
                    out.append(atom)
                    seen.add(atom["atom_id"])

    if intent == "ownership" and subject:
        rows = await client.read(
            """
            MATCH (c:CodeAtom)
            WHERE c.org_id = $org_id AND c.path STARTS WITH $subject
            OPTIONAL MATCH (c)-[:OWNED_BY]->(p:PersonAtom) WHERE p.org_id = $org_id
            WITH c, collect(DISTINCT p) AS owners
            RETURN c {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom,
                   owners[0..3] AS owners
            LIMIT 30
            """,
            {"org_id": req.org_id, "subject": subject},
        )
        for r in rows:
            atom = r["atom"]
            if atom:
                atom = decode_stored_payload(atom)
                atom["atom_id"] = atom.get("id")
                payload = atom.get("payload") or {}
                payload["owners"] = [
                    {
                        "id": o.get("id"),
                        "handle": (
                            decode_stored_payload(o).get("payload") or {}
                        ).get("handle"),
                    }
                    for o in (r["owners"] or [])
                    if o
                ]
                atom["payload"] = payload
                out.append(atom)
    elif intent == "findings" and subject:
        rows = await client.read(
            """
            MATCH (t:ThreatAtom)-[:DETECTED_IN]->(c:CodeAtom)
            WHERE t.org_id = $org_id AND c.org_id = $org_id
              AND t.superseded_by IS NULL
              AND (c.path CONTAINS $subject OR coalesce(
                  apoc.convert.fromJsonMap(coalesce(t.payload, '{}')).affected_repo,
                  '') = $subject)
              AND t.event_time >= datetime() - duration({days: 90})
            RETURN t {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            ORDER BY t.event_time DESC LIMIT 30
            """,
            {"org_id": req.org_id, "subject": subject},
        )
        for r in rows:
            atom = r["atom"]
            if atom:
                atom = decode_stored_payload(atom)
                atom["atom_id"] = atom.get("id")
                out.append(atom)
        # Subject is a change_id.
        out.extend(
            await fetch_change_neighbors(org_id=req.org_id, change_id=subject, limit=80)
        )
    return out


async def _expand_vector(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    q = anchor.get("question") or ""
    if not q:
        return []
    vectors = await embedder().embed([q])
    if not vectors:
        return []
    qv = vectors[0]
    client = await neo4j()
    rows = await client.read(
        """
        CALL db.index.vector.queryNodes('atom_embedding', 80, $qv)
        YIELD node, score
        WITH node AS n, score
        WHERE n.org_id IN [0, $org_id] AND n.superseded_by IS NULL
          AND n.type IN ['discussion', 'decision', 'review', 'threat',
                         'code', 'function', 'governance_trace', 'policy',
                         'change', 'person', 'verification', 'dependency',
                         'architecture_rule']
        RETURN n {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .payload} AS atom,
               score
        ORDER BY score DESC
        LIMIT 30
        """,
        {"qv": qv, "org_id": req.org_id},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            atom["confidence"] = max(
                float(atom.get("confidence") or 0.5), float(r["score"])
            )
            out.append(atom)
    return out


async def _expand_time(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    return []


async def build(req: AssembleRequest) -> ContextBundle:
    get_settings()
    bundle = await run_pipeline(
        req=req,
        resolve=_resolve,
        expand_graph=_expand_graph,
        expand_vector=_expand_vector,
        expand_time=_expand_time,
        rerank_query=req.inputs.get("question") or "slack qa",
        timeout_ms=2200,
        budget_tokens=6000,
    )

    # Optional NL narrative via GCR (off when assembler timeout is too tight).
    if req.inputs.get("intent") == "why" and req.inputs.get("subject"):
        change = await fetch_change(org_id=req.org_id, change_id=req.inputs["subject"])
        bundle.extras["change"] = change
        try:
            allowed = set(bundle.cite_atom_ids) | ({change["id"]} if change else set())
            facts = [
                {"atom_id": p.atom_id, "summary": p.snippet}
                for p in bundle.provenance[:12]
            ]
            narrative, report = await gcr_loop(
                org_id=req.org_id,
                facts=facts,
                allowed_atom_ids=allowed,
                user_question=req.inputs.get("question")
                or f"why {req.inputs['subject']}",
            )
            bundle.extras["narrative"] = narrative
            bundle.extras["narrative_report"] = report
        except Exception as exc:  # pragma: no cover - LLM down-graceful
            bundle.extras["narrative_error"] = str(exc)

    return bundle
