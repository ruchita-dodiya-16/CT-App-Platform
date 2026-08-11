"""Budget guards for PR rate and LLM cost (placeholder). Sync-safe for AutoFixEngine."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque

from project_analysis.Auto.orchestration.config import OrchestrationPolicy
from project_analysis.Auto.orchestration.models import BudgetDecision


class BudgetManager:
    """Tracks PRs per minute and LLM cost placeholder (thread-safe)."""

    def __init__(self, policy: OrchestrationPolicy) -> None:
        self._policy = policy
        self._lock = threading.Lock()
        self._pr_timestamps: Deque[float] = deque()
        self._llm_cost_accumulator = 0.0

    def check_pr_budget_sync(self) -> BudgetDecision:
        if self._policy.max_prs_per_minute == 0:
            return BudgetDecision(
                budget_type="pr_per_minute",
                allowed=False,
                remaining=0,
                reason="max_prs_per_minute is zero (PR creation blocked by policy)",
            )
        with self._lock:
            now = time.monotonic()
            window_start = now - 60.0
            while self._pr_timestamps and self._pr_timestamps[0] < window_start:
                self._pr_timestamps.popleft()
            count = len(self._pr_timestamps)
            remaining = max(0, self._policy.max_prs_per_minute - count)
            if count >= self._policy.max_prs_per_minute:
                return BudgetDecision(
                    budget_type="pr_per_minute",
                    allowed=False,
                    remaining=0,
                    reason="PR rate limit exceeded for current 60s window",
                )
            return BudgetDecision(
                budget_type="pr_per_minute",
                allowed=True,
                remaining=remaining,
                reason="",
            )

    def record_pr_created_sync(self) -> None:
        with self._lock:
            self._pr_timestamps.append(time.monotonic())

    def check_llm_budget_sync(self) -> BudgetDecision:
        with self._lock:
            limit = self._policy.max_llm_cost_usd
            if limit <= 0:
                return BudgetDecision(
                    budget_type="llm_cost_usd",
                    allowed=True,
                    remaining=None,
                    reason="llm_cost_budget_unlimited_placeholder",
                )
            remaining = limit - self._llm_cost_accumulator
            if remaining <= 0:
                return BudgetDecision(
                    budget_type="llm_cost_usd",
                    allowed=False,
                    remaining=0.0,
                    reason="LLM cost budget exceeded (placeholder accounting)",
                )
            return BudgetDecision(
                budget_type="llm_cost_usd",
                allowed=True,
                remaining=remaining,
                reason="",
            )

    def record_llm_cost_sync(self, amount: float) -> None:
        with self._lock:
            self._llm_cost_accumulator += max(0.0, amount)
