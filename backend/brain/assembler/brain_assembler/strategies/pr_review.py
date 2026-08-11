"""pr_review — V1 plan §8b 'PR Analysis'.

Bundle: relevant code atoms + past findings + policies that apply +
parent ChangeAtom intent + decisions + external intelligence
(GHSA/NVD advisories, CISA KEV, EPSS scores, CWE classifications,
compliance frameworks, MITRE ATLAS techniques).
"""

from __future__ import annotations

import logging
from typing import Any

from brain_assembler.clients import embedder, neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import wire_ready_record as decode_stored_payload
from brain_assembler.pipeline import (
    fetch_change,
    fetch_change_neighbors,
    run_pipeline,
)
from brain_assembler.types import AssembleRequest, ContextBundle

_log = logging.getLogger(__name__)


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    inputs = req.inputs
    return {
        "repo": inputs.get("repo"),
        "pr_id": inputs.get("pr_id"),
        "change_id": inputs.get("change_id"),
        "files": inputs.get("files", []) or [],
        "diff_summary": inputs.get("diff_summary"),
    }


def _append_nodes(
    out: list[dict[str, Any]],
    rows: list[dict],
    key: str,
) -> int:
    """Decode and append nodes from query result rows. Returns count added."""
    added = 0
    for r in rows:
        node = r[key]
        if node:
            node = decode_stored_payload(node)
            node["atom_id"] = node.get("id")
            out.append(node)
            added += 1
    return added


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    client = await neo4j()
    out: list[dict[str, Any]] = []

    if anchor.get("change_id"):
        change_neighbors = await fetch_change_neighbors(
            org_id=req.org_id, change_id=anchor["change_id"], limit=80
        )
        out.extend(change_neighbors)

    if anchor.get("files"):
        rows = await client.read(
            """
            UNWIND $files AS path
            MATCH (c:CodeAtom {path: path})
            WHERE c.org_id = $org_id AND c.superseded_by IS NULL
            RETURN c {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS code
            """,
            {"files": anchor["files"], "org_id": req.org_id},
        )
        _append_nodes(out, rows, "code")

        fn_rows = await client.read(
            """
            UNWIND $files AS path
            MATCH (f:FunctionAtom {path: path})
            WHERE f.org_id = $org_id AND f.superseded_by IS NULL
            RETURN f {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS func
            """,
            {"files": anchor["files"], "org_id": req.org_id},
        )
        _append_nodes(out, fn_rows, "func")

        if anchor.get("change_id"):
            dep_rows = await client.read(
                """
                MATCH (d:DependencyAtom {change_id: $cid})
                WHERE d.org_id = $org_id AND d.superseded_by IS NULL
                RETURN d {.id, .type, .source_system, .confidence,
                           .event_time, .summary, .change_id, .payload} AS dep
                """,
                {"cid": anchor["change_id"], "org_id": req.org_id},
            )
            _append_nodes(out, dep_rows, "dep")

    pol_rows = await client.read(
        """
        MATCH (p:PolicyAtom)
        WHERE p.org_id = $org_id AND p.superseded_by IS NULL
        RETURN p {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .payload} AS pol
        """,
        {"org_id": req.org_id},
    )
    _append_nodes(out, pol_rows, "pol")

    arch_rows = await client.read(
        """
        MATCH (ar:ArchitectureRuleAtom)
        WHERE ar.org_id = $org_id AND ar.superseded_by IS NULL
        RETURN ar {.id, .type, .source_system, .confidence,
                    .event_time, .summary, .change_id, .payload} AS arch
        """,
        {"org_id": req.org_id},
    )
    _append_nodes(out, arch_rows, "arch")

    # ── External intelligence expansion ──────────────────────────────
    # Each traversal is a separate query to avoid Cartesian products
    # when atoms have many-to-many relationships.
    if anchor.get("change_id"):
        cid = anchor["change_id"]
        params = {"cid": cid, "org_id": req.org_id}

        intel_rows = await client.read(
            """
            MATCH (d:DependencyAtom {change_id: $cid})-[:INTRODUCES_RISK]->(e:ExternalIntelAtom)
            WHERE d.org_id = $org_id
            RETURN DISTINCT e {.id, .type, .source_system, .confidence,
                               .event_time, .summary, .change_id, .payload} AS intel
            LIMIT 20
            """,
            params,
        )
        _append_nodes(out, intel_rows, "intel")

        kev_rows = await client.read(
            """
            MATCH (d:DependencyAtom {change_id: $cid})-[:INTRODUCES_RISK]->(e:ExternalIntelAtom)
                  -[:HAS_KEV_ENTRY]->(k:KnownExploitedAtom)
            WHERE d.org_id = $org_id
            RETURN DISTINCT k {.id, .type, .source_system, .confidence,
                               .event_time, .summary, .change_id, .payload} AS kev
            LIMIT 10
            """,
            params,
        )
        _append_nodes(out, kev_rows, "kev")

        epss_rows = await client.read(
            """
            MATCH (d:DependencyAtom {change_id: $cid})-[:INTRODUCES_RISK]->(e:ExternalIntelAtom)
                  -[:HAS_EPSS_SCORE]->(ep:ExploitabilityAtom)
            WHERE d.org_id = $org_id
            RETURN DISTINCT ep {.id, .type, .source_system, .confidence,
                                .event_time, .summary, .change_id, .payload} AS epss
            LIMIT 10
            """,
            params,
        )
        _append_nodes(out, epss_rows, "epss")

        cwe_rows = await client.read(
            """
            MATCH (t:ThreatAtom {change_id: $cid})-[:MAPS_TO]->(cw:CweAtom)
            WHERE t.org_id = $org_id
            RETURN DISTINCT cw {.id, .type, .source_system, .confidence,
                                .event_time, .summary, .change_id, .payload} AS cwe
            """,
            params,
        )
        _append_nodes(out, cwe_rows, "cwe")

        framework_rows = await client.read(
            """
            MATCH (t:ThreatAtom {change_id: $cid})-[:MAPS_TO]->(cw:CweAtom)
                  -[:MAPS_TO_FRAMEWORK]->(cf:ComplianceFrameworkAtom)
            WHERE t.org_id = $org_id
            RETURN DISTINCT cf {.id, .type, .source_system, .confidence,
                                .event_time, .summary, .change_id, .payload} AS framework
            """,
            params,
        )
        _append_nodes(out, framework_rows, "framework")

        atlas_rows = await client.read(
            """
            MATCH (t:ThreatAtom {change_id: $cid})-[:USES_TECHNIQUE]->(a:AdversarialAiAtom)
            WHERE t.org_id = $org_id
            RETURN a {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atlas
            """,
            params,
        )
        _append_nodes(out, atlas_rows, "atlas")

        disc_rows = await client.read(
            """
            MATCH (c:ChangeAtom {id: $cid, org_id: $org_id})-[:HAS_DISCUSSION]->(d:DiscussionAtom)
            RETURN d {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS disc
            ORDER BY d.event_time DESC LIMIT 10
            """,
            params,
        )
        _append_nodes(out, disc_rows, "disc")

        _log.debug("expand_graph: fetched %d total items incl. external intel", len(out))

    return out


