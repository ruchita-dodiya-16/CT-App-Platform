"""Typed orchestration policy loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


class OrchestrationConfigError(ValueError):
    """Raised when orchestration env configuration is invalid."""

    pass


def _parse_positive_int(name: str, raw: str, default: int) -> int:
    if raw == "":
        return default
    try:
        v = int(raw.strip())
    except ValueError as exc:
        raise OrchestrationConfigError(f"Invalid integer for {name}: {raw!r} (must be a non-negative integer)") from exc
    if v < 0:
        raise OrchestrationConfigError(f"{name} must be non-negative, got {v}")
    return v


def _parse_float(name: str, raw: str, default: float) -> float:
    if raw == "":
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise OrchestrationConfigError(f"Invalid float for {name}: {raw!r}") from exc


def _parse_bool(raw: str, default: bool) -> bool:
    if raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class OrchestrationPolicy:
    max_concurrent_findings: int
    max_prs_per_minute: int
    max_llm_cost_usd: float
    enable_context_evidence: bool
    enable_watchdog: bool
    fail_fast: bool

    @classmethod
    def from_env(cls) -> OrchestrationPolicy:
        max_conc = _parse_positive_int(
            "AUTOFIX_MAX_CONCURRENT",
            os.getenv("AUTOFIX_MAX_CONCURRENT", ""),
            4,
        )
        if max_conc == 0:
            raise OrchestrationConfigError("AUTOFIX_MAX_CONCURRENT must be at least 1 (use 1 for sequential mode)")
        max_pr = _parse_positive_int(
            "AUTOFIX_MAX_PRS_PER_MINUTE",
            os.getenv("AUTOFIX_MAX_PRS_PER_MINUTE", ""),
            10,
        )
        max_llm = _parse_float(
            "AUTOFIX_MAX_LLM_COST_USD",
            os.getenv("AUTOFIX_MAX_LLM_COST_USD", ""),
            0.0,
        )
        if max_llm < 0:
            raise OrchestrationConfigError("AUTOFIX_MAX_LLM_COST_USD must be non-negative")
        return cls(
            max_concurrent_findings=max_conc,
            max_prs_per_minute=max_pr,
            max_llm_cost_usd=max_llm,
            enable_context_evidence=_parse_bool(os.getenv("AUTOFIX_ENABLE_EVIDENCE", ""), False),
            enable_watchdog=_parse_bool(os.getenv("AUTOFIX_ENABLE_WATCHDOG", ""), False),
            fail_fast=_parse_bool(os.getenv("AUTOFIX_FAIL_FAST", ""), False),
        )
