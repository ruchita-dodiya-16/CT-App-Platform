"""org_context fusion — plan §4.7.

Answers OKR / roadmap / business / cost questions by fusing:

* ``OkrAtom`` / ``EpicAtom`` / ``RoadmapItemAtom``
* ``TicketAtom`` — sprint contents
* ``ChangeAtom`` — what's actually shipping
* ``IncidentAtom`` / ``ThreatAtom`` — risk to commitments
* ``CommitmentAtom``
* ``BusinessMetricAtom`` / ``CostAtom`` / ``CustomerAtom``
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
    "okr",
    "epic",
    "roadmap_item",
    "ticket",
    "change",
    "incident",
    "threat",
    "commitment",
    "business_metric",
    "cost",
    "customer",
    "customer_impact",
]


async def build(req: AssembleRequest) -> ContextBundle:
    question = req.inputs.get("question") or req.inputs.get("query") or "org context"
    atoms = await fetch_atoms_by_type(
        org_id=req.org_id,
        types=_TYPES,
        query=question,
        limit_per_type=8,
        timeout_s=1.2,
    )
    blocks = bucket_into_bundle(atoms)
    citations = collect_citations(blocks, limit=14)
    okrs = blocks.get("work", {}).get("okrs", [])
    summary_line = (
        f"Aligned to {len(okrs)} OKR(s)" if okrs else "No OKRs in scope yet."
    )
    answer = (
        f"### Org Context\n\n"
        f"{summary_line}\n\n"
        f"**Signals**\n{render_facts(blocks)}"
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
            "fusion_strategy": "org_context",
            "typed_bundle": {
                "strategy": "org_context",
                "org_id": req.org_id,
                **blocks,
            },
            "answer_markdown": answer,
            "citations": citations,
        },
        degraded=False,
        cite_atom_ids=[c["atom_id"] for c in citations],
    )
