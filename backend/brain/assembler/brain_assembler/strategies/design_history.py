"""design_history fusion — plan §4.7.

Answers "why does this code look the way it does?" by fusing:

* ``DecisionAtom`` — past human reviews / governance verdicts
* ``AdrAtom`` — architecture decisions tagged to the file/function
* ``RfcAtom`` — requests for comment
* ``MeetingDecisionAtom`` — recorded room-decisions
* ``DiscussionAtom`` — Slack threads / PR comments
* ``PatternAtom`` / ``AntipatternAtom`` — codified team idioms

Output is a chronological-ish "story" of how this surface evolved.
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
    "decision",
    "adr",
    "rfc",
    "meeting_decision",
    "discussion",
    "pattern",
    "antipattern",
    "library_recommendation",
]


async def build(req: AssembleRequest) -> ContextBundle:
    question = req.inputs.get("question") or req.inputs.get("query") or "design history"
    atoms = await fetch_atoms_by_type(
        org_id=req.org_id,
        types=_TYPES,
        query=question,
        limit_per_type=10,
        timeout_s=1.2,
    )
    blocks = bucket_into_bundle(atoms)
    citations = collect_citations(blocks, limit=12)
    answer = (
        f"### Design History\n\n"
        f"Synthesised from {len(citations)} cited atoms across decisions, "
        f"ADRs/RFCs, meeting notes, and team idioms.\n\n"
        f"**Timeline**\n{render_facts(blocks)}"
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
            "fusion_strategy": "design_history",
            "typed_bundle": {
                "strategy": "design_history",
                "org_id": req.org_id,
                **blocks,
            },
            "answer_markdown": answer,
            "citations": citations,
        },
        degraded=False,
        cite_atom_ids=[c["atom_id"] for c in citations],
    )
