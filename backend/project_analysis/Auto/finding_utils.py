"""Helpers for normalizing finding.location fields."""

from __future__ import annotations

import re
from typing import Any


def parse_lines_range(lines_value: Any) -> tuple[int, int] | None:
    """Parse lines from threat-model location: 'start-end', or {start,end}."""
    if lines_value is None:
        return None
    if isinstance(lines_value, dict):
        raw_start = lines_value.get("start")
        raw_end = lines_value.get("end", raw_start)
        try:
            start_i = int(raw_start)
            end_i = int(raw_end)
        except (TypeError, ValueError):
            return None
        if start_i < 1 or end_i < 1:
            return None
        return (start_i, max(start_i, end_i))
    text = str(lines_value).strip()
    match = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", text)
    if match:
        a = int(match.group(1))
        b = int(match.group(2))
        lo, hi = min(a, b), max(a, b)
        if lo < 1:
            return None
        return (lo, hi)
    match_single = re.match(r"^\s*(\d+)\s*$", text)
    if match_single:
        n = int(match_single.group(1))
        if n < 1:
            return None
        return (n, n)
    return None


def primary_location_lines(finding: dict[str, Any]) -> tuple[int, int] | None:
    locations = finding.get("locations") or []
    if not locations:
        return None
    return parse_lines_range(locations[0].get("lines"))
