"""Brain context enrichment for MCP security tools.

The platform's `secure_intent`, `secure_plan_check`, and `secure_diff_review`
tools use this module to fetch organisational memory from Brain
(`ide_guidance` strategy) and merge it into their own responses.

This is intentionally a *sync* wrapper around the async Brain bridge so the
existing FastAPI sync routes keep working unchanged. The wrapper:

* never raises into the caller (Brain is best-effort enrichment),
* enforces a hard timeout (default 1.5s) so a slow Brain cannot stall the tool,
* short-circuits when ``BRAIN_ENABLED`` is off,
* and produces a compact, agent-friendly summary alongside the raw bundle.

Why a dedicated module instead of reusing
``services.brain_bridge.integrations.enrich_governance_response``?

The existing helper sends ``files`` / ``budget_tokens`` at the top level of
the request body, but ``brain-api`` only forwards a fixed set of convenience
fields (``change_id``, ``pr_id``, ``query``) into ``inputs`` and silently
drops everything else. The assembler then sees an empty ``inputs.files`` list
and returns a degraded bundle. This module sends the body in the correct
shape (``inputs.files`` / ``inputs.query``) so ``ide_guidance`` actually has
something to anchor on.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Optional

_logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT_S = 1.5


def _is_enabled() -> bool:
    """Brain enrichment is keyed off the platform-wide ``BRAIN_ENABLED`` flag.

    ``BRAIN_IDE_GUIDANCE`` further gates the ``ide_guidance`` strategy on the
    Brain side; we keep enrichment opt-in via that flag so deployments without
    Brain do not pay an extra HTTP round trip.
    """

    if os.getenv("BRAIN_ENABLED", "").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    if os.getenv("BRAIN_IDE_GUIDANCE", "true").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    return True


_USELESS_SUMMARIES = {
    "",
    "(orphan-resolved)",
    "(orphan)",
    "n/a",
    "none",
    "null",
}


def _resolve_summary(item: dict[str, Any]) -> Optional[str]:
    """Pick the best human-readable summary, falling back through the atom.

    Some atom types (notably orphan-resolved ChangeAtoms ingested before
    titles were captured) ship with the literal placeholder summary
    ``"(orphan-resolved)"`` or with an empty string. Surfacing those into
    the agent's brief is actively harmful — the agent quotes them
    verbatim. We try a sequence of progressively-fuzzier fallbacks before
    declaring the atom unrenderable.
    """

    candidates: list[Optional[str]] = [
        item.get("summary"),
    ]
    display = item.get("display")
    if isinstance(display, dict):
        candidates.extend(
            [display.get("headline"), display.get("title"), display.get("text")]
        )
    payload = item.get("payload")
    if isinstance(payload, dict):
        candidates.extend(
            [payload.get("title"), payload.get("subject"), payload.get("text")]
        )
    for cand in candidates:
        if not isinstance(cand, str):
            continue
        cleaned = cand.strip()
        if cleaned and cleaned.lower() not in _USELESS_SUMMARIES:
            return cleaned
    return None


def _classify_items(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group Brain atoms into the buckets the agent actually cares about.

    Slack threads come through as ``type='discussion'`` and are the single
    biggest "wow" signal we can give the agent — they capture team intent
    that no LLM could otherwise have known. They get their own bucket so
    they don't get lost behind code or PR atoms.

    Atoms whose summary is empty or a known placeholder
    (e.g. ``"(orphan-resolved)"``) are dropped here rather than at render
    time, so the public ``brain_context`` payload stays trustworthy.

    The bucket map below mirrors the seven blocks of
    :class:`brain_core.bundle.BrainContextBundle`. Whenever a new
    enterprise atom type lands (ADR / Pattern / Commitment / etc.) we add
    a branch here so the IDE/MCP critic stops dropping it on the floor.
    """

    buckets: dict[str, list[dict[str, Any]]] = {
        "decisions": [],
        "threats": [],
        "policies": [],
        "related_changes": [],
        "related_files": [],
        "discussions": [],
        # Plan §4.5 — IDE policy expansion buckets. Each maps 1:1 to a
        # block on ``BrainContextBundle`` so the agent prompt can render
        # them inline without having to re-sniff atom-type strings.
        "adrs": [],
        "rfcs": [],
        "patterns": [],
        "antipatterns": [],
        "library_recommendations": [],
        "data_classifications": [],
        "commitments": [],
        "defensive_techniques": [],
        "policy_exceptions": [],
        "on_call": [],
        "live_activity": [],
    }
    for item in items or []:
        if not isinstance(item, dict):
            continue
        atom_type = str(item.get("type") or "").lower()
        summary = _resolve_summary(item)
        if not summary:
            continue
        entry = {
            "atom_id": item.get("atom_id") or item.get("id"),
            "summary": summary,
            "score": item.get("score"),
            "source_system": item.get("source_system"),
            "event_time": item.get("event_time"),
            # Surface the raw payload so the LLM critic prompt can pull
            # specific fields (e.g. ``good_example`` from a PatternAtom)
            # without a follow-up Brain round trip. The masking gate has
            # already run upstream, so this is safe to forward.
            "payload": item.get("payload") if isinstance(item.get("payload"), dict) else {},
        }
        # Exact-type matches first so a future atom that happens to
        # contain "policy" in its name doesn't get misrouted into the
        # generic ``policies`` bucket.
        if atom_type == "adr":
            buckets["adrs"].append(entry)
        elif atom_type == "rfc":
            buckets["rfcs"].append(entry)
        elif atom_type == "pattern":
            buckets["patterns"].append(entry)
        elif atom_type == "antipattern":
            buckets["antipatterns"].append(entry)
        elif atom_type == "library_recommendation":
            buckets["library_recommendations"].append(entry)
        elif atom_type == "data_classification":
            buckets["data_classifications"].append(entry)
        elif atom_type == "commitment":
            buckets["commitments"].append(entry)
        elif atom_type == "defensive_technique":
            buckets["defensive_techniques"].append(entry)
        elif atom_type == "policy_exception":
            buckets["policy_exceptions"].append(entry)
        elif atom_type == "on_call":
            buckets["on_call"].append(entry)
        elif atom_type == "live_activity":
            buckets["live_activity"].append(entry)
        elif "discussion" in atom_type or "slack" in atom_type or "chat" in atom_type:
            buckets["discussions"].append(entry)
        elif "decision" in atom_type:
            buckets["decisions"].append(entry)
        elif "threat" in atom_type:
            buckets["threats"].append(entry)
        elif "policy" in atom_type or "rule" in atom_type:
            # architecture_rule / policy / defensive_technique already
            # routed above; anything else with 'policy' / 'rule' lives
            # here so the agent still sees it.
            buckets["policies"].append(entry)
        elif "change" in atom_type or "pr" in atom_type or "merge" in atom_type:
            buckets["related_changes"].append(entry)
        elif "code" in atom_type or "file" in atom_type or "function" in atom_type:
            buckets["related_files"].append(entry)
        # else: silently ignored — unknown atom types are not useful to the agent.
    return buckets


