"""9-step assembly pipeline.

  1. resolve         — turn the request into a graph anchor (Change/Repo/PR/...)
  2. expand-graph    — fetch neighborhood via Cypher (timeout-bounded)
  3. expand-vector   — kNN over pgvector / Neo4j vector index
  4. expand-time     — recent similar events
  5. merge           — dedupe by atom_id; merge confidences via corroboration math
  6. rank            — heuristic rank by (confidence × source-prior × recency × type-weight)
  7. rerank          — cross-encoder bge-reranker batched
  8. budget          — tiktoken-based truncation; preserve high-rank items
  9. provenance      — attach citation list

Steps 2-5 run via asyncio.gather (V1 §8d.2 #2). Hard timeouts; on exceed
we set `degraded=true` and return the partial result.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from brain_core.confidence.corroboration import apply_source_prior, combine
from prometheus_client import Counter, Histogram

from brain_assembler.budget import trim_to_budget
from brain_assembler.clients import neo4j
from brain_assembler.config import get_settings
from brain_assembler.graph_util import wire_ready_record
from brain_assembler.rerank import reranker
from brain_assembler.types import (
    AssembleRequest,
    ContextBundle,
    ContextItem,
    Provenance,
)

PIPELINE_STEP_LATENCY = Histogram(
    "brain_assembler_step_seconds",
    "Per-step latency",
    ["strategy", "step"],
)
PIPELINE_DEGRADED = Counter(
    "brain_assembler_degraded_total",
    "Calls that returned degraded=true",
    ["strategy", "step"],
)


# Per-atom-type rank weights.
# Tenant-specific atoms rank ABOVE generic external intel — external data
# is supplementary context, not the core of a review.
_TYPE_WEIGHTS: dict[str, float] = {
    "decision": 1.20,
    "intent": 1.15,
    "review": 1.10,
    "verification": 0.95,
    "threat": 1.40,
    "external_intel": 0.75,
    "known_exploited": 0.85,
    "exploitability": 0.70,
    "policy": 1.25,
    "code": 1.00,
    "function": 0.85,
    "dependency": 1.10,
    "repo": 0.80,
    "import": 0.50,
    "cwe": 0.65,
    "mitre_technique": 0.80,
    "mitre_capec": 0.75,
    "mitre_atlas": 0.80,
    "adversarial_ai": 0.65,
    "person": 0.70,
    "team": 0.70,
    "agent": 0.85,
    "incident": 1.10,
    "feedback": 0.90,
    "compliance_framework": 0.60,
    "ide_prompt": 0.85,
}


def _recency_score(event_time: Any, now: datetime) -> float:
    if event_time is None:
        return 0.5
    if isinstance(event_time, str):
        try:
            event_time = datetime.fromisoformat(event_time.replace("Z", "+00:00"))
        except Exception:
            return 0.5
    if not isinstance(event_time, datetime):
        try:
            event_time = event_time.to_native()
        except Exception:
            return 0.5
    if event_time.tzinfo is None:
        event_time = event_time.replace(tzinfo=UTC)
    age_s = max(0.0, (now - event_time).total_seconds())
    # Half-life of ~14 days.
    return math.exp(-age_s / (14 * 24 * 3600))


_REPO_AFFINITY_BOOST = 1.5


def _matches_repo(item: dict[str, Any], repo: str) -> bool:
    """Heuristic check: does this atom belong to the requested repo?

    Repo identity in Brain is unfortunately not stored on a single field —
    different ingestors put it in ``payload.repo_full_name``,
    ``payload.repo``, the ``change_id`` slug, or simply embed it in the
    ``atom_id`` itself (e.g. ``fn_code_1_jimil-ct_brain-auth-service_..``).
    Rather than try to canonicalise on every ingestor, we string-match
    the repo name in any of those places. False positives are bounded by
    only being applied as a multiplicative *boost* to the ranking score.
    """
    if not repo:
        return False
    repo = repo.strip()
    if not repo:
        return False
    candidates = {
        repo,
        repo.replace("/", "_"),
        repo.replace("/", "-"),
        repo.replace("/", ""),
    }
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    blob_parts = [
        str(item.get("atom_id") or ""),
        str(item.get("id") or ""),
        str(item.get("change_id") or ""),
        # ``n.repo`` is the canonical top-level field on ChangeAtoms.
        str(item.get("repo") or ""),
        str(payload.get("repo_full_name") or ""),
        str(payload.get("repo") or ""),
        str(payload.get("path") or ""),
    ]
    blob = " ".join(blob_parts).lower()
    return any(c.lower() in blob for c in candidates if c)


def _rank_one(
    item: dict[str, Any],
    *,
    now: datetime,
    boost_repo: str | None = None,
) -> float:
    confidence = float(item.get("confidence") or 0.5)
    source = str(item.get("source_system") or "")
    recency = _recency_score(item.get("event_time"), now)
    type_weight = _TYPE_WEIGHTS.get((item.get("type") or "").lower(), 1.0)
    confidence_with_prior = (
        apply_source_prior(confidence, source) if source else confidence
    )
    score = confidence_with_prior * recency * type_weight
    if boost_repo and _matches_repo(item, boost_repo):
        score *= _REPO_AFFINITY_BOOST
    return score


async def _with_timeout(
    name: str,
    strategy: str,
    timeout_s: float,
    coro: Awaitable[Any],
) -> tuple[Any, bool]:
    t0 = time.perf_counter()
    try:
        result = await asyncio.wait_for(coro, timeout=timeout_s)
        elapsed = time.perf_counter() - t0
        PIPELINE_STEP_LATENCY.labels(strategy=strategy, step=name).observe(elapsed)
        return result, False
    except (asyncio.TimeoutError, asyncio.CancelledError):
        PIPELINE_DEGRADED.labels(strategy=strategy, step=name).inc()
        return None, True
    except Exception:
        PIPELINE_DEGRADED.labels(strategy=strategy, step=name).inc()
        raise


# Strategy implementations are passed in by the caller.
ResolveFn = Callable[[AssembleRequest], Awaitable[dict[str, Any]]]
ExpandGraphFn = Callable[
    [AssembleRequest, dict[str, Any]], Awaitable[list[dict[str, Any]]]
]
ExpandVectorFn = Callable[
    [AssembleRequest, dict[str, Any]], Awaitable[list[dict[str, Any]]]
]
ExpandTimeFn = Callable[
    [AssembleRequest, dict[str, Any]], Awaitable[list[dict[str, Any]]]
]


async def run_pipeline(
    *,
    req: AssembleRequest,
    resolve: ResolveFn,
    expand_graph: ExpandGraphFn,
    expand_vector: ExpandVectorFn,
    expand_time: ExpandTimeFn,
    rerank_query: str,
    timeout_ms: int,
    budget_tokens: int | None = None,
    extras: dict[str, Any] | None = None,
    floors_per_type: dict[str, int] | None = None,
    boost_repo: str | None = None,
) -> ContextBundle:
    """End-to-end. Strategies plug in their resolve/expand helpers."""
    settings = get_settings()
    deadline_s = timeout_ms / 1000.0
    budget = budget_tokens or settings.BRAIN_TOKEN_BUDGET_DEFAULT
    started = time.perf_counter()
    degraded = False
    now = datetime.now(UTC)

    # Step 1 — resolve
    anchor, deg = await _with_timeout(
        "resolve", req.strategy, deadline_s * 0.2, resolve(req)
    )
    degraded |= deg
    anchor = anchor or {}

    # Steps 2-4 — fan-out
    remaining = max(0.05, deadline_s - (time.perf_counter() - started))
    fanout_budget = remaining * 0.6
    g, v, t = await asyncio.gather(
        _with_timeout(
            "expand_graph", req.strategy, fanout_budget, expand_graph(req, anchor)
        ),
        _with_timeout(
            "expand_vector", req.strategy, fanout_budget, expand_vector(req, anchor)
        ),
        _with_timeout(
            "expand_time", req.strategy, fanout_budget, expand_time(req, anchor)
        ),
    )
    graph_items, dg = g
    vector_items, dv = v
    time_items, dt = t
    degraded |= dg or dv or dt

    # Step 5 — merge by atom_id with corroboration
    merged: dict[str, dict[str, Any]] = {}
    for items in (graph_items or [], vector_items or [], time_items or []):
        for it in items:
            aid = it.get("atom_id") or it.get("id")
            if not aid:
                continue
            it = dict(it)
            it.setdefault("atom_id", aid)
            if aid in merged:
                old = merged[aid]
                merged_confidence = combine(
                    float(old.get("confidence") or 0.0),
                    float(it.get("confidence") or 0.0),
                )
                old["confidence"] = merged_confidence
                # Keep the highest-quality summary.
                if it.get("summary") and len(it.get("summary") or "") > len(
                    old.get("summary") or ""
                ):
                    old["summary"] = it["summary"]
            else:
                merged[aid] = it

    # Step 6 — rank
    for it in merged.values():
        it["score"] = _rank_one(it, now=now, boost_repo=boost_repo)
    items_sorted = sorted(merged.values(), key=lambda i: i["score"], reverse=True)

    # Step 7 — rerank (top-N → reranked); N large enough for all atom types.
    top50 = items_sorted[:100]
    docs = [
        (it.get("summary") or it.get("title") or it.get("evidence") or "")[:1000]
        for it in top50
    ]
    rr_scores: list[float] = []
    if docs:
        try:
            remaining = max(0.05, deadline_s - (time.perf_counter() - started))
            rr_scores = await asyncio.wait_for(
                reranker().rerank(query=rerank_query, docs=docs),
                timeout=min(remaining, 0.3),
            )
        except asyncio.TimeoutError:
            PIPELINE_DEGRADED.labels(strategy=req.strategy, step="rerank").inc()
            degraded = True
    for it, s in zip(top50, rr_scores, strict=False):
        it["rerank_score"] = float(s)

    # Step 8 — budget (with optional per-type floors so each bucket the
    # caller cares about gets reserved space; see budget.trim_to_budget).
    kept, tokens_used = trim_to_budget(
        top50, budget=budget, floors=floors_per_type
    )

    # Step 9 — provenance
    items = [
        ContextItem(
            atom_id=str(i["atom_id"]),
            type=str(i.get("type", "")),
            summary=i.get("summary"),
            score=float(i.get("score", 0.0)),
            rerank_score=i.get("rerank_score"),
            payload=i.get("payload") or {},
        )
        for i in kept
    ]
    provenance = [
        Provenance(
            atom_id=str(i["atom_id"]),
            source_system=str(i.get("source_system", "unknown")),
            confidence=float(i.get("confidence") or 0.0),
            snippet=(i.get("summary") or "")[:240] or None,
        )
        for i in kept
    ]
    cite_ids = [str(i["atom_id"]) for i in kept]
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    bundle = ContextBundle(
        org_id=req.org_id,
        strategy=req.strategy,
        items=items,
        provenance=provenance,
        extras={**(anchor or {}), **(extras or {})},
        tokens_used=tokens_used,
        latency_ms=elapsed_ms,
        cache_hit=False,
        degraded=degraded,
        cite_atom_ids=cite_ids,
    )
    return bundle


# ----------------------------------------------------------------------
# Helpers commonly needed by strategies.
# ----------------------------------------------------------------------


async def fetch_change(*, org_id: int, change_id: str) -> dict[str, Any] | None:
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (c:ChangeAtom {id: $cid})
        WHERE c.org_id = $org_id
        RETURN c {.*} AS change
        """,
        {"cid": change_id, "org_id": org_id},
    )
    return wire_ready_record(rows[0]["change"]) if rows else None


async def fetch_change_neighbors(
    *, org_id: int, change_id: str, limit: int = 200
) -> list[dict[str, Any]]:
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (c:ChangeAtom {id: $cid})-[r]-(n:Atom)
        WHERE c.org_id = $org_id AND n.org_id = $org_id
        RETURN n {.id, .type, .source_system, .confidence, .event_time, .summary,
                  .change_id, .payload} AS atom,
               type(r) AS rel
        ORDER BY n.event_time DESC
        LIMIT $limit
        """,
        {"cid": change_id, "org_id": org_id, "limit": limit},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        atom = r["atom"]
        if not atom:
            continue
        atom = wire_ready_record(atom)
        atom["atom_id"] = atom.get("id")
        atom["edge_type"] = r["rel"]
        out.append(atom)
    return out
