"""ide_guidance — V1 plan §8b 'IDE hook guidance'.

Bundle: applicable rules + similar past code + recent findings + Change-scoped
prior decisions. Hard 500ms p95 budget.
"""

from __future__ import annotations

import asyncio
from typing import Any

from brain_assembler.clients import embedder, neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import decode_stored_payload
from brain_assembler.pipeline import (
    fetch_change,
    fetch_change_neighbors,
    run_pipeline,
)
from brain_assembler.strategies._ide_signals import collect_signals
from brain_assembler.types import AssembleRequest, ContextBundle
from brain_core.bundle import (
    BrainContextBundle,
    BundleSlice,
)


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    return {
        "prompt": req.inputs.get("prompt") or req.inputs.get("query", ""),
        "files": req.inputs.get("files", []) or [],
        "change_id": req.inputs.get("change_id"),
        "agent_kind": req.inputs.get("agent_kind"),
        "repo": req.inputs.get("repo_full_name") or req.inputs.get("repo"),
    }


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if anchor.get("change_id"):
        out.extend(
            await fetch_change_neighbors(
                org_id=req.org_id, change_id=anchor["change_id"], limit=40
            )
        )

    if anchor.get("files"):
        client = await neo4j()
        # Path-anchored graph expansion. Each UNION branch matches a glob-list
        # field (``linked_files_glob`` / ``scope_path_glob`` /
        # ``affected_files_glob``) against the workspace file set so the
        # caller gets back only the atoms that actually apply to the open
        # files. The IDE / MCP critic prompts then surface them inline.
        rows = await client.read(
            """
            UNWIND $files AS path
            MATCH (p:PolicyAtom)
            WHERE p.org_id = $org_id
              AND p.superseded_by IS NULL
              AND any(g IN coalesce(p.scope_path_glob, []) WHERE path STARTS WITH g)
            RETURN p {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (t:ThreatAtom)-[:DETECTED_IN]->(c:CodeAtom {path: path})
            WHERE t.org_id = $org_id AND c.org_id = $org_id
              AND t.superseded_by IS NULL
              AND t.event_time >= datetime() - duration({days: 30})
            RETURN t {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (ar:ArchitectureRuleAtom)
            WHERE ar.org_id = $org_id
              AND ar.superseded_by IS NULL
              AND any(g IN coalesce(ar.scope_path_glob, []) WHERE path STARTS WITH g)
            RETURN ar {.id, .type, .source_system, .confidence,
                        .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (adr:AdrAtom)
            WHERE adr.org_id = $org_id
              AND adr.superseded_by IS NULL
              AND any(g IN coalesce(adr.linked_files_glob, []) WHERE path STARTS WITH g)
            RETURN adr {.id, .type, .source_system, .confidence,
                        .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (rfc:RfcAtom)
            WHERE rfc.org_id = $org_id
              AND rfc.superseded_by IS NULL
              AND any(g IN coalesce(rfc.linked_files_glob, []) WHERE path STARTS WITH g)
            RETURN rfc {.id, .type, .source_system, .confidence,
                        .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (pat:PatternAtom)
            WHERE pat.org_id = $org_id
              AND pat.superseded_by IS NULL
              AND any(g IN coalesce(pat.linked_files_glob, []) WHERE path STARTS WITH g)
            RETURN pat {.id, .type, .source_system, .confidence,
                        .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (anti:AntipatternAtom)
            WHERE anti.org_id IN [0, $org_id]
              AND anti.superseded_by IS NULL
            RETURN anti {.id, .type, .source_system, .confidence,
                         .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (dc:DataClassificationAtom)
            WHERE dc.org_id = $org_id
              AND dc.superseded_by IS NULL
              AND (
                dc.scope_value = path
                OR (dc.scope = 'path' AND path STARTS WITH dc.scope_value)
                OR (dc.scope IN ['service', 'repo']
                    AND $repo IS NOT NULL
                    AND dc.scope_value = $repo)
              )
            RETURN dc {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (com:CommitmentAtom)
            WHERE com.org_id = $org_id
              AND com.superseded_by IS NULL
            RETURN com {.id, .type, .source_system, .confidence,
                        .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (pe:PolicyExceptionAtom)
            WHERE pe.org_id = $org_id
              AND pe.superseded_by IS NULL
              AND (
                (pe.scope = 'path' AND path STARTS WITH pe.scope_value)
                OR (pe.scope IN ['repo', 'service']
                    AND $repo IS NOT NULL
                    AND pe.scope_value = $repo)
                OR pe.scope = 'org'
              )
            RETURN pe {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (la:LiveActivityAtom)
            WHERE la.org_id = $org_id
              AND la.superseded_by IS NULL
              AND la.event_time >= datetime() - duration({minutes: 30})
              AND (
                la.path = path
                OR ($repo IS NOT NULL AND la.repo = $repo)
              )
            RETURN la {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            UNION
            UNWIND $files AS path
            MATCH (oc:OnCallAtom)
            WHERE oc.org_id = $org_id
              AND oc.superseded_by IS NULL
              AND oc.event_time >= datetime() - duration({days: 7})
            RETURN oc {.id, .type, .source_system, .confidence,
                       .event_time, .summary, .change_id, .payload} AS atom
            """,
            {
                "files": anchor["files"],
                "org_id": req.org_id,
                "repo": anchor.get("repo"),
            },
        )
        for r in rows:
            atom = r["atom"]
            if atom:
                atom = decode_stored_payload(atom)
                atom["atom_id"] = atom.get("id")
                out.append(atom)
    return out