async def _expand_vector(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    if not anchor.get("diff_summary"):
        return []
    vectors = await embedder().embed([anchor["diff_summary"]])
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
        if not atom:
            continue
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
    """Recent decisions touching the same files in the last 90d."""
    if not anchor.get("files"):
        return []
    client = await neo4j()
    rows = await client.read(
        """
        UNWIND $files AS path
        MATCH (d:DecisionAtom)
        WHERE d.org_id = $org_id
          AND d.superseded_by IS NULL
          AND any(f IN coalesce(d.files, []) WHERE f = path)
          AND d.event_time >= datetime() - duration({days: 90})
        WITH DISTINCT d
        ORDER BY d.event_time DESC
        LIMIT 30
        RETURN d {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .payload} AS atom
        """,
        {"files": anchor["files"], "org_id": req.org_id},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if not atom:
            continue
        atom = decode_stored_payload(atom)
        atom["atom_id"] = atom.get("id")
        out.append(atom)
    return out


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    parent_change = (
        await fetch_change(org_id=req.org_id, change_id=req.inputs.get("change_id"))
        if req.inputs.get("change_id")
        else None
    )
    extras: dict[str, Any] = {"parent_change": parent_change}
    rerank_query = (
        req.inputs.get("diff_summary")
        or (parent_change or {}).get("title")
        or "PR review context"
    )
    bundle = await run_pipeline(
        req=req,
        resolve=_resolve,
        expand_graph=_expand_graph,
        expand_vector=_expand_vector,
        expand_time=_expand_time,
        rerank_query=rerank_query,
        timeout_ms=settings.BRAIN_ASSEMBLER_PR_TIMEOUT_MS,
        extras=extras,
    )
    # Phase 2D (plan §4.3 #1): also emit a typed BrainContextBundle so
    # the PR-comment renderer and the IDE / dashboard can consume the
    # same context shape. We import lazily to avoid a circular import on
    # cold start.
    from .change_view import _populate_bundle  # local: shared bucketiser

    typed = _populate_bundle(
        org_id=req.org_id,
        change=parent_change if isinstance(parent_change, dict) else None,
        items=bundle.items,
    )
    typed.strategy = "pr_review"  # type: ignore[assignment]
    bundle.extras["bundle"] = typed.to_envelope()
    return bundle
