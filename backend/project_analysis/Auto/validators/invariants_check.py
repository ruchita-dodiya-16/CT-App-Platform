"""Invariant checks: patch does not break safety-related structure or remove too much."""

from __future__ import annotations

import re
from typing import Any

_INSECURE_ADDS = re.compile(
    r"(debug\s*=\s*True|ssl\s*=\s*False|verify\s*=\s*False|"
    r"or\s+True\s*#?\s*insecure|return\s+True\s*#?\s*auth)",
    re.I,
)


def run_invariant_validation(
    original_code: str,
    modified_code: str,
    diff: str,
    finding: dict[str, Any],
) -> str:
    if _insecure_fallback_added(diff):
        return "fail"
    if not _required_symbols_preserved(original_code, modified_code, finding):
        return "fail"
    if _excessive_deletion(original_code, modified_code, diff):
        return "fail"
    return "pass"


def _insecure_fallback_added(diff: str) -> bool:
    for line in diff.splitlines():
        if line.startswith("+") and _INSECURE_ADDS.search(line[1:]):
            return True
    return False


def _required_symbols_preserved(original_code: str, modified_code: str, finding: dict[str, Any]) -> bool:
    required = finding.get("required_symbols") or []
    if not isinstance(required, list):
        return True
    for sym in required:
        name = str(sym).strip()
        if not name:
            continue
        if name in original_code and name not in modified_code:
            return False
    return True


def _excessive_deletion(original_code: str, modified_code: str, diff: str) -> bool:
    orig_lines = max(1, len(original_code.splitlines()))
    removed = sum(1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---"))
    if removed > 0 and removed / orig_lines > 0.55:
        added = sum(1 for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++"))
        if added / orig_lines < 0.05:
            return True
    return False
