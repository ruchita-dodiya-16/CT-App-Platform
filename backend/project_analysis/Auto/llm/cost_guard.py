"""Cost protection for AutoFix LLM patch/simulation calls."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class LLMCostGuard:
    """Track consecutive invalid_json failures and emit run-level warnings."""

    max_consecutive_invalid_json: int = 3
    consecutive_invalid_json: int = 0
    total_invalid_json: int = 0
    compact_repair_mode: bool = False
    stopped_due_to_cost_guard: bool = False
    warnings: list[str] = field(default_factory=list)

    def record_invalid_json(self, *, purpose: str = "") -> None:
        self.total_invalid_json += 1
        self.consecutive_invalid_json += 1
        if self.consecutive_invalid_json >= self.max_consecutive_invalid_json:
            self.compact_repair_mode = True
            msg = (
                f"AutoFix cost guard: {self.consecutive_invalid_json} consecutive "
                f"invalid_json responses ({purpose or 'llm'}). "
                "Switching to compact JSON repair mode."
            )
            if msg not in self.warnings:
                self.warnings.append(msg)

    def record_success(self) -> None:
        self.consecutive_invalid_json = 0

    def should_skip_full_retry(self) -> bool:
        return self.stopped_due_to_cost_guard

    def stop_run(self, reason: str = "excessive_invalid_json") -> None:
        self.stopped_due_to_cost_guard = True
        msg = f"AutoFix cost guard: stopping further LLM calls ({reason})."
        if msg not in self.warnings:
            self.warnings.append(msg)

    def to_metadata(self) -> dict[str, Any]:
        return {
            "invalid_json_count": self.total_invalid_json,
            "consecutive_invalid_json": self.consecutive_invalid_json,
            "compact_repair_mode": self.compact_repair_mode,
            "cost_guard_stopped": self.stopped_due_to_cost_guard,
            "cost_guard_warnings": list(self.warnings),
        }


# Module-level guard for a single engine run (reset per run).
_run_guard: LLMCostGuard | None = None


def get_run_cost_guard() -> LLMCostGuard:
    global _run_guard
    if _run_guard is None:
        _run_guard = LLMCostGuard()
    return _run_guard


def reset_run_cost_guard() -> LLMCostGuard:
    global _run_guard
    _run_guard = LLMCostGuard()
    return _run_guard
