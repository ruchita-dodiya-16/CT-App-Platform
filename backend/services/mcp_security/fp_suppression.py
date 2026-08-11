from __future__ import annotations

import re
from typing import TypedDict

from services.mcp_security.knowledge.loader import get_fp_rules


class Candidate(TypedDict):
    category: str
    where: str
    rationale_short: str
    evidence_lines: list[int]
    pre_scan_signals: dict


def suppress(
    *,
    candidates: list[Candidate],
    decisions_mask: set[tuple[str, str]],
    repo_signals: dict,
) -> list[Candidate]:
    rules = get_fp_rules()
    kept: list[Candidate] = []
    for candidate in candidates:
        if (candidate["where"], candidate["category"]) in decisions_mask:
            continue
        drop = False
        for rule in rules:
            if not re.match(rule.when.get("category", ".*"), candidate["category"]):
                continue
            matched = True
            for key, pattern in (rule.when.get("signals") or {}).items():
                value = candidate["pre_scan_signals"].get(key, repo_signals.get(key))
                if not re.match(pattern, str(value).lower()):
                    matched = False
                    break
            if matched and rule.drop:
                drop = True
                break
        if not drop:
            kept.append(candidate)
    return kept