async def _expand_vector(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    prompt = anchor.get("prompt") or ""
    if not prompt:
        return []
    vectors = await embedder().embed([prompt])
    if not vectors:
        return []
    qv = vectors[0]
    client = await neo4j()
    rows = await client.read(
        """
        // We pull 500 candidates (vs 80) because the global vector index is
        // dominated by ~2.5k seeded external-intel atoms (known_exploited,
        // exploitability) that score ~0.54 against any security query and
        // would otherwise crowd out the org-specific atoms we actually want
        // to surface here (decisions, threats, policies, code/functions,
        // Slack discussions, change/PR atoms). The post-filter on n.type
        // drops the noisy types so cost stays bounded.
        CALL db.index.vector.queryNodes('atom_embedding', 500, $qv)
        YIELD node, score
        WITH node AS n, score
        WHERE n.org_id IN [0, $org_id]
          AND n.superseded_by IS NULL
          AND n.type IN ['code', 'function', 'decision', 'threat',
                         'architecture_rule', 'policy',
                         'discussion', 'change',
                         'adr', 'rfc', 'pattern', 'antipattern',
                         'library_recommendation', 'data_classification',
                         'commitment', 'defensive_technique',
                         'policy_exception', 'on_call', 'live_activity']
        RETURN n {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .repo, .payload} AS atom,
               score
        ORDER BY score DESC
        LIMIT 60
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
    """Fetch recent org-wide context that vector search alone can miss.

    The vector index is dominated by ~2.5k seeded external-intel atoms, so
    short conversational atoms (Slack threads) and ChangeAtoms with
    minimal summaries often score below the candidate-window cutoff even
    when they're the most actionable signal for the agent. We
    deliberately pull the most recent ``discussion`` and ``change`` atoms
    here — independent of vector similarity — so the bundle always
    reflects "what the team is talking about / shipping" regardless of
    how the user phrased their prompt. Per-type floors in the trim step
    then guarantee a few of these survive into the final bundle.
    """

    out: list[dict[str, Any]] = []
    client = await neo4j()

    # Recent Slack threads — capped tightly so we don't crowd the bundle
    # when the prompt has nothing to do with team discussions.
    rows = await client.read(
        """
        MATCH (n:Atom)
        WHERE n.type = 'discussion'
          AND n.org_id IN [0, $org_id]
          AND n.superseded_by IS NULL
          AND n.summary IS NOT NULL
          AND trim(n.summary) <> ''
        RETURN n {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .repo, .payload} AS atom
        ORDER BY n.event_time DESC
        LIMIT 10
        """,
        {"org_id": req.org_id},
    )
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            out.append(atom)

    # Recent PRs/ChangeAtoms with usable summaries. ``n.repo`` is a
    # top-level string like "jimil-ct/brain-demo-platform" — projected so
    # the repo-affinity boost in ``_rank_one`` can float repo-matching
    # changes to the top of cross-repo result sets.
    rows = await client.read(
        """
        MATCH (n:Atom)
        WHERE n.type = 'change'
          AND n.org_id IN [0, $org_id]
          AND n.superseded_by IS NULL
          AND n.summary IS NOT NULL
          AND trim(n.summary) <> ''
          AND n.summary <> '(orphan-resolved)'
        RETURN n {.id, .type, .source_system, .confidence,
                   .event_time, .summary, .change_id, .repo, .payload} AS atom
        ORDER BY n.event_time DESC
        LIMIT 12
        """,
        {"org_id": req.org_id},
    )
    for r in rows:
        atom = r["atom"]
        if atom:
            atom = decode_stored_payload(atom)
            atom["atom_id"] = atom.get("id")
            out.append(atom)

    return out


# Map atom ``type`` strings to (BundleSlice, attribute name on the typed
# block) so a single pass over ``items`` fills every slice the IDE policy
# layer consumes. Atom types not in the map stay reachable via
# ``bundle.items`` but don't populate a typed slot.
_TYPE_TO_BLOCK: dict[str, tuple[BundleSlice, str]] = {
    "decision": (BundleSlice.HISTORY, "decisions"),
    "meeting_decision": (BundleSlice.HISTORY, "meeting_decisions"),
    "rfc": (BundleSlice.HISTORY, "rfcs"),
    "adr": (BundleSlice.HISTORY, "adrs"),
    "document": (BundleSlice.HISTORY, "documents"),
    "postmortem": (BundleSlice.HISTORY, "postmortems"),
    "runbook": (BundleSlice.HISTORY, "runbooks"),
    "pattern": (BundleSlice.HISTORY, "patterns"),
    "antipattern": (BundleSlice.HISTORY, "antipatterns"),
    "library_recommendation": (BundleSlice.HISTORY, "library_recommendations"),
    "governance_trace": (BundleSlice.HISTORY, "governance_trace_recurrence"),
    "threat": (BundleSlice.SECURITY, "threats"),
    "external_intel": (BundleSlice.SECURITY, "external_intel"),
    "known_exploited": (BundleSlice.SECURITY, "known_exploited"),
    "exploitability": (BundleSlice.SECURITY, "exploitability"),
    "cwe": (BundleSlice.SECURITY, "cwes"),
    "mitre_technique": (BundleSlice.SECURITY, "mitre_techniques"),
    "secret_leak": (BundleSlice.SECURITY, "secret_leaks"),
    "license": (BundleSlice.SECURITY, "licenses"),
    "sbom": (BundleSlice.SECURITY, "sboms"),
    "architecture_rule": (BundleSlice.SECURITY, "architecture_rules"),
    "defensive_technique": (BundleSlice.SECURITY, "architecture_rules"),
    "policy": (BundleSlice.SECURITY, "architecture_rules"),
    "person": (BundleSlice.OWNERSHIP, "people"),
    "team": (BundleSlice.OWNERSHIP, "teams"),
    "expertise": (BundleSlice.OWNERSHIP, "expertise"),
    "on_call": (BundleSlice.OWNERSHIP, "on_call"),
    "presence": (BundleSlice.OWNERSHIP, "presence"),
    "live_activity": (BundleSlice.OWNERSHIP, "live_activity"),
    "access_grant": (BundleSlice.OWNERSHIP, "access_grants"),
    "jit_access": (BundleSlice.OWNERSHIP, "jit_access"),
    "permission_request": (BundleSlice.OWNERSHIP, "permission_requests"),
    "policy_exception": (BundleSlice.COMPLIANCE, "policy_exceptions"),
    "data_classification": (BundleSlice.COMPLIANCE, "data_classifications"),
    "provenance": (BundleSlice.COMPLIANCE, "provenance"),
    "compliance_evidence": (BundleSlice.COMPLIANCE, "evidence"),
    "review": (BundleSlice.COMPLIANCE, "reviews"),
    "agent": (BundleSlice.COMPLIANCE, "agents"),
    "verification": (BundleSlice.COMPLIANCE, "verifications"),
    "compliance_framework": (BundleSlice.COMPLIANCE, "compliance_frameworks"),
    "commitment": (BundleSlice.BUSINESS, "commitments"),
    "customer": (BundleSlice.BUSINESS, "customers"),
    "customer_impact": (BundleSlice.BUSINESS, "customer_impacts"),
    "business_metric": (BundleSlice.BUSINESS, "business_metrics"),
    "ticket": (BundleSlice.WORK, "tickets"),
    "epic": (BundleSlice.WORK, "epics"),
    "sprint": (BundleSlice.WORK, "sprints"),
    "okr": (BundleSlice.WORK, "okrs"),
    "roadmap_item": (BundleSlice.WORK, "roadmap_items"),
    "change": (BundleSlice.WORK, "changes"),
    "deploy": (BundleSlice.OPERATING, "deploys"),
    "release": (BundleSlice.OPERATING, "releases"),
    "rollback": (BundleSlice.OPERATING, "rollbacks"),
    "canary": (BundleSlice.OPERATING, "canaries"),
    "ci_run": (BundleSlice.OPERATING, "ci_runs"),
    "runtime_error": (BundleSlice.OPERATING, "runtime_errors"),
    "alert": (BundleSlice.OPERATING, "alerts"),
    "slo_budget": (BundleSlice.OPERATING, "slo_budgets"),
    "performance": (BundleSlice.OPERATING, "performance"),
    "capacity": (BundleSlice.OPERATING, "capacity"),
    "feature_flag": (BundleSlice.OPERATING, "feature_flags"),
    "build_artifact": (BundleSlice.OPERATING, "build_artifacts"),
    "cost": (BundleSlice.OPERATING, "cost"),
    "time_window": (BundleSlice.OPERATING, "time_windows"),
    "incident": (BundleSlice.OPERATING, "incidents"),
}


def _to_typed_bundle(
    *, req: AssembleRequest, items: list[Any]
) -> BrainContextBundle:
    """Project the assembler's flat item list into a typed BrainContextBundle.

    Strategies that consume the bundle (MCP critics, IDE inline guidance,
    PR comment renderer) request slices by name and never have to sniff
    atom type strings. Unmapped atom types stay accessible via the raw
    ``items`` field on the legacy ``ContextBundle`` envelope.
    """
    populated: set[BundleSlice] = set()
    typed = BrainContextBundle.empty(
        strategy="ide_guidance",
        org_id=req.org_id,
        slices=list(BundleSlice.all()),
    )
    for item in items or []:
        atom_type: str | None = None
        envelope: dict[str, Any]
        if isinstance(item, dict):
            envelope = item
            atom_type = item.get("type")
        else:
            envelope = item.model_dump() if hasattr(item, "model_dump") else dict(item)
            atom_type = getattr(item, "type", None) or envelope.get("type")
        atom_type = str(atom_type or "").lower()
        target = _TYPE_TO_BLOCK.get(atom_type)
        if not target:
            continue
        slice_, attr = target
        block = typed.block(slice_)
        bucket = getattr(block, attr, None)
        if isinstance(bucket, list):
            bucket.append(envelope)
            populated.add(slice_)
    typed.slices = [s for s in BundleSlice.all() if s in populated]
    return typed


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    parent_change = None
    if req.inputs.get("change_id"):
        parent_change = await fetch_change(
            org_id=req.org_id, change_id=req.inputs["change_id"]
        )
    boost_repo = (
        req.inputs.get("repo_full_name")
        or req.inputs.get("repo")
        or (parent_change or {}).get("repo_full_name")
    )
    # Per-type floors guarantee each bucket the IDE agent surfaces gets
    # reserved space in the bundle even when long code/threat atoms would
    # otherwise greedily eat the token budget. Numbers tuned for the
    # 4k-token ide_guidance bundle.
    floors_per_type = {
        "discussion": 3,
        "change": 4,
        "decision": 3,
        "policy": 2,
        "threat": 5,
        # Newly surfaced types reserved with small floors so the IDE
        # policy layer always sees the org-specific signal even when
        # large code atoms dominate vector scores.
        "adr": 2,
        "pattern": 2,
        "antipattern": 2,
        "policy_exception": 1,
        "data_classification": 1,
        "commitment": 1,
        "live_activity": 2,
        "on_call": 1,
    }

    # Run the main atom pipeline and the auxiliary "signals" fan-out
    # in parallel. Signals (prior agent traces, risk band, compliance
    # frameworks) are aggregate / non-atom data that doesn't fit the
    # rerank+budget pipeline, so it rides along in ``extras``.
    bundle, signals = await asyncio.gather(
        run_pipeline(
            req=req,
            resolve=_resolve,
            expand_graph=_expand_graph,
            expand_vector=_expand_vector,
            expand_time=_expand_time,
            rerank_query=req.inputs.get("prompt")
            or req.inputs.get("query")
            or (parent_change or {}).get("title")
            or "ide guidance",
            timeout_ms=settings.BRAIN_ASSEMBLER_IDE_TIMEOUT_MS,
            budget_tokens=4000,
            extras={"parent_change": parent_change},
            floors_per_type=floors_per_type,
            boost_repo=boost_repo,
        ),
        collect_signals(
            org_id=req.org_id,
            repo=boost_repo,
            files=req.inputs.get("files") or [],
        ),
    )

    typed_bundle = _to_typed_bundle(req=req, items=bundle.items)
    bundle.extras = {
        **(bundle.extras or {}),
        "signals": signals,
        # Back-compat: callers that already consume ``bundle.items`` keep
        # working unchanged; new callers can pull the typed envelope from
        # ``extras['typed_bundle']`` without a second Brain round trip.
        "typed_bundle": typed_bundle.to_envelope(),
    }
    return bundle