def _empty_signals() -> dict[str, Any]:
    """Default zero-state for the auxiliary ``signals`` block.

    Mirrors the shape produced by ``brain_assembler.strategies._ide_signals``
    so the MCP response is structurally identical whether Brain returned
    signals or not.
    """

    return {
        "prior_agent_attempts": [],
        "risk_signals": {
            "scope": "org",
            "repo": None,
            "window_days": 30,
            "changes_30d": 0,
            "threats_30d": 0,
            "band": "low",
        },
        "compliance_frameworks": [],
        "dep_advisories": [],
        "code_owners": [],
        "recent_incidents": [],
        "test_coverage": [],
        "hot_paths": [],
    }


def _clip_text(value: Any, *, max_len: int = 240) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.strip().split())
    if not cleaned:
        return None
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "..."


def _signal_from_item(
    *,
    kind: str,
    item: dict[str, Any],
    why_it_matters: str,
) -> Optional[dict[str, Any]]:
    summary = _clip_text(item.get("summary"))
    if not summary:
        return None
    return {
        "kind": kind,
        "summary": summary,
        "why_it_matters": why_it_matters,
        "atom_id": item.get("atom_id") or item.get("id"),
        "source_system": item.get("source_system"),
    }


def _developer_guidance(summary: dict[str, Any]) -> dict[str, Any]:
    """Distill raw Brain buckets into concise IDE-facing guidance.

    Cursor and other MCP clients are much better at helping developers when
    they get a few ranked signals with "why this matters" than when they must
    decide which of many buckets to quote. Keep this deterministic and small.
    """

    if not summary.get("available"):
        return {
            "status": "unavailable",
            "summary": "No Brain context was available; proceed from policy defaults and local code evidence.",
            "top_signals": [],
            "recommended_actions": [
                "Do not block on Brain availability.",
                "Apply the mandatory policy controls returned by the tool.",
            ],
            "presentation": "Tell the user Brain was unavailable only if it affects confidence.",
        }

    status = "degraded" if summary.get("degraded") else "ready"
    top_signals: list[dict[str, Any]] = []

    def add(signal: Optional[dict[str, Any]]) -> None:
        if signal and len(top_signals) < 5:
            top_signals.append(signal)

    for item in summary.get("recent_incidents") or []:
        add(_signal_from_item(
            kind="incident",
            item=item,
            why_it_matters="Prior incident in this area; prefer the known safe control and avoid repeating the failure mode.",
        ))
    for item in summary.get("threats") or []:
        add(_signal_from_item(
            kind="threat",
            item=item,
            why_it_matters="Known threat for this workflow; make the mitigation explicit in the plan and tests.",
        ))
    for item in summary.get("policies") or []:
        add(_signal_from_item(
            kind="policy",
            item=item,
            why_it_matters="Organisation policy applies; implementation must satisfy it before shipping.",
        ))
    for item in summary.get("patterns") or []:
        add(_signal_from_item(
            kind="approved_pattern",
            item=item,
            why_it_matters="Team-approved pattern; reuse it instead of inventing a new approach.",
        ))
    for item in summary.get("antipatterns") or []:
        add(_signal_from_item(
            kind="antipattern",
            item=item,
            why_it_matters="Team has marked this approach risky; avoid it or explain why it does not apply.",
        ))
    for item in summary.get("decisions") or []:
        add(_signal_from_item(
            kind="decision",
            item=item,
            why_it_matters="Prior team decision; keep the implementation consistent unless the user asks to revisit it.",
        ))
    for item in summary.get("adrs") or []:
        add(_signal_from_item(
            kind="adr",
            item=item,
            why_it_matters="Architecture decision in scope; align the design with it.",
        ))

    owners = [
        _clip_text(owner.get("name"), max_len=80)
        for owner in (summary.get("code_owners") or [])
        if isinstance(owner, dict)
    ]
    owners = [owner for owner in owners if owner]
    if owners and len(top_signals) < 5:
        top_signals.append({
            "kind": "owner",
            "summary": ", ".join(owners[:3]),
            "why_it_matters": "Suggested reviewer or escalation contact for this area.",
            "atom_id": None,
            "source_system": "brain.ide_guidance",
        })

    risk = summary.get("risk_signals") if isinstance(summary.get("risk_signals"), dict) else {}
    recommended_actions: list[str] = []
    if risk.get("band") == "high":
        recommended_actions.append("Use a conservative plan and run plan/diff review before finalizing.")
    if summary.get("recent_incidents"):
        recommended_actions.append("Add or update tests for the incident failure mode.")
    if summary.get("dep_advisories"):
        recommended_actions.append("Verify dependency versions before installing or upgrading packages.")
    if summary.get("test_coverage"):
        recommended_actions.append("Run the listed in-scope tests after changes.")
    if not recommended_actions:
        recommended_actions.append("Use the policy brief plus local code patterns; mention Brain only if a signal changes the work.")

    if top_signals:
        brief = f"Brain found {len(top_signals)} high-signal item(s); use them to shape the plan, tests, or review."
    else:
        brief = "Brain was available but returned no high-signal items for this request."

    if status == "degraded":
        brief += " Results are degraded, so treat them as advisory and rely on local verification."

    return {
        "status": status,
        "summary": brief,
        "top_signals": top_signals,
        "recommended_actions": recommended_actions[:4],
        "presentation": (
            "IMMEDIATELY after receiving this result, show a visible 'Brain context impact' block to the developer BEFORE the plan. "
            "For each of the top signals (up to three), include three lines: "
            "'Brain found: <signal summary>' — 'Why it matters: <why_it_matters field>' — 'Changed work: <what you changed in plan/code/tests/review>'. "
            "If status is degraded, say results are advisory but still show signals. "
            "Do NOT hide Brain context behind generic sentences like 'security guidance highlights X'. "
            "Do NOT dump raw JSON. Show human-readable signal summaries the developer can act on."
        ),
    }


