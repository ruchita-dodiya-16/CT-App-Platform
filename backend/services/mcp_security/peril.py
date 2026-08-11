from __future__ import annotations

import os
from typing import Literal, TypedDict

from services.mcp_security.knowledge.loader import get_peril_config


class PerilDelta(TypedDict, total=False):
    P: int
    E: int
    R: int
    I: int  # noqa: E741
    L: int


class PerilScoreOut(TypedDict):
    P: int
    E: int
    R: int
    I: int  # noqa: E741
    L: int
    total: int


Verdict = Literal["block", "warn", "drop"]
_CONFIG = get_peril_config()
_BLOCK_THRESHOLD = int(os.getenv("MCP_SECURITY_PERIL_BLOCK_THRESHOLD", str(_CONFIG.thresholds["block"])))
_WARN_THRESHOLD = int(os.getenv("MCP_SECURITY_PERIL_WARN_THRESHOLD", str(_CONFIG.thresholds["warn"])))


def score(
    *,
    category: str,
    pre_scan_signals: dict,
    repo_signals: dict,
    is_production_critical: bool,
) -> PerilScoreOut:
    base = _CONFIG.category_modifiers.get(category, {"P": 1, "E": 1, "R": 1, "I": 1, "L": 1})
    boost = _CONFIG.context_boosts["production_critical"] if is_production_critical else {}
    values = {dim: max(0, min(3, int(base.get(dim, 1)) + int(boost.get(dim, 0)))) for dim in ("P", "E", "R", "I", "L")}
    total = values["P"] + values["E"] + values["R"] + values["I"] + values["L"]
    return {
        "P": values["P"],
        "E": values["E"],
        "R": values["R"],
        "I": values["I"],
        "L": values["L"],
        "total": total,
    }


def verdict_from_total(total: int) -> Verdict:
    if total >= _BLOCK_THRESHOLD:
        return "block"
    if total >= _WARN_THRESHOLD:
        return "warn"
    return "drop"
