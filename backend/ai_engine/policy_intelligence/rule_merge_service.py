"""
Normalize, deduplicate, and merge rule dicts (Phase 2).
"""

from __future__ import annotations

import re
from typing import Any

from policy_intelligence.rules_schema import RuleRecord, validate_rule_dict


def _norm_key(title: str, description: str) -> str:
    t = re.sub(r"\s+", " ", (title or "").lower().strip())[:200]
    d = re.sub(r"\s+", " ", (description or "").lower().strip())[:400]
    return f"{t}::{d}"


def merge_and_deduplicate_rules(raw_rules: list[dict[str, Any]]) -> list[RuleRecord]:
    """
    Convert to RuleRecord, dedupe by semantic key (title + description prefix),
    merge source_refs and tags.
    """
    by_key: dict[str, RuleRecord] = {}
    for raw in raw_rules:
        try:
            r = validate_rule_dict(raw)
        except ValueError:
            continue
        key = _norm_key(r.title, r.description)
        if key not in by_key:
            by_key[key] = r
            continue
        existing = by_key[key]
        merged_refs = sorted(set(existing.source_refs + r.source_refs))
        merged_tags = sorted(set(existing.tags + r.tags))
        desc = existing.description if len(existing.description) >= len(r.description) else r.description
        by_key[key] = RuleRecord(
            id=existing.id,
            title=existing.title or r.title,
            description=desc,
            severity=_max_severity(existing.severity, r.severity),
            applies_to=sorted(set(existing.applies_to + r.applies_to)),
            patterns=sorted(set(existing.patterns + r.patterns)),
            anti_patterns=sorted(set(existing.anti_patterns + r.anti_patterns)),
            guidance=_merge_guidance(existing.guidance, r.guidance),
            tags=merged_tags,
            source_refs=merged_refs,
        )
    return list(by_key.values())


def _max_severity(a: str, b: str) -> str:
    order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    return a if order.get(a, 1) >= order.get(b, 1) else b


def _merge_guidance(a: list[str], b: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for g in a + b:
        g = g.strip()
        if not g or g.lower() in seen:
            continue
        seen.add(g.lower())
        out.append(g)
    return out[:50]


def merge_with_existing(
    new_rules: list[RuleRecord],
    existing: list[RuleRecord],
) -> list[RuleRecord]:
    """Merge new extraction into existing file records (by id then semantic key)."""
    combined = [r.to_dict() for r in existing] + [r.to_dict() for r in new_rules]
    return merge_and_deduplicate_rules(combined)