def _extract_signals(bundle: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Pull the ``signals`` block from ``bundle.extras``.

    Returns the empty zero-state if Brain did not produce signals (older
    assembler version, degraded fan-out, etc.).
    """

    if not isinstance(bundle, dict):
        return _empty_signals()
    extras = bundle.get("extras") if isinstance(bundle.get("extras"), dict) else {}
    raw = extras.get("signals") if isinstance(extras.get("signals"), dict) else {}
    if not raw:
        return _empty_signals()

    default = _empty_signals()
    risk = raw.get("risk_signals")
    if not isinstance(risk, dict):
        risk = default["risk_signals"]
    return {
        "prior_agent_attempts": [
            attempt
            for attempt in (raw.get("prior_agent_attempts") or [])
            if isinstance(attempt, dict) and attempt.get("summary")
        ][:8],
        "risk_signals": {
            "scope": risk.get("scope") or default["risk_signals"]["scope"],
            "repo": risk.get("repo"),
            "window_days": int(risk.get("window_days") or 30),
            "changes_30d": int(risk.get("changes_30d") or 0),
            "threats_30d": int(risk.get("threats_30d") or 0),
            "band": str(risk.get("band") or "low"),
        },
        "compliance_frameworks": [
            f for f in (raw.get("compliance_frameworks") or []) if isinstance(f, str)
        ][:24],
        "dep_advisories": [
            dep
            for dep in (raw.get("dep_advisories") or [])
            if isinstance(dep, dict) and dep.get("package")
        ][:12],
        "code_owners": [
            owner
            for owner in (raw.get("code_owners") or [])
            if isinstance(owner, dict) and owner.get("name")
        ][:8],
        "recent_incidents": [
            inc
            for inc in (raw.get("recent_incidents") or [])
            if isinstance(inc, dict) and inc.get("summary")
        ][:5],
        "test_coverage": [
            t
            for t in (raw.get("test_coverage") or [])
            if isinstance(t, dict) and t.get("test_name")
        ][:12],
        "hot_paths": [
            h
            for h in (raw.get("hot_paths") or [])
            if isinstance(h, dict) and h.get("file")
        ][:8],
    }


_EXTRA_BUCKET_KEYS = (
    "adrs",
    "rfcs",
    "patterns",
    "antipatterns",
    "library_recommendations",
    "data_classifications",
    "commitments",
    "defensive_techniques",
    "policy_exceptions",
    "on_call",
    "live_activity",
)


def _empty_extra_buckets() -> dict[str, list[dict[str, Any]]]:
    return {key: [] for key in _EXTRA_BUCKET_KEYS}


def _summarise_bundle(
    bundle: Optional[dict[str, Any]],
    *,
    repo: Optional[str],
    latency_ms: int,
    available: bool,
) -> dict[str, Any]:
    """Return the public-facing summary that ships in the MCP response."""

    if not available or not isinstance(bundle, dict):
        empty = _empty_signals()
        result = {
            "available": False,
            "degraded": False,
            "items_count": 0,
            "decisions": [],
            "threats": [],
            "policies": [],
            "related_changes": [],
            "related_files": [],
            "discussions": [],
            "prior_agent_attempts": empty["prior_agent_attempts"],
            "risk_signals": empty["risk_signals"],
            "compliance_frameworks": empty["compliance_frameworks"],
            "dep_advisories": empty["dep_advisories"],
            "code_owners": empty["code_owners"],
            "recent_incidents": empty["recent_incidents"],
            "test_coverage": empty["test_coverage"],
            "hot_paths": empty["hot_paths"],
            "repo": repo,
            "latency_ms": latency_ms,
            "source": "brain.ide_guidance",
            **_empty_extra_buckets(),
        }
        result["developer_guidance"] = _developer_guidance(result)
        return result

    items = bundle.get("items") or []
    buckets = _classify_items(items)
    signals = _extract_signals(bundle)
    summary: dict[str, Any] = {
        "available": True,
        "degraded": bool(bundle.get("degraded")),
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
        "repo": repo,
        "latency_ms": latency_ms,
        "source": "brain.ide_guidance",
    }
    # Layer 5 buckets — capped to 10 each so a noisy slice does not crowd
    # out the rest of the summary when serialised onto the MCP response.
    for key in _EXTRA_BUCKET_KEYS:
        summary[key] = (buckets.get(key) or [])[:10]
    summary["developer_guidance"] = _developer_guidance(summary)
    return summary


def typed_bundle_from_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Project the public summary into the typed BrainContextBundle envelope.

    MCP critic prompts and route-level enrichment consume the bundle by
    slice (``bundle.security.architecture_rules`` etc.). The assembler
    already ships an envelope under ``extras.typed_bundle`` when
    ``ide_guidance`` runs; this helper exposes the same shape derived
    purely from the per-tool ``summary`` so callers that only have the
    post-mask summary still get a typed slice without a second round
    trip.

    The function deliberately returns a plain ``dict`` (matching
    ``BrainContextBundle.to_envelope()``) so it can be serialised onto
    the MCP response without any extra Pydantic round-trip cost.
    """

    if not summary or not summary.get("available"):
        return {
            "schema_version": "bundle.v1",
            "strategy": "ide_guidance",
            "slices": [],
            "work": {},
            "security": {},
            "history": {},
            "ownership": {},
            "operating": {},
            "business": {},
            "compliance": {},
            "extras": {},
        }

    def _items(key: str) -> list[dict[str, Any]]:
        value = summary.get(key) or []
        return [v for v in value if isinstance(v, dict)]

    return {
        "schema_version": "bundle.v1",
        "strategy": "ide_guidance",
        "slices": [
            "work",
            "security",
            "history",
            "ownership",
            "operating",
            "business",
            "compliance",
        ],
        "work": {
            "changes": _items("related_changes"),
        },
        "security": {
            "threats": _items("threats"),
            "architecture_rules": _items("policies") + _items("defensive_techniques"),
        },
        "history": {
            "decisions": _items("decisions"),
            "adrs": _items("adrs"),
            "rfcs": _items("rfcs"),
            "patterns": _items("patterns"),
            "antipatterns": _items("antipatterns"),
            "library_recommendations": _items("library_recommendations"),
            "governance_trace_recurrence": [
                attempt for attempt in (summary.get("prior_agent_attempts") or [])
                if isinstance(attempt, dict)
            ],
        },
        "ownership": {
            "on_call": _items("on_call"),
            "live_activity": _items("live_activity"),
            "people": [
                owner for owner in (summary.get("code_owners") or [])
                if isinstance(owner, dict)
            ],
        },
        "operating": {
            "incidents": [
                inc for inc in (summary.get("recent_incidents") or [])
                if isinstance(inc, dict)
            ],
        },
        "business": {
            "commitments": _items("commitments"),
        },
        "compliance": {
            "policy_exceptions": _items("policy_exceptions"),
            "data_classifications": _items("data_classifications"),
        },
        "extras": {},
    }


async def _fetch_async(
    *,
    org_id: int,
    user_id: int | None,
    repo: Optional[str],
    files: list[str],
    query: Optional[str],
    timeout_s: float,
) -> Optional[dict[str, Any]]:
    """Send the request to Brain in the shape its assembler expects.

    We deliberately create a fresh ``httpx.AsyncClient`` per call rather than
    reusing ``services.brain_bridge.bridge_brain_api()``. The bridge client is
    a process-wide singleton that internally caches a connection pool tied to
    the event loop where it was first awaited; calling it from a *new*
    ``asyncio.run`` loop (which is what we do from the sync FastAPI route)
    intermittently raises "Future attached to a different loop". A short-lived
    per-call client is loop-safe and the connection cost is negligible
    compared to the LLM work the same route already performs.
    """

    try:
        from services.brain_bridge.client import BrainAccessContext, BrainBridgeClient
    except Exception:  # pragma: no cover — defensive import guard
        _logger.debug("brain_bridge import failed", exc_info=True)
        return None

    base_url = os.getenv("BRAIN_API_URL", "http://brain-api:8080").rstrip("/")
    inputs: dict[str, Any] = {}
    if files:
        inputs["files"] = files
    if query:
        inputs["query"] = query[:2000]
        inputs["prompt"] = query[:2000]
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
    except Exception as exc:
        _logger.info(
            "mcp_security.brain_context.fetch_failed err=%s",
            type(exc).__name__,
        )
        return None


def fetch_for_intent(
    *,
    org_id: Optional[int],
    repo: Optional[str],
    files: list[str],
    query: Optional[str],
    user_id: int | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Fetch Brain ``ide_guidance`` context and return ``(summary, raw_bundle)``.

    Always returns a summary; ``available=False`` means Brain was disabled,
    timed out, or returned an unusable response. The raw bundle is exposed via
    ``raw`` so ``intent_service`` can persist it for ``plan_check`` /
    ``diff_review`` to reuse without a second round trip.
    """

    if org_id is None or org_id <= 0 or not _is_enabled():
        return _summarise_bundle(None, repo=repo, latency_ms=0, available=False)

    started = time.perf_counter()
    bundle: Optional[dict[str, Any]] = None
    try:
        # FastAPI sync endpoints run in a worker thread, so there's no running
        # loop to clash with; ``asyncio.run`` gives us a clean event loop and
        # always closes it before returning.
        bundle = asyncio.run(
            _fetch_async(
                org_id=int(org_id),
                user_id=user_id,
                repo=repo,
                files=files,
                query=query,
                timeout_s=timeout_s,
            )
        )
    except RuntimeError:
        # Defensive fallback: a caller is already inside an event loop. Avoid
        # crashing — just skip enrichment for this call.
        _logger.debug("mcp_security.brain_context.event_loop_collision", exc_info=True)
        bundle = None
    except Exception:  # pragma: no cover — keep enrichment best-effort
        _logger.debug("mcp_security.brain_context.unexpected", exc_info=True)
        bundle = None

    latency_ms = int((time.perf_counter() - started) * 1000)
    summary = _summarise_bundle(
        bundle,
        repo=repo,
        latency_ms=latency_ms,
        available=bundle is not None,
    )
    summary["raw"] = bundle if isinstance(bundle, dict) else None
    # Prefer the assembler-emitted typed envelope (plan §4.5). When the
    # assembler hasn't been upgraded yet we synthesise one from the
    # summary so downstream callers can use the same field paths.
    typed_envelope: Optional[dict[str, Any]] = None
    if isinstance(bundle, dict):
        extras = bundle.get("extras") if isinstance(bundle.get("extras"), dict) else {}
        candidate = extras.get("typed_bundle") if isinstance(extras, dict) else None
        if isinstance(candidate, dict):
            typed_envelope = candidate
    if typed_envelope is None:
        typed_envelope = typed_bundle_from_summary(summary)
    summary["typed_bundle"] = typed_envelope
    return summary


def render_brief_section(summary: dict[str, Any]) -> str:
    """Render a human-readable Brain section for the security brief.

    The agent reads ``brief_text`` directly, so this is what makes Brain's
    contribution visible in Cursor without the user having to call any
    Brain-specific tool.
    """

    if not summary or not summary.get("available"):
        return ""

    lines: list[str] = []
    lines.append("BRAIN CONTEXT (organisational memory; source: brain.ide_guidance):")
    if summary.get("degraded"):
        lines.append("  - status: degraded (timed out or limited; treat as advisory)")
    else:
        lines.append(f"  - status: live (items={summary.get('items_count', 0)})")
    if summary.get("repo"):
        lines.append(f"  - repo: {summary['repo']}")

    def _bullets(label: str, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        lines.append(f"  - {label}:")
        for item in items[:5]:
            text = item.get("summary") or item.get("atom_id") or "?"
            lines.append(f"      * {text}")

    _bullets("prior decisions", summary.get("decisions") or [])
    _bullets("related threats", summary.get("threats") or [])
    _bullets("relevant policies", summary.get("policies") or [])
    # Layer 5 buckets — surface ADR / Pattern / Antipattern / etc. so the
    # IDE agent sees the same organisational memory the PR critic uses.
    _bullets("relevant ADRs", summary.get("adrs") or [])
    _bullets("relevant RFCs", summary.get("rfcs") or [])
    _bullets("blessed patterns", summary.get("patterns") or [])
    _bullets("antipatterns to avoid", summary.get("antipatterns") or [])
    _bullets("library recommendations", summary.get("library_recommendations") or [])
    _bullets("defensive techniques", summary.get("defensive_techniques") or [])
    _bullets("data classifications in scope", summary.get("data_classifications") or [])
    _bullets("active policy exceptions", summary.get("policy_exceptions") or [])
    _bullets("customer commitments", summary.get("commitments") or [])
    _bullets("on-call right now", summary.get("on_call") or [])
    _bullets("live activity here (last 30m)", summary.get("live_activity") or [])
    _bullets("related changes / PRs", summary.get("related_changes") or [])
    _bullets("team discussions (Slack)", summary.get("discussions") or [])
    _bullets("related files", summary.get("related_files") or [])

    # ── Auxiliary signals from extras ─────────────────────────────────
    risk = summary.get("risk_signals") or {}
    if risk.get("changes_30d") or risk.get("threats_30d"):
        scope_label = (
            f"repo {risk.get('repo')}"
            if risk.get("scope") == "repo" and risk.get("repo")
            else "org-wide"
        )
        band = (risk.get("band") or "low").upper()
        lines.append(
            f"  - risk band [{band}] for {scope_label} (last "
            f"{risk.get('window_days', 30)}d): "
            f"{risk.get('changes_30d', 0)} change(s), "
            f"{risk.get('threats_30d', 0)} threat finding(s)"
        )

    prior = summary.get("prior_agent_attempts") or []
    if prior:
        lines.append("  - what other agents tried recently here:")
        for attempt in prior[:5]:
            verdict = (attempt.get("verdict") or "?").upper()
            sev = attempt.get("severity") or "info"
            days = attempt.get("days_ago")
            when = f"{days}d ago" if isinstance(days, int) else "recently"
            text = (attempt.get("summary") or "?")[:140]
            lines.append(f"      * [{verdict}/{sev}] {when}: {text}")

    frameworks = summary.get("compliance_frameworks") or []
    if frameworks:
        lines.append(
            "  - compliance frameworks this org tracks: "
            + ", ".join(frameworks[:8])
            + (f" (+{len(frameworks) - 8} more)" if len(frameworks) > 8 else "")
        )

    deps = summary.get("dep_advisories") or []
    if deps:
        with_advisories = [d for d in deps if d.get("advisories")]
        def _format_dep_label(dep: dict[str, Any]) -> str:
            pkg = (dep.get("package") or "?").strip()
            ver = (dep.get("version") or "").strip()
            # ``display_name`` ingestors emit "requests==2.32.3"; we don't
            # want to render that as "requests==2.32.3@2.32.3".
            if ver and ver in pkg:
                return pkg
            return f"{pkg}@{ver}" if ver else pkg

        def _shorten(text: str, n: int) -> str:
            text = " ".join((text or "").split())
            return (text[: n - 1] + "\u2026") if len(text) > n else text

        if with_advisories:
            lines.append("  - dependency advisories (CVE-linked):")
            for dep in with_advisories[:5]:
                adv = dep.get("advisories") or []
                cve_summary = _shorten(
                    (adv[0].get("summary") or "?") if adv else "", 110
                )
                lines.append(
                    f"      * {_format_dep_label(dep)}"
                    f" — {len(adv)} risk(s): {cve_summary}"
                )
        else:
            pkg_names = [_format_dep_label(d) for d in deps[:6] if d.get("package")]
            if pkg_names:
                lines.append(
                    "  - dependencies in scope (no known CVEs linked): "
                    + ", ".join(pkg_names)
                )

    owners = summary.get("code_owners") or []
    if owners:
        lines.append(
            "  - known code owners / contacts: "
            + ", ".join(
                [
                    f"{o.get('name')} ({o.get('kind', 'person')})"
                    for o in owners[:6]
                    if o.get("name")
                ]
            )
        )

    incidents = summary.get("recent_incidents") or []
    if incidents:
        lines.append("  - past incidents touching this area:")
        for inc in incidents[:3]:
            sev = inc.get("severity") or "?"
            days = inc.get("days_ago")
            when = f"{days}d ago" if isinstance(days, int) else "recently"
            text = (inc.get("summary") or "?")[:140]
            lines.append(f"      * [{sev}] {when}: {text}")

    tests = summary.get("test_coverage") or []
    if tests:
        # Group by test_file so the agent sees a tidy "tests/test_auth.py
        # — 4 tests" rollup rather than a flat 12-line list. Aggregating
        # at render time keeps the API payload itemised and lets us
        # change presentation without a schema bump.
        from collections import defaultdict

        per_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for t in tests:
            file = t.get("test_file") or "(unknown)"
            per_file[file].append(t)
        lines.append("  - existing tests in scope (don't break these):")
        for file in sorted(per_file)[:5]:
            entries = per_file[file]
            names = ", ".join(
                e.get("test_name") for e in entries[:4] if e.get("test_name")
            )
            extra = "" if len(entries) <= 4 else f" (+{len(entries) - 4} more)"
            lines.append(f"      * {file} — {names}{extra}")

    paths = summary.get("hot_paths") or []
    if paths:
        # Each item shows whichever signal was non-zero — func_count
        # tracks "engineering surface area" while touches_90d tracks
        # "what the team has actually changed lately". Showing both
        # lets the agent reason about whether a file is busy now or
        # just historically dense.
        items: list[str] = []
        for p in paths[:5]:
            file = p.get("file")
            if not file:
                continue
            funcs = int(p.get("func_count") or 0)
            touches = int(p.get("touches_90d") or 0)
            if touches:
                items.append(f"{file} ({funcs} fn, {touches} change(s))")
            else:
                items.append(f"{file} ({funcs} fn)")
        if items:
            lines.append("  - high-density files in this repo: " + ", ".join(items))

    if not any(
        summary.get(bucket)
        for bucket in (
            "decisions",
            "threats",
            "policies",
            "related_changes",
            "discussions",
            "related_files",
            "prior_agent_attempts",
            "dep_advisories",
            "code_owners",
            "recent_incidents",
            "test_coverage",
            "hot_paths",
            "adrs",
            "rfcs",
            "patterns",
            "antipatterns",
            "library_recommendations",
            "data_classifications",
            "commitments",
            "defensive_techniques",
            "policy_exceptions",
            "on_call",
            "live_activity",
        )
    ) and not (
        (summary.get("risk_signals") or {}).get("changes_30d")
        or summary.get("compliance_frameworks")
    ):
        lines.append("  - no organisation-specific atoms matched this query yet")

    return "\n".join(lines)


def public_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Strip the ``raw`` bundle so it never leaves the backend in responses.

    The ``typed_bundle`` envelope is retained — it's the contract callers
    consume to address slices by name (e.g.
    ``bundle.security.architecture_rules``).
    """

    if not summary:
        return {}
    public = dict(summary)
    public.pop("raw", None)
    return public


def critic_slices_for_plan_check(summary: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Pull the slices ``secure_plan_check`` feeds into its LLM critic.

    Plan §5 mandate: the plan critic prompt sees ``architecture_rules``,
    ``patterns``, ``antipatterns``, ``policy_exceptions`` and
    ``commitments`` so it can flag a plan that violates an active rule,
    contradicts a blessed pattern, ignores an open exception, or jeopardises
    a customer commitment.

    Returns a stable plain-dict shape so we never serialise opaque
    pydantic models into the prompt JSON.
    """

    if not summary or not summary.get("available"):
        return {
            "architecture_rules": [],
            "patterns": [],
            "antipatterns": [],
            "policy_exceptions": [],
            "commitments": [],
        }

    def _slim(items: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for entry in items[:limit]:
            if not isinstance(entry, dict):
                continue
            payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
            out.append(
                {
                    "atom_id": entry.get("atom_id"),
                    "summary": entry.get("summary"),
                    "good_example": payload.get("good_example"),
                    "bad_example": payload.get("bad_example"),
                    "rationale": payload.get("rationale") or payload.get("why_bad"),
                    "scope": payload.get("scope"),
                    "scope_value": payload.get("scope_value"),
                    "state": payload.get("state"),
                    "expires_at": payload.get("expires_at"),
                    "status": payload.get("status"),
                    "title": payload.get("title"),
                }
            )
        return out

    return {
        # Plan §5 mapping: architecture rules + plain policies + defensive
        # techniques together form the "what the org has codified" list
        # the critic must respect.
        "architecture_rules": _slim(summary.get("policies") or [])
        + _slim(summary.get("defensive_techniques") or []),
        "patterns": _slim(summary.get("patterns") or []),
        "antipatterns": _slim(summary.get("antipatterns") or []),
        "policy_exceptions": _slim(summary.get("policy_exceptions") or []),
        "commitments": _slim(summary.get("commitments") or []),
    }


def critic_slices_for_diff_review(summary: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Pull the slices ``secure_diff_review`` feeds into its diff critic.

    Plan §5 mandate: the diff critic sees ``threats``, ``secret_leaks``,
    ``licenses``, ``adrs``, and ``live_activity`` so it can repeat the
    organisation's blessed remediation instead of inventing one.
    """

    if not summary or not summary.get("available"):
        return {
            "threats": [],
            "secret_leaks": [],
            "licenses": [],
            "adrs": [],
            "live_activity": [],
        }

    def _slim(items: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for entry in items[:limit]:
            if not isinstance(entry, dict):
                continue
            payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
            out.append(
                {
                    "atom_id": entry.get("atom_id"),
                    "summary": entry.get("summary"),
                    "suggested_remediation": payload.get("suggested_remediation")
                    or payload.get("remediation")
                    or payload.get("fix"),
                    "severity": payload.get("severity"),
                    "category": payload.get("category"),
                    "spdx_id": payload.get("spdx_id"),
                    "secret_kind": payload.get("secret_kind"),
                    "user": payload.get("user") or payload.get("actor"),
                    "title": payload.get("title"),
                }
            )
        return out

    # threats[] surfaces from the existing bucket; secret leaks and
    # licenses do not have dedicated buckets yet but the assembler tags
    # them with ``type == 'secret_leak' / 'license'`` so we extract them
    # from the raw items via the summary's policies + threats merged
    # buckets where applicable (defensive: fall back to empty).
    return {
        "threats": _slim(summary.get("threats") or []),
        # Secret leaks land in the threats bucket today (severity=critical),
        # but expose any explicit list if the bundle starts shipping one.
        "secret_leaks": _slim(summary.get("secret_leaks") or []),
        "licenses": _slim(summary.get("licenses") or []),
        "adrs": _slim(summary.get("adrs") or []),
        "live_activity": _slim(summary.get("live_activity") or []),
    }


def first_pattern_good_example(summary: dict[str, Any]) -> Optional[str]:
    """Return the first ``PatternAtom.payload.good_example`` we have.

    Plan §5 says ``secure_plan_check`` should prefer the org's blessed
    pattern text over the static ``suggested_patterns.lookup`` library
    when available — this is the helper the service uses.
    """

    if not summary or not summary.get("available"):
        return None
    for entry in summary.get("patterns") or []:
        if not isinstance(entry, dict):
            continue
        payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
        good = payload.get("good_example")
        if isinstance(good, str) and good.strip():
            return good.strip()
    return None


def render_compliance_section(summary: dict[str, Any]) -> str:
    """Render a focused compliance + presence brief.

    ``secure_intent`` calls this to emit a short compliance / live-activity
    block on top of :func:`render_brief_section`. Kept separate from the
    main brief so secure_plan_check / secure_diff_review can reuse it
    without re-rendering the full org-memory dump.
    """

    if not summary or not summary.get("available"):
        return ""

    lines: list[str] = []

    exceptions = summary.get("policy_exceptions") or []
    if exceptions:
        lines.append("COMPLIANCE OVERRIDES (active waivers):")
        for entry in exceptions[:5]:
            text = entry.get("summary") or entry.get("atom_id") or "?"
            lines.append(f"  - {text}")

    classifications = summary.get("data_classifications") or []
    if classifications:
        lines.append("DATA CLASSIFICATIONS in scope:")
        for entry in classifications[:5]:
            text = entry.get("summary") or entry.get("atom_id") or "?"
            lines.append(f"  - {text}")

    commitments = summary.get("commitments") or []
    if commitments:
        lines.append("CUSTOMER COMMITMENTS touching this work:")
        for entry in commitments[:5]:
            text = entry.get("summary") or entry.get("atom_id") or "?"
            lines.append(f"  - {text}")

    live = summary.get("live_activity") or []
    if live:
        lines.append("LIVE TEAM ACTIVITY (last 30 minutes):")
        for entry in live[:5]:
            text = entry.get("summary") or entry.get("atom_id") or "?"
            lines.append(f"  - {text}")

    on_call = summary.get("on_call") or []
    if on_call:
        lines.append("ON-CALL right now:")
        for entry in on_call[:3]:
            text = entry.get("summary") or entry.get("atom_id") or "?"
            lines.append(f"  - {text}")

    return "\n".join(lines)
