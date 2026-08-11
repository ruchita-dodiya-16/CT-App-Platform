"""Unified typed configuration surface for the AutoFix subsystem.

Wraps all D1 env vars into a single frozen dataclass. Does NOT replace
existing config loading -- each T1-T4 module still reads its own env vars.
This is a read-only overlay for ops, health, and documentation.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


class AutoFixOpsConfigError(ValueError):
    """Raised when the overall AutoFix configuration is invalid or unsafe."""


@dataclass(frozen=True)
class AutoFixOpsConfig:
    """Unified read-only view of all AutoFix env vars."""

    # Engine
    dry_run: bool = False
    allowed_patterns: tuple[str, ...] | None = None
    enable_watchdog: bool = False

    # T2 orchestration (read via OrchestrationPolicy.from_env())
    max_concurrent: int = 4
    max_prs_per_minute: int = 10
    max_llm_cost_usd: float = 0.0
    enable_evidence: bool = False
    fail_fast: bool = False

    # T3 GitHub client
    github_api_base: str = "https://api.github.com"
    github_timeout_seconds: float = 10.0
    github_max_retries: int = 3

    # T4 watchdog
    watchdog_window_seconds: int = 300
    watchdog_poll_interval: int = 30
    watchdog_revert_on_red: bool = True
    watchdog_dry_run: bool = True
    watchdog_required_monitors: tuple[str, ...] = ("ci_status",)
    watchdog_optional_monitors: tuple[str, ...] = ("static_recheck",)

    def to_dict(self) -> dict[str, Any]:
        """Serializable dict with no secrets."""
        return {
            "dry_run": self.dry_run,
            "allowed_patterns": list(self.allowed_patterns) if self.allowed_patterns else None,
            "enable_watchdog": self.enable_watchdog,
            "max_concurrent": self.max_concurrent,
            "max_prs_per_minute": self.max_prs_per_minute,
            "max_llm_cost_usd": self.max_llm_cost_usd,
            "enable_evidence": self.enable_evidence,
            "fail_fast": self.fail_fast,
            "github_api_base": self.github_api_base,
            "github_timeout_seconds": self.github_timeout_seconds,
            "github_max_retries": self.github_max_retries,
            "watchdog_window_seconds": self.watchdog_window_seconds,
            "watchdog_poll_interval": self.watchdog_poll_interval,
            "watchdog_revert_on_red": self.watchdog_revert_on_red,
            "watchdog_dry_run": self.watchdog_dry_run,
            "watchdog_required_monitors": list(self.watchdog_required_monitors),
            "watchdog_optional_monitors": list(self.watchdog_optional_monitors),
        }


def _bool(raw: str, default: bool) -> bool:
    if not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _positive_int(name: str, raw: str, default: int) -> int:
    if not raw.strip():
        return default
    try:
        v = int(raw.strip())
    except ValueError as exc:
        raise AutoFixOpsConfigError(f"Invalid integer for {name}: {raw!r}") from exc
    if v < 0:
        raise AutoFixOpsConfigError(f"{name} must not be negative, got {v}")
    return v


def _positive_float(name: str, raw: str, default: float) -> float:
    if not raw.strip():
        return default
    try:
        v = float(raw.strip())
    except ValueError as exc:
        raise AutoFixOpsConfigError(f"Invalid float for {name}: {raw!r}") from exc
    if v < 0:
        raise AutoFixOpsConfigError(f"{name} must not be negative, got {v}")
    return v


def _csv_or_none(raw: str) -> tuple[str, ...] | None:
    if not raw.strip():
        return None
    return tuple(s.strip().lower() for s in raw.split(",") if s.strip())


def _csv(raw: str, default: tuple[str, ...]) -> tuple[str, ...]:
    if not raw.strip():
        return default
    return tuple(s.strip() for s in raw.split(",") if s.strip())


def load_autofix_ops_config() -> AutoFixOpsConfig:
    """Load the unified config from environment variables."""
    return AutoFixOpsConfig(
        dry_run=_bool(os.getenv("AUTOFIX_DRY_RUN", ""), False),
        allowed_patterns=_csv_or_none(os.getenv("AUTOFIX_ALLOWED_PATTERNS", "")),
        enable_watchdog=_bool(os.getenv("AUTOFIX_ENABLE_WATCHDOG", ""), False),
        max_concurrent=_positive_int("AUTOFIX_MAX_CONCURRENT", os.getenv("AUTOFIX_MAX_CONCURRENT", ""), 4),
        max_prs_per_minute=_positive_int("AUTOFIX_MAX_PRS_PER_MINUTE", os.getenv("AUTOFIX_MAX_PRS_PER_MINUTE", ""), 10),
        max_llm_cost_usd=_positive_float("AUTOFIX_MAX_LLM_COST_USD", os.getenv("AUTOFIX_MAX_LLM_COST_USD", ""), 0.0),
        enable_evidence=_bool(os.getenv("AUTOFIX_ENABLE_EVIDENCE", ""), False),
        fail_fast=_bool(os.getenv("AUTOFIX_FAIL_FAST", ""), False),
        github_api_base=os.getenv("GITHUB_API_BASE_URL", "https://api.github.com").strip() or "https://api.github.com",
        github_timeout_seconds=_positive_float("GITHUB_TIMEOUT", os.getenv("GITHUB_TIMEOUT", ""), 10.0),
        github_max_retries=_positive_int("GITHUB_MAX_RETRIES", os.getenv("GITHUB_MAX_RETRIES", ""), 3),
        watchdog_window_seconds=_positive_int(
            "AUTOFIX_WATCHDOG_WINDOW_SECONDS", os.getenv("AUTOFIX_WATCHDOG_WINDOW_SECONDS", ""), 300
        ),
        watchdog_poll_interval=_positive_int(
            "AUTOFIX_WATCHDOG_POLL_INTERVAL", os.getenv("AUTOFIX_WATCHDOG_POLL_INTERVAL", ""), 30
        ),
        watchdog_revert_on_red=_bool(os.getenv("AUTOFIX_WATCHDOG_REVERT_ON_RED", ""), True),
        watchdog_dry_run=_bool(os.getenv("AUTOFIX_WATCHDOG_DRY_RUN", ""), True),
        watchdog_required_monitors=_csv(os.getenv("AUTOFIX_WATCHDOG_REQUIRED_MONITORS", ""), ("ci_status",)),
        watchdog_optional_monitors=_csv(os.getenv("AUTOFIX_WATCHDOG_OPTIONAL_MONITORS", ""), ("static_recheck",)),
    )


def validate_autofix_config(config: AutoFixOpsConfig | None = None) -> list[str]:
    """Return a list of warnings for potentially unsafe configurations.

    Empty list means the configuration looks safe.
    """
    cfg = config or load_autofix_ops_config()
    warnings: list[str] = []

    if not cfg.dry_run and cfg.enable_watchdog and not cfg.watchdog_dry_run:
        warnings.append(
            "Watchdog is enabled with live revert (watchdog_dry_run=False). PRs will be auto-closed on red signals."
        )

    if cfg.max_prs_per_minute == 0:
        warnings.append("max_prs_per_minute is 0: no PRs can be created via orchestration.")

    if cfg.enable_watchdog and cfg.watchdog_window_seconds < 60:
        warnings.append(f"Watchdog window is very short ({cfg.watchdog_window_seconds}s). CI may not complete in time.")

    return warnings
