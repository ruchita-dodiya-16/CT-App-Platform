"""ship_now fusion strategy — plan §4.7.

Returns a "ship / don't ship" verdict driven by:

* ``ChangeAtom`` — the candidate change
* ``TimeWindowAtom`` — freeze windows / change-control windows
* ``OnCallAtom`` — escalation availability
* ``CapacityAtom`` — current incident load / engineer bandwidth
* ``SloBudgetAtom`` — burn rate; close to a budget cliff = block
* ``CommitmentAtom`` — customer-facing promises near expiry
* ``CustomerImpactAtom`` — who breaks if this regresses
* ``TicketAtom`` — linked acceptance criteria
* ``IncidentAtom`` — similar changes that previously broke prod

The strategy is intentionally deterministic — no LLM call here. Each
gate is a yes/no derived from the typed bundle. The renderer emits a
five-line verdict the IDE / Slack transport can paste verbatim.
"""

from __future__ import annotations

from typing import Any

from brain_assembler.strategies._fusion_helpers import (
    bucket_into_bundle,
    collect_citations,
    fetch_atoms_by_type,
    render_facts,
)
from brain_assembler.types import AssembleRequest, ContextBundle, ContextItem, Provenance

_TYPES = [
    "change",
    "time_window",
    "on_call",
    "capacity",
    "slo_budget",
    "commitment",
    "customer_impact",
    "ticket",
    "incident",
]


def _verdict(blocks: dict[str, dict[str, list[dict[str, Any]]]]) -> tuple[str, list[str]]:
    """Return (verdict_line, reasons) from the typed bundle.

    Logic is intentionally simple so that a future ingestor that fills
    these atoms automatically lights up the verdict — no per-customer
    code change required.
    """
    reasons: list[str] = []
    block_op = blocks.get("operating", {})
    block_biz = blocks.get("business", {})
    block_own = blocks.get("ownership", {})

    if block_op.get("time_windows"):
        reasons.append("Active change window / freeze in effect — review TimeWindowAtom before shipping.")
    if not block_own.get("on_call"):
        reasons.append("No active on-call coverage detected — page rotation owner before merge.")
    cap = block_op.get("capacity") or []
    if any((c.get("summary") or "").lower().startswith("at capacity") for c in cap):
        reasons.append("Team is at capacity — defer non-critical ships.")
    slo = block_op.get("slo_budgets") or []
    if any("budget" in (s.get("summary") or "").lower() for s in slo):
        reasons.append("SLO burn rate elevated — review SloBudgetAtom before shipping.")
    if block_biz.get("commitments"):
        reasons.append("Customer commitments touched — confirm CS owner before merge.")
    if block_op.get("incidents"):
        reasons.append("Similar prior incidents exist — read the IncidentAtom timeline.")

    if reasons:
        return "⛔ Hold — gates not green", reasons
    return "✅ Ship — gates green", ["No blocking signals in Brain at this time."]


async def build(req: AssembleRequest) -> ContextBundle:
    question = req.inputs.get("question") or req.inputs.get("query") or "ship now"
    atoms = await fetch_atoms_by_type(
        org_id=req.org_id,
        types=_TYPES,
        query=question,
        limit_per_type=8,
        timeout_s=1.0,
    )
    blocks = bucket_into_bundle(atoms)
    verdict_line, reasons = _verdict(blocks)
    citations = collect_citations(blocks, limit=12)
    answer = (
        f"### Ship-Now Verdict\n\n"
        f"{verdict_line}\n\n"
        f"**Reasoning**\n" + "\n".join(f"- {r}" for r in reasons) + "\n\n"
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
            "fusion_strategy": "ship_now",
            "typed_bundle": {
                "strategy": "ship_now",
                "org_id": req.org_id,
                **blocks,
            },
            "answer_markdown": answer,
            "citations": citations,
            "verdict": verdict_line,
            "reasons": reasons,
        },
        degraded=False,
        cite_atom_ids=[c["atom_id"] for c in citations],
    )
