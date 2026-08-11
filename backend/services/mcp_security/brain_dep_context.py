"""Brain context enrichment for the ``verify_dependencies`` MCP tool.

Plan §5 requires the tool to consume a typed
:class:`brain_core.bundle.BrainContextBundle` security slice per package
(``external_intel`` / ``known_exploited`` / ``exploitability`` /
``license`` / ``sbom``) plus an org-specific :class:`DecisionAtom`
lookup so the agent sees "we already blocked this dep in PR #234".

We deliberately implement the enrichment at the route level rather than
inside ``services.sca.engine`` to keep the (already-large) SCA engine
single-purpose. The helper is sync (mirrors ``brain_context.py``) so it
can be called from the existing sync FastAPI route without an async
refactor, and it short-circuits whenever Brain is disabled — failures
never reach the caller.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Iterable, Optional

_logger = logging.getLogger(__name__)
_DEFAULT_TIMEOUT_S = 1.5


def _enabled() -> bool:
    if os.getenv("BRAIN_ENABLED", "").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    # Reuse the IDE guidance flag — same contract: "Brain enrichment on
    # MCP tools is opt-in via the same gate the rest of the surface uses".
    if os.getenv("BRAIN_IDE_GUIDANCE", "true").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    return True


async def _fetch_async(
    *,
    org_id: int,
    user_id: int | None,
    package_keys: list[str],
    repo: Optional[str],
    timeout_s: float,
) -> Optional[dict[str, Any]]:
    """POST the per-package query to Brain's ``ide_guidance`` strategy.

    ``ide_guidance`` already pulls security atoms; we lean on it (rather
    than minting a brand-new ``sca_context`` strategy) so this lands
    inside Brain's existing token budget and rerank pipeline. The
    ``query`` carries the package keys so vector search anchors on the
    package names; ``repo`` boosts repo-local atoms in the rank stage.
    """

    try:
        from services.brain_bridge.client import BrainAccessContext, BrainBridgeClient
    except Exception:  # pragma: no cover — defensive import guard
        _logger.debug("brain_bridge import failed", exc_info=True)
        return None

    base_url = os.getenv("BRAIN_API_URL", "http://brain-api:8080").rstrip("/")
    query = " ".join(package_keys[:32])
    inputs: dict[str, Any] = {
        "query": f"dependency advisories for: {query}"[:2000],
        "prompt": f"dependency advisories for: {query}"[:2000],
    }
    if repo:
        inputs["repo"] = repo
        inputs["repo_full_name"] = repo
    body = {
        "strategy": "ide_guidance",
        "org_id": org_id,
        "inputs": inputs,
        "timeout_ms": int(timeout_s * 1000),
    }
    try:
        client = BrainBridgeClient(base_url=base_url, timeout_s=timeout_s)
        try:
            access_context = (
                BrainAccessContext.for_user({"id": user_id, "org_id": org_id})
                if user_id is not None
                else BrainAccessContext.system(org_id)
            )
            return await client.post(
                "/v1/context",
                body,
                access_context=access_context,
                timeout_s=timeout_s,
            )
        finally:
            await client.aclose()
    except Exception:
        return None


def _project_to_summary(
    *,
    bundle: Optional[dict[str, Any]],
    package_keys: list[str],
    repo: Optional[str],
    latency_ms: int,
) -> dict[str, Any]:
    """Project the Brain ``ide_guidance`` items into the MCP summary shape.

    Importing :mod:`services.mcp_security.brain_context` at module load
    time would create a circular import (the brain context module is
    consumed by ``intent_service``/etc., which can be imported in test
    contexts before this module). The local import is intentional.
    """
    from services.mcp_security.brain_context import (
        _classify_items,
        _developer_guidance,
        _empty_signals,
        _extract_signals,
        typed_bundle_from_summary,
    )

    items = (bundle or {}).get("items") or [] if isinstance(bundle, dict) else []
    buckets = _classify_items(items)
    signals = _extract_signals(bundle)
    summary = {
        "available": bool(bundle),
        "degraded": bool((bundle or {}).get("degraded")) if isinstance(bundle, dict) else False,
        "items_count": len(items),
        "decisions": buckets["decisions"][:10],
        "threats": buckets["threats"][:10],
        "policies": buckets["policies"][:10],
        "related_changes": buckets["related_changes"][:10],
        "related_files": buckets["related_files"][:10],
        "discussions": buckets["discussions"][:10],
        "prior_agent_attempts": signals["prior_agent_attempts"],
        "risk_signals": signals["risk_signals"],
        "compliance_frameworks": signals["compliance_frameworks"],
        "dep_advisories": signals["dep_advisories"],
        "code_owners": signals["code_owners"],
        "recent_incidents": signals["recent_incidents"],
        "test_coverage": signals["test_coverage"],
        "hot_paths": signals["hot_paths"],
        "adrs": buckets.get("adrs", [])[:10],
        "rfcs": buckets.get("rfcs", [])[:10],
        "patterns": buckets.get("patterns", [])[:10],
        "antipatterns": buckets.get("antipatterns", [])[:10],
        "library_recommendations": buckets.get("library_recommendations", [])[:10],
        "data_classifications": buckets.get("data_classifications", [])[:10],
        "commitments": buckets.get("commitments", [])[:10],
        "defensive_techniques": buckets.get("defensive_techniques", [])[:10],
        "policy_exceptions": buckets.get("policy_exceptions", [])[:10],
        "on_call": buckets.get("on_call", [])[:10],
        "live_activity": buckets.get("live_activity", [])[:10],
        "repo": repo,
        "latency_ms": latency_ms,
        "source": "brain.ide_guidance.verify_dependencies",
    }
    if not bundle:
        empty = _empty_signals()
        summary.update(
            {
                "prior_agent_attempts": empty["prior_agent_attempts"],
                "risk_signals": empty["risk_signals"],
            }
        )
    summary["typed_bundle"] = typed_bundle_from_summary(summary)
    summary["developer_guidance"] = _developer_guidance(summary)
    summary["package_keys"] = package_keys
    return summary


def fetch_for_packages(
    *,
    org_id: Optional[int],
    repo: Optional[str],
    package_keys: Iterable[str],
    user_id: int | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Fetch Brain context for the dependency-set request.

    Returns an MCP-summary-shaped dict (see :class:`BrainContextSummaryModel`)
    so the route can serialise it onto the ``brain_context`` slot on the
    verify_dependencies response. Empty / ``available=False`` whenever
    Brain is disabled, the org is missing, or the upstream call fails.
    """

    keys = [k for k in (package_keys or []) if k]
    if org_id is None or org_id <= 0 or not _enabled() or not keys:
        return _project_to_summary(bundle=None, package_keys=keys, repo=repo, latency_ms=0)

    started = time.perf_counter()
    try:
        bundle = asyncio.run(
            _fetch_async(
                org_id=int(org_id),
                user_id=user_id,
                package_keys=keys,
                repo=repo,
                timeout_s=timeout_s,
            )
        )
    except RuntimeError:
        # Already inside an event loop (e.g. async test harness) — skip
        # rather than crash; verify_dependencies stays best-effort.
        bundle = None
    except Exception:  # pragma: no cover — keep enrichment best-effort
        bundle = None
    latency_ms = int((time.perf_counter() - started) * 1000)
    return _project_to_summary(
        bundle=bundle if isinstance(bundle, dict) else None,
        package_keys=keys,
        repo=repo,
        latency_ms=latency_ms,
    )
