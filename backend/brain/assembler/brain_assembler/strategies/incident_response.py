"""incident_response fusion — plan §4.7.

Answers "what broke?" / "what's the incident?" by fusing:

* ``IncidentAtom`` — the active or recent incident
* ``DeployAtom`` / ``ChangeAtom`` — what changed near the incident window
* ``RuntimeErrorAtom`` — the actual error rows
* ``CustomerImpactAtom`` / ``CommitmentAtom`` — who is impacted
* ``SloBudgetAtom`` — burn rate
* ``RunbookAtom`` / ``PostmortemAtom`` — prior playbooks (up to 3 similar)
"""

from __future__ import annotations

from brain_assembler.strategies._fusion_helpers import (
    bucket_into_bundle,
    collect_citations,
    fetch_atoms_by_type,
    render_facts,
)
from brain_assembler.types import AssembleRequest, ContextBundle, ContextItem, Provenance

_TYPES = [
    "incident",
    "deploy",
    "change",
    "runtime_error",
    "customer_impact",
    "commitment",
    "slo_budget",
    "runbook",
    "postmortem",
    "alert",
]


async def build(req: AssembleRequest) -> ContextBundle:
    question = req.inputs.get("question") or req.inputs.get("query") or "incident"
    atoms = await fetch_atoms_by_type(
        org_id=req.org_id,
        types=_TYPES,
        query=question,
        limit_per_type=8,
        timeout_s=1.2,
    )
    blocks = bucket_into_bundle(atoms)
    citations = collect_citations(blocks, limit=12)
    incidents = blocks.get("operating", {}).get("incidents", [])
    summary_line = (
        f"Active/recent incident detected: {incidents[0].get('headline')}"
        if incidents
        else "No active incidents in scope."
    )
    answer = (
        f"### Incident Response\n\n"
        f"{summary_line}\n\n"
        f"**Context**\n{render_facts(blocks)}\n\n"
        f"**Next actions**\n"
        f"- Page on-call (see ownership block)\n"
        f"- Roll back recent deploy if change caused the regression\n"
        f"- Notify customers in CustomerImpactAtom list\n"
    )
    items = [
        ContextItem(
            atom_id=c["atom_id"],
            type=c.get("type") or "",
            summary=c.get("headline"),
            score=float(c.get("confidence") or 0.5),
            payload=c,
        )
        for c in citations
    ]
    provenance = [
        Provenance(
            atom_id=c["atom_id"],
            source_system=str(c.get("type") or "brain"),
            confidence=float(c.get("confidence") or 0.5),
            snippet=(c.get("headline") or "")[:240] or None,
        )
        for c in citations
    ]
    return ContextBundle(
        org_id=req.org_id,
        strategy=req.strategy,
        items=items,
        provenance=provenance,
        extras={
            "kind": "fusion",
            "fusion_strategy": "incident_response",
            "typed_bundle": {
                "strategy": "incident_response",
                "org_id": req.org_id,
                **blocks,
            },
            "answer_markdown": answer,
            "citations": citations,
        },
        degraded=False,
        cite_atom_ids=[c["atom_id"] for c in citations],
    )
