"""expert_finder fusion — plan §4.7.

Answers "who is the expert on X?" / "who should review this?" by fusing:

* ``ExpertiseAtom`` — nightly-batch derived expertise scores
* ``DecisionAtom`` density — repeated reviewers signal expertise
* ``RfcAtom.author`` / ``AdrAtom.author`` — authored design docs
* ``MeetingDecisionAtom.participants``
* ``PresenceAtom`` — who is online
* ``OnCallAtom`` — who is on rotation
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
    "expertise",
    "decision",
    "rfc",
    "adr",
    "meeting_decision",
    "presence",
    "on_call",
    "person",
    "team",
]


async def build(req: AssembleRequest) -> ContextBundle:
    question = req.inputs.get("question") or req.inputs.get("query") or "expert finder"
    atoms = await fetch_atoms_by_type(
        org_id=req.org_id,
        types=_TYPES,
        query=question,
        limit_per_type=8,
        timeout_s=1.0,
    )
    blocks = bucket_into_bundle(atoms)
    citations = collect_citations(blocks, limit=12)
    people = blocks.get("ownership", {}).get("people", [])
    expertise = blocks.get("ownership", {}).get("expertise", [])
    top_line = "Top experts based on atom density:"
    expert_lines = []
    for source in (expertise, people):
        for item in source[:5]:
            label = item.get("headline") or item.get("summary") or item.get("atom_id")
            expert_lines.append(f"- {label}")
    if not expert_lines:
        expert_lines = ["- (no expertise signals yet — nightly ExpertiseAtom batch may not have run)"]
    answer = (
        f"### Expert Finder\n\n"
        f"{top_line}\n" + "\n".join(expert_lines) + "\n\n"
        f"**Evidence**\n{render_facts(blocks)}"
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
            "fusion_strategy": "expert_finder",
            "typed_bundle": {
                "strategy": "expert_finder",
                "org_id": req.org_id,
                **blocks,
            },
            "answer_markdown": answer,
            "citations": citations,
        },
        degraded=False,
        cite_atom_ids=[c["atom_id"] for c in citations],
    )
