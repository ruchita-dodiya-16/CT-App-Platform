"""
File-aware rule matching — filters rules by ``applies_to`` glob patterns.

Extends Phase 1's keyword-based ``rule_selector`` with file-path matching
so guidance and validation target rules relevant to the actual files being
edited, not just the intent keywords.
"""

from __future__ import annotations

import fnmatch
import logging
from typing import Iterable

from policy_intelligence.rules_schema import RuleRecord

logger = logging.getLogger(__name__)


def filter_rules_by_files(
    rules: Iterable[RuleRecord],
    file_paths: list[str],
) -> list[RuleRecord]:
    """Return rules whose ``applies_to`` patterns match at least one file path.

    Rules with empty ``applies_to`` are always included (they apply globally).
    Matching uses ``fnmatch`` (e.g. ``*.py``, ``src/**/*.ts``).
    """
    if not file_paths:
        return list(rules)

    out: list[RuleRecord] = []
    for rule in rules:
        if not rule.applies_to:
            out.append(rule)
            continue
        if _any_pattern_matches(rule.applies_to, file_paths):
            out.append(rule)
    return out


def _any_pattern_matches(patterns: list[str], paths: list[str]) -> bool:
    for pattern in patterns:
        pat = pattern.strip()
        if not pat:
            continue
        for path in paths:
            normalized = path.replace("\\", "/")
            basename = normalized.rsplit("/", 1)[-1] if "/" in normalized else normalized
            if fnmatch.fnmatch(basename, pat) or fnmatch.fnmatch(normalized, pat):
                return True
    return False
