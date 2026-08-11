"""pr_value fusion — plan §4.7.

Answers "is this PR safe / valuable?" by fusing Layer 3 (PR-review)
atoms with the business / cost / performance lens:

* Layer 3 atoms — threats, decisions, dependencies, code, function
* ``TicketAtom.acceptance_criteria`` — does the diff satisfy them?
* ``RfcAtom`` / ``AdrAtom`` — alignment with stated design
* ``CustomerImpactAtom``
* ``CostAtom`` / ``PerformanceAtom``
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
    "threat",
    "decision",
    "dependency",
    "code",
    "function",
    "ticket",
    "rfc",
    "adr",
    "customer_impact",
    "cost",
    "performance",
    "secret_leak",
    "license",
]


async def build(req: AssembleRequest) -> ContextBundle:
    question = req.inputs.get("question") or req.inputs.get("query") or "pr value"
    atoms = await fetch_atoms_by_type(
        org_id=req.org_id,
        types=_TYPES,
        query=question,
        limit_per_type=8,
        timeout_s=1.2,
    )
    blocks = bucket_into_bundle(atoms)
    citations = collect_citations(blocks, limit=14)
    threats = blocks.get("security", {}).get("threats", [])
    verdict = "✅ Safe to merge" if not threats else "⚠️ Risk findings present — review before merge"
    answer = (
        f"### PR Value Review\n\n"
        f"{verdict}\n\n"
        f"**Findings**\n{render_facts(blocks)}"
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
            "fusion_strategy": "pr_value",
            "typed_bundle": {
                "strategy": "pr_value",
                "org_id": req.org_id,
                **blocks,
            },
            "answer_markdown": answer,
            "citations": citations,
            "verdict": verdict,
        },
        degraded=False,
        cite_atom_ids=[c["atom_id"] for c in citations],
    )
