"""Deterministic intent router for ``POST /v1/brain/ask`` (plan §4.7).

Maps a free-text question (+ optional context) to one of:

* the 8 Layer-7 fusion strategies (``ship_now``, ``design_history``,
  ``incident_response``, ``expert_finder``, ``org_context``,
  ``pr_value``, ``slack_qa``, ``compliance_evidence``)
* the semantic fallback (``brain_query``)

The router is deterministic — no LLM call. Each rule is a small set
of keywords / regex patterns so the routing decision is auditable
and unit-testable.

``intent_hint`` always wins; the router will return the hint
unchanged so callers (e.g. the Slack ``/ask-brain compliance``
subcommand) can pin a strategy without depending on the heuristic
matching the user's exact phrasing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

# ---------------------------------------------------------------------------
# Intent classes — what the router returns and how it maps to a strategy.
# ---------------------------------------------------------------------------

# Intent → (strategy, optional kind / sub-intent fed into ``inputs``)
INTENT_TO_STRATEGY: dict[str, tuple[str, dict[str, str]]] = {
    "compliance": ("compliance_evidence", {"kind": "nl_answer"}),
    "change_why": ("change_view", {}),
    "ownership": ("slack_qa", {"intent": "ownership"}),
    "findings": ("slack_qa", {"intent": "findings"}),
    "similar": ("slack_qa", {"intent": "similar"}),
    "ship_now": ("ship_now", {}),
    "design_history": ("design_history", {}),
    "incident_response": ("incident_response", {}),
    "expert_finder": ("expert_finder", {}),
    "org_context": ("org_context", {}),
    "pr_value": ("pr_value", {}),
    # Fallback — the route's caller turns this into a /v1/search call.
    "brain_query": ("brain_query", {}),
}

# Aliases callers may use for ``intent_hint``.
_HINT_ALIASES: dict[str, str] = {
    "auto": "",  # explicit auto = run the router
    "brain.query": "brain_query",
    "search": "brain_query",
    "compliance_evidence": "compliance",
    "compliance_ask": "compliance",
    "compliance_nl": "compliance",
    "ship": "ship_now",
    "ship-now": "ship_now",
    "design": "design_history",
    "design-history": "design_history",
    "incident": "incident_response",
    "incident-response": "incident_response",
    "expert": "expert_finder",
    "expert-finder": "expert_finder",
    "org": "org_context",
    "org-context": "org_context",
    "pr": "pr_value",
    "pr-value": "pr_value",
    "value": "pr_value",
    "why": "change_why",
    "change": "change_why",
    "who-owns": "ownership",
    "owner": "ownership",
    "similar-to": "similar",
}

# Compliance keyword set — case insensitive, word-bounded.
_COMPLIANCE_KEYWORDS = (
    "soc2",
    "soc 2",
    "iso 27001",
    "iso27001",
    "eu ai act",
    "control",
    "evidence",
    "attestation",
    "audit",
    "compliance",
)

# Change reference regex — PR numbers, chg_ ids, Change-Id trailer.
_CHANGE_REF_RE = re.compile(
    r"(#\d{1,6}|chg_[a-z0-9]{6,}|change-id:\s*\S+)",
    re.IGNORECASE,
)

_WHY_RE = re.compile(r"\bwhy\b", re.IGNORECASE)
_OWNERSHIP_RE = re.compile(
    r"(who owns|owner of|owners? of|team for)\b",
    re.IGNORECASE,
)
_FINDINGS_RE = re.compile(
    r"(findings? on|vulnerabilit(y|ies) in|threats? in)\b",
    re.IGNORECASE,
)
_SIMILAR_RE = re.compile(r"(similar to|anything like|like )\b", re.IGNORECASE)
_SHIP_NOW_RE = re.compile(
    r"(ship now|deploy now|can i ship|safe to deploy)\b",
    re.IGNORECASE,
)
_DESIGN_HISTORY_RE = re.compile(
    r"(why does this code|design history|adr for|rfc for)\b",
    re.IGNORECASE,
)
_INCIDENT_RE = re.compile(
    r"(what broke|incident|what happened to|outage)\b",
    re.IGNORECASE,
)
_EXPERT_RE = re.compile(
    r"(expert|who knows|who should review|reviewer for)\b",
    re.IGNORECASE,
)
_ORG_CONTEXT_RE = re.compile(
    r"(okr|quarter|roadmap|customer impact|cost of|are we on track|sprint)\b",
    re.IGNORECASE,
)
_PR_VALUE_RE = re.compile(
    r"(is this pr safe|pr comment|review this pr|value of (?:this )?pr)\b",
    re.IGNORECASE,
)
_CHANGE_CONTEXT_RE = re.compile(
    r"(connected|artifact|source|status|summary|summari[sz]e|what(?:'s| is)? linked|"
    r"what .*change|show .*change|list .*change)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class IntentDecision:
    """Router result.

    ``strategy`` is the assembler strategy id. ``inputs_overlay`` is
    merged into the request inputs (e.g. ``{"intent": "ownership"}``
    for slack_qa). ``intent`` is the bare semantic label echoed back
    to the caller for telemetry / display.
    """

    intent: str
    strategy: str
    inputs_overlay: dict[str, str]
    matched_rule: str

    def merge_inputs(self, inputs: dict) -> dict:
        return {**inputs, **self.inputs_overlay}


def _normalise_hint(hint: str | None) -> str:
    if not hint:
        return ""
    raw = hint.strip().lower()
    return _HINT_ALIASES.get(raw, raw)


def route(
    *,
    question: str,
    intent_hint: str | None = None,
    context: dict | None = None,
) -> IntentDecision:
    """Pick an intent for ``question``.

    Order matters: rules are evaluated top-down; the first match wins.
    The order intentionally mirrors plan §4.7's bullet list so that
    reviewers can read both side-by-side.
    """
    ctx = context or {}
    hint = _normalise_hint(intent_hint)
    if hint and hint in INTENT_TO_STRATEGY:
        strategy, overlay = INTENT_TO_STRATEGY[hint]
        return IntentDecision(
            intent=hint,
            strategy=strategy,
            inputs_overlay=dict(overlay),
            matched_rule="intent_hint",
        )

    q = question or ""
    ql = q.lower()

    # Compliance keywords → compliance_evidence (with kind=nl_answer).
    if any(_word_in(kw, ql) for kw in _COMPLIANCE_KEYWORDS):
        return _decision("compliance", "compliance_keywords")

    # "why" + change reference → change_view.
    has_change_ref = (
        bool(_CHANGE_REF_RE.search(q))
        or bool(ctx.get("change_id"))
        or bool(ctx.get("pr"))
    )
    if _WHY_RE.search(q) and has_change_ref:
        return _decision("change_why", "why+change_ref")
    if has_change_ref and _CHANGE_CONTEXT_RE.search(q):
        return _decision("change_why", "change_context_phrase")

    if _OWNERSHIP_RE.search(q):
        return _decision("ownership", "ownership_phrase")
    if _FINDINGS_RE.search(q):
        return _decision("findings", "findings_phrase")
    if _SIMILAR_RE.search(q):
        return _decision("similar", "similar_phrase")
    if _SHIP_NOW_RE.search(q):
        return _decision("ship_now", "ship_now_phrase")
    if _DESIGN_HISTORY_RE.search(q):
        return _decision("design_history", "design_history_phrase")
    if _INCIDENT_RE.search(q):
        return _decision("incident_response", "incident_phrase")
    if _EXPERT_RE.search(q):
        return _decision("expert_finder", "expert_phrase")
    if _ORG_CONTEXT_RE.search(q):
        return _decision("org_context", "org_context_phrase")
    if _PR_VALUE_RE.search(q):
        return _decision("pr_value", "pr_value_phrase")

    return _decision("brain_query", "fallback")


def _decision(intent: str, rule: str) -> IntentDecision:
    strategy, overlay = INTENT_TO_STRATEGY[intent]
    return IntentDecision(
        intent=intent,
        strategy=strategy,
        inputs_overlay=dict(overlay),
        matched_rule=rule,
    )


def _word_in(needle: str, haystack: str) -> bool:
    """Word-bounded substring match used for compliance keywords.

    The needle is allowed to contain spaces (e.g. "soc 2"); a plain
    ``in`` check would falsely match ``soc2`` inside ``socket``.
    """
    if " " in needle:
        return needle in haystack
    # Boundary check via regex on \b for single-word matches.
    return bool(re.search(rf"\b{re.escape(needle)}\b", haystack))


__all__ = [
    "INTENT_TO_STRATEGY",
    "IntentDecision",
    "route",
]


def list_strategies() -> Iterable[str]:
    """Return the set of strategy ids the router can dispatch to."""
    return sorted({s for s, _ in INTENT_TO_STRATEGY.values()})
