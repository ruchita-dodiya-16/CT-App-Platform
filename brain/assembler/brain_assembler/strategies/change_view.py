"""change_view — addendum §2.3 #5.

Returns the full timeline of a Change: Intent → Plan-checks → Decisions → PRs
→ CI → Deploys → Incidents → Feedback. Includes readiness fields. Cached p95
<250ms via the materialized `ChangeTimeline` view.
"""

from __future__ import annotations

from typing import Any

from brain_assembler.config import get_settings
from brain_assembler.pipeline import (
    fetch_change,
    fetch_change_neighbors,
    run_pipeline,
)
from brain_assembler.types import AssembleRequest, ContextBundle


async def _resolve(req: AssembleRequest) -> dict[str, Any]:
    cid = req.inputs.get("change_id")
    if not cid:
        raise ValueError("change_view requires inputs.change_id")
    change = await fetch_change(org_id=req.org_id, change_id=cid)
    if not change:
        return {"change_id": cid, "change": None}
    return {"change_id": cid, "change": change}


async def _expand_graph(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    cid = anchor.get("change_id")
    if not cid:
        return []
    return await fetch_change_neighbors(org_id=req.org_id, change_id=cid, limit=300)


async def _expand_vector(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    return []


async def _expand_time(
    req: AssembleRequest, anchor: dict[str, Any]
) -> list[dict[str, Any]]:
    return []


def _serialize_timeline(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort by event_time ascending; project to the timeline row shape."""
    rows = []
    for it in items:
        rows.append(
            {
                "atom_id": it.get("atom_id") or it.get("id"),
                "type": it.get("type"),
                "summary": it.get("summary"),
                "event_time": it.get("event_time"),
                "edge_type": it.get("edge_type"),
                "source_system": it.get("source_system"),
                "confidence": it.get("confidence"),
            }
        )
    rows.sort(key=lambda r: str(r.get("event_time") or ""))
    return rows


async def build(req: AssembleRequest) -> ContextBundle:
    settings = get_settings()
    bundle = await run_pipeline(
        req=req,
        resolve=_resolve,
        expand_graph=_expand_graph,
        expand_vector=_expand_vector,
        expand_time=_expand_time,
        rerank_query=(req.inputs.get("change_id") or "change view"),
        timeout_ms=settings.BRAIN_ASSEMBLER_CHANGE_VIEW_TIMEOUT_MS,
        budget_tokens=8000,
    )
    change = bundle.extras.get("change")
    items_raw = [
        {
            "atom_id": i.atom_id,
            "type": i.type,
            "summary": i.summary,
            "event_time": (i.payload or {}).get("event_time")
            or (i.payload or {}).get("payload", {}).get("event_time"),
            "edge_type": (i.payload or {}).get("edge_type"),
            "source_system": (i.payload or {}).get("source_system"),
            "confidence": i.score,
        }
        for i in bundle.items
    ]
    bundle.extras["timeline"] = _serialize_timeline(items_raw)
    if change:
        bundle.extras["readiness"] = {
            "score": (change.get("payload") or {}).get("readiness_score")
            or change.get("readiness_score"),
            "band": (change.get("payload") or {}).get("readiness_band")
            or change.get("readiness_band"),
            "components": (change.get("payload") or {}).get("readiness_components")
            or change.get("readiness_components"),
            "computed_at": (change.get("payload") or {}).get("readiness_computed_at")
            or change.get("readiness_computed_at"),
        }
    return bundle
