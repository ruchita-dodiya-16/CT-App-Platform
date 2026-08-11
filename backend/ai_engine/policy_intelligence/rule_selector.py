"""
Select relevant org/project rules for an intent (Phase 4).

Lightweight keyword overlap; no LLM.
"""

from __future__ import annotations

import re
from typing import Iterable

from policy_intelligence.rules_schema import IntentOutput, RuleRecord


def _tokens(s: str) -> set[str]:
    return {t for t in re.split(r"[^a-zA-Z0-9_]+", s.lower()) if len(t) > 2}


def score_rule(intent: IntentOutput, rule: RuleRecord) -> float:
    """Higher = more relevant."""
    bag = _tokens(intent.intent) | _tokens(" ".join(intent.entities)) | _tokens(" ".join(intent.risk_areas))
    if not bag:
        return 0.0
    text = " ".join(
        [
            rule.title,
            rule.description,
            " ".join(rule.tags),
            " ".join(rule.applies_to),
            " ".join(rule.guidance),
        ]
    )
    rtoks = _tokens(text)
    if not rtoks:
        return 0.0
    inter = bag & rtoks
    base = len(inter) / max(len(bag), 1)
    sev_boost = {"critical": 0.35, "high": 0.25, "medium": 0.12, "low": 0.0}.get(rule.severity, 0)
    return base + sev_boost


def select_relevant_rules(
    intent: IntentOutput,
    org_rules: Iterable[RuleRecord],
    project_rules: Iterable[RuleRecord],
    *,
    max_rules: int = 25,
    min_score: float = 0.08,
) -> list[RuleRecord]:
    scored: list[tuple[float, RuleRecord]] = []
    for r in list(org_rules) + list(project_rules):
        s = score_rule(intent, r)
        if s >= min_score:
            scored.append((s, r))
    scored.sort(key=lambda x: -x[0])
    out: list[RuleRecord] = []
    seen: set[str] = set()
    for _, r in scored:
        if r.id in seen:
            continue
        seen.add(r.id)
        out.append(r)
        if len(out) >= max_rules:
            break
    if not out and (list(org_rules) or list(project_rules)):
        # fallback: top severity only
        all_r = list(org_rules) + list(project_rules)
        all_r.sort(
            key=lambda x: {"critical": 3, "high": 2, "medium": 1, "low": 0}.get(x.severity, 1),
            reverse=True,
        )
        return all_r[:max_rules]
    return out
