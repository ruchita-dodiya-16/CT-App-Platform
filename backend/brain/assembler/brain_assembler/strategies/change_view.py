"""change_view — addendum §2.3 #5.

Returns the full timeline of a Change: Intent → Plan-checks → Decisions → PRs
→ CI → Deploys → Incidents → Feedback. Includes readiness fields. Cached p95
<250ms via the materialized `ChangeTimeline` view.

Phase 2D (plan §4.2 #1): the strategy now ALSO emits a typed
:class:`brain_core.bundle.context_bundle.BrainContextBundle` under
``extras["bundle"]`` so the release-readiness page and any future
consumer can pull just the slice they care about without re-shaping
the raw timeline. The existing ``extras.timeline`` and
``extras.readiness`` fields are unchanged so the dashboard's current
rendering path keeps working.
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
from brain_core.bundle.context_bundle import (
    BrainContextBundle,
    BundleSlice,
)


# Atom-type → bundle block routing. The lists are ordered the way the
# readiness page expects to render them: gates first (OPERATING), then
# customer-impact (BUSINESS), then evidence (COMPLIANCE), and so on.
_TYPE_TO_BLOCK_FIELD: dict[str, tuple[BundleSlice, str]] = {
    # WORK
    "change": (BundleSlice.WORK, "changes"),
    "intent": (BundleSlice.WORK, "tickets"),
    "ticket": (BundleSlice.WORK, "tickets"),
    "epic": (BundleSlice.WORK, "epics"),
    "sprint": (BundleSlice.WORK, "sprints"),
    "okr": (BundleSlice.WORK, "okrs"),
    "roadmap_item": (BundleSlice.WORK, "roadmap_items"),
    # SECURITY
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
    # HISTORY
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
    "governance_trace_recurrence": (
        BundleSlice.HISTORY,
        "governance_trace_recurrence",
    ),
    # OWNERSHIP
    "person": (BundleSlice.OWNERSHIP, "people"),
    "team": (BundleSlice.OWNERSHIP, "teams"),
    "expertise": (BundleSlice.OWNERSHIP, "expertise"),
    "on_call": (BundleSlice.OWNERSHIP, "on_call"),
    "presence": (BundleSlice.OWNERSHIP, "presence"),
    "live_activity": (BundleSlice.OWNERSHIP, "live_activity"),
    "access_grant": (BundleSlice.OWNERSHIP, "access_grants"),
    "jit_access": (BundleSlice.OWNERSHIP, "jit_access"),
    "permission_request": (BundleSlice.OWNERSHIP, "permission_requests"),
    # OPERATING — these are the release-readiness gates
    "time_window": (BundleSlice.OPERATING, "time_windows"),
    "capacity": (BundleSlice.OPERATING, "capacity"),
    "slo_budget": (BundleSlice.OPERATING, "slo_budgets"),
    "incident": (BundleSlice.OPERATING, "incidents"),
    "runtime_error": (BundleSlice.OPERATING, "runtime_errors"),
    "alert": (BundleSlice.OPERATING, "alerts"),
    "performance": (BundleSlice.OPERATING, "performance"),
    "feature_flag": (BundleSlice.OPERATING, "feature_flags"),
    "deploy": (BundleSlice.OPERATING, "deploys"),
    "release": (BundleSlice.OPERATING, "releases"),
    "rollback": (BundleSlice.OPERATING, "rollbacks"),
    "canary": (BundleSlice.OPERATING, "canaries"),
    "build_artifact": (BundleSlice.OPERATING, "build_artifacts"),
    "ci_run": (BundleSlice.OPERATING, "ci_runs"),
    "cost": (BundleSlice.OPERATING, "cost"),
    # BUSINESS
    "customer": (BundleSlice.BUSINESS, "customers"),
    "customer_impact": (BundleSlice.BUSINESS, "customer_impacts"),
    "commitment": (BundleSlice.BUSINESS, "commitments"),
    "business_metric": (BundleSlice.BUSINESS, "business_metrics"),
    # COMPLIANCE
    "evidence": (BundleSlice.COMPLIANCE, "evidence"),
    "provenance": (BundleSlice.COMPLIANCE, "provenance"),
    "policy_exception": (BundleSlice.COMPLIANCE, "policy_exceptions"),
    "data_classification": (BundleSlice.COMPLIANCE, "data_classifications"),
    "review": (BundleSlice.COMPLIANCE, "reviews"),
    "agent": (BundleSlice.COMPLIANCE, "agents"),
    "verification": (BundleSlice.COMPLIANCE, "verifications"),
    "compliance_framework": (BundleSlice.COMPLIANCE, "compliance_frameworks"),
}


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


def _atom_envelope(item: Any) -> dict[str, Any]:
    """Normalise a ContextItem-like object to a dict envelope for a bundle block."""
    if isinstance(item, dict):
        atom_id = item.get("atom_id") or item.get("id")
        atom_type = item.get("type")
        summary = item.get("summary")
        score = item.get("score") or item.get("confidence")
        payload = item.get("payload") or {}
    else:  # ContextItem (pydantic model)
        atom_id = getattr(item, "atom_id", None)
        atom_type = getattr(item, "type", None)
        summary = getattr(item, "summary", None)
        score = getattr(item, "score", None)
        payload = getattr(item, "payload", None) or {}
    return {
        "atom_id": atom_id,
        "type": atom_type,
        "summary": summary,
        "score": float(score) if score is not None else None,
        "payload": payload,
    }


def _populate_bundle(
    *,
    org_id: int,
    change: dict[str, Any] | None,
    items: list[Any],
    chain_hash: str | None = None,
) -> BrainContextBundle:
    """Bucketise assembler items into a typed BrainContextBundle."""
    bundle = BrainContextBundle.empty(
        strategy="change_view",
        org_id=org_id,
        slices=list(BundleSlice.all()),
    )
    if isinstance(change, dict):
        change_envelope = {
            "atom_id": change.get("id") or change.get("atom_id"),
            "type": "change",
            "summary": change.get("title") or change.get("summary"),
            "payload": change,
        }
        bundle.work.changes.append(change_envelope)

    for raw in items:
        env = _atom_envelope(raw)
        atype = (env.get("type") or "").lower()
        target = _TYPE_TO_BLOCK_FIELD.get(atype)
        if not target:
            continue
        slice_, field = target
        block = bundle.block(slice_)
        bucket = getattr(block, field, None)
        if isinstance(bucket, list):
            bucket.append(env)

    bundle.chain_hash = chain_hash
    return bundle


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
    # Phase 2D: also emit the typed BrainContextBundle.
    typed = _populate_bundle(
        org_id=req.org_id,
        change=change if isinstance(change, dict) else None,
        items=bundle.items,
    )
    bundle.extras["bundle"] = typed.to_envelope()
    return bundle
