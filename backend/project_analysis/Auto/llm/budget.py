"""Budget tracking and enforcement for LLM calls.

Budget checks happen BEFORE and AFTER each gateway call.
If usage metadata is unavailable, tokens are estimated conservatively.
A budget-exceeded condition returns safe failures, not exceptions.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from project_analysis.Auto.llm.contracts import LLMUsage

logger = logging.getLogger(__name__)

# Conservative token estimation: 4 chars per token (lower than real average to be safe)
_CHARS_PER_TOKEN = 4
# Rough cost model for estimation when provider does not return usage
_ESTIMATED_COST_PER_1K_TOKENS = 0.003


@dataclass
class BudgetTracker:
    """Tracks accumulated LLM usage and enforces per-run budgets.

    Tests can inject exact usage; production accumulates from provider responses.
    """

    max_tokens: int
    max_cost_usd: float
    max_candidates: int
    max_repair_rounds: int

    _prompt_tokens: int = field(default=0, init=False)
    _completion_tokens: int = field(default=0, init=False)
    _total_tokens: int = field(default=0, init=False)
    _estimated_cost_usd: float = field(default=0.0, init=False)
    _candidates_generated: int = field(default=0, init=False)
    _repair_rounds_used: int = field(default=0, init=False)
    _budget_exceeded: bool = field(default=False, init=False)
    _exceeded_reason: str = field(default="", init=False)

    # --- Checks (before calls) ---

    def can_generate(self) -> tuple[bool, str]:
        """Return (True, "") if generation is allowed, else (False, reason)."""
        if self._budget_exceeded:
            return False, self._exceeded_reason
        if self._candidates_generated >= self.max_candidates:
            return False, f"max_candidates_reached ({self.max_candidates})"
        if self._total_tokens >= self.max_tokens:
            self._mark_exceeded(f"token_budget_exceeded ({self._total_tokens}/{self.max_tokens})")
            return False, self._exceeded_reason
        if self._estimated_cost_usd >= self.max_cost_usd:
            self._mark_exceeded(f"cost_budget_exceeded (${self._estimated_cost_usd:.4f}/${self.max_cost_usd:.4f})")
            return False, self._exceeded_reason
        return True, ""

    def can_repair(self) -> tuple[bool, str]:
        """Return (True, "") if a repair round is allowed, else (False, reason)."""
        if self._budget_exceeded:
            return False, self._exceeded_reason
        if self._repair_rounds_used >= self.max_repair_rounds:
            return False, f"max_repair_rounds_reached ({self.max_repair_rounds})"
        if self._total_tokens >= self.max_tokens:
            self._mark_exceeded(f"token_budget_exceeded ({self._total_tokens}/{self.max_tokens})")
            return False, self._exceeded_reason
        if self._estimated_cost_usd >= self.max_cost_usd:
            self._mark_exceeded(f"cost_budget_exceeded (${self._estimated_cost_usd:.4f}/${self.max_cost_usd:.4f})")
            return False, self._exceeded_reason
        return True, ""

    # --- Accumulation (after calls) ---

    def record_usage(self, usage: LLMUsage, *, is_repair: bool = False) -> None:
        """Accumulate token and cost usage from a completed gateway call."""
        if usage.total_tokens > 0:
            self._prompt_tokens += usage.prompt_tokens
            self._completion_tokens += usage.completion_tokens
            self._total_tokens += usage.total_tokens
        else:
            # Provider returned no usage — estimate conservatively
            estimated = max(usage.prompt_tokens + usage.completion_tokens, 0)
            self._total_tokens += estimated

        if usage.estimated_cost_usd > 0.0:
            self._estimated_cost_usd += usage.estimated_cost_usd
        else:
            # Estimate cost from tokens
            self._estimated_cost_usd += (self._total_tokens / 1000.0) * _ESTIMATED_COST_PER_1K_TOKENS

        if is_repair:
            self._repair_rounds_used += 1
        else:
            self._candidates_generated += 1

        # Check limits after accumulation
        if self._total_tokens >= self.max_tokens:
            self._mark_exceeded(f"token_budget_exceeded ({self._total_tokens}/{self.max_tokens})")
        elif self._estimated_cost_usd >= self.max_cost_usd:
            self._mark_exceeded(f"cost_budget_exceeded (${self._estimated_cost_usd:.4f}/${self.max_cost_usd:.4f})")

    def estimate_prompt_tokens(self, prompt_text: str) -> int:
        """Conservative token estimate from raw prompt text."""
        return max(1, len(prompt_text) // _CHARS_PER_TOKEN)

    def reserve_estimated(self, prompt_text: str) -> bool:
        """Pre-reserve estimated tokens for an upcoming call.

        Returns False and marks budget exceeded if the call would overflow.
        """
        estimated = self.estimate_prompt_tokens(prompt_text)
        if self._total_tokens + estimated > self.max_tokens:
            self._mark_exceeded(f"token_budget_would_exceed ({self._total_tokens}+{estimated}>{self.max_tokens})")
            return False
        return True

    # --- State accessors ---

    @property
    def exceeded(self) -> bool:
        return self._budget_exceeded

    @property
    def exceeded_reason(self) -> str:
        return self._exceeded_reason

    @property
    def total_tokens(self) -> int:
        return self._total_tokens

    @property
    def estimated_cost_usd(self) -> float:
        return self._estimated_cost_usd

    @property
    def candidates_generated(self) -> int:
        return self._candidates_generated

    @property
    def repair_rounds_used(self) -> int:
        return self._repair_rounds_used

    def to_dict(self) -> dict:
        return {
            "max_tokens": self.max_tokens,
            "max_cost_usd": self.max_cost_usd,
            "max_candidates": self.max_candidates,
            "max_repair_rounds": self.max_repair_rounds,
            "total_tokens": self._total_tokens,
            "estimated_cost_usd": self._estimated_cost_usd,
            "candidates_generated": self._candidates_generated,
            "repair_rounds_used": self._repair_rounds_used,
            "budget_exceeded": self._budget_exceeded,
            "exceeded_reason": self._exceeded_reason,
        }

    def _mark_exceeded(self, reason: str) -> None:
        if not self._budget_exceeded:
            self._budget_exceeded = True
            self._exceeded_reason = reason
            logger.warning("LLM budget exceeded: %s", reason)
