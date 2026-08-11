"""
Config-driven stage budget for the Architecture agent (Stage 2).

This module is the single source of truth for all Architecture stage timing.
Pipeline stages, LangGraph runtime, and llm_router all derive their limits
from here so that no hidden inner timeout can silently kill the agent before
the outer stage deadline.

Env vars (all optional; safe production defaults apply when unset):

    PROJECT_ANALYSIS_ARCHITECTURE_TIMEOUT_SECONDS      fast-mode total budget  (default 600s / 10 min)
    PROJECT_ANALYSIS_ARCHITECTURE_FULL_TIMEOUT_SECONDS full-mode total budget  (default 900s / 15 min)
    PROJECT_ANALYSIS_ARCHITECTURE_MAX_STEPS            max LLM turns           (default 25)
    PROJECT_ANALYSIS_ARCHITECTURE_IDLE_TIMEOUT_SECONDS idle / no-progress cap  (default 120s)
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

_DEFAULT_FAST_SECONDS: float = 600.0    # 10 min — enough for multi-turn code read + diagram save
_DEFAULT_FULL_SECONDS: float = 900.0    # 15 min
_DEFAULT_MAX_STEPS: int = 25            # LLM turns; prevents infinite loops
_DEFAULT_IDLE_SECONDS: float = 120.0    # stop if no tool / text progress for 2 min

# Minimum sensible budget (guard against accidental near-zero config)
_MIN_TOTAL_SECONDS: float = 60.0
_MIN_MAX_STEPS: int = 5
_MIN_IDLE_SECONDS: float = 30.0


def _env_float(var: str, default: float, minimum: float) -> float:
    raw = os.getenv(var, "").strip()
    if raw:
        try:
            v = float(raw)
            if v >= minimum:
                return v
        except ValueError:
            pass
    return default


def _env_int(var: str, default: int, minimum: int) -> int:
    raw = os.getenv(var, "").strip()
    if raw:
        try:
            v = int(raw)
            if v >= minimum:
                return v
        except ValueError:
            pass
    return default


# ---------------------------------------------------------------------------
# Budget dataclass
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArchitectureStageBudget:
    """Immutable budget parameters for one Architecture stage run."""

    total_seconds: float
    max_steps: int
    idle_timeout_seconds: float
    fast_mode: bool

    def per_call_timeout(self, remaining: float, alias_default: float) -> float:
        """Compute a per-LLM-call timeout that fits within the remaining budget.

        Returns at least 15 s so a near-depleted budget does not cause an
        immediate single-token failure, but never more than alias_default.
        """
        capped = min(remaining * 0.9, alias_default)  # leave 10% headroom
        return max(15.0, capped)

    def retries_allowed(self, remaining: float, timeout_s: float, configured_retries: int) -> int:
        """Return how many retries are feasible within the remaining budget.

        One full attempt costs timeout_s; each retry adds exponential backoff
        (2s, 4s, …). We skip any retry that would leave negative budget.
        """
        allowed = 0
        cost = timeout_s
        backoff = 2.0
        for _ in range(configured_retries):
            cost += backoff + timeout_s
            backoff *= 2.0
            if cost <= remaining:
                allowed += 1
            else:
                break
        return allowed

    @property
    def hard_cap_seconds(self) -> float:
        """Total seconds that the stage can ever run (outer asyncio.wait_for)."""
        return self.total_seconds

    def __str__(self) -> str:
        mode = "fast" if self.fast_mode else "full"
        return (
            f"ArchitectureStageBudget({mode}, total={self.total_seconds:.0f}s, "
            f"max_steps={self.max_steps}, idle={self.idle_timeout_seconds:.0f}s)"
        )


# ---------------------------------------------------------------------------
# Public loader
# ---------------------------------------------------------------------------


def load_architecture_budget(fast_mode: bool) -> ArchitectureStageBudget:
    """Load budget from env, with safe production defaults."""
    if fast_mode:
        total = _env_float(
            "PROJECT_ANALYSIS_ARCHITECTURE_TIMEOUT_SECONDS",
            _DEFAULT_FAST_SECONDS,
            _MIN_TOTAL_SECONDS,
        )
    else:
        total = _env_float(
            "PROJECT_ANALYSIS_ARCHITECTURE_FULL_TIMEOUT_SECONDS",
            _DEFAULT_FULL_SECONDS,
            _MIN_TOTAL_SECONDS,
        )
    max_steps = _env_int(
        "PROJECT_ANALYSIS_ARCHITECTURE_MAX_STEPS",
        _DEFAULT_MAX_STEPS,
        _MIN_MAX_STEPS,
    )
    idle = _env_float(
        "PROJECT_ANALYSIS_ARCHITECTURE_IDLE_TIMEOUT_SECONDS",
        _DEFAULT_IDLE_SECONDS,
        _MIN_IDLE_SECONDS,
    )
    # Idle timeout must not exceed total budget
    idle = min(idle, math.floor(total * 0.4))
    idle = max(idle, _MIN_IDLE_SECONDS)
    return ArchitectureStageBudget(
        total_seconds=total,
        max_steps=max_steps,
        idle_timeout_seconds=idle,
        fast_mode=fast_mode,
    )
