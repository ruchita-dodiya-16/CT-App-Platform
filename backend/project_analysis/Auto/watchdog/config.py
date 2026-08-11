"""Watchdog configuration loaded from environment variables (D1-T4)."""

from __future__ import annotations

import os

from project_analysis.Auto.watchdog.models import WatchdogPolicy


class WatchdogConfigError(ValueError):
    """Raised when watchdog environment configuration is invalid."""


def _parse_positive_int(name: str, raw: str, default: int) -> int:
    if raw == "":
        return default
    try:
        v = int(raw.strip())
    except ValueError as exc:
        raise WatchdogConfigError(f"Invalid integer for {name}: {raw!r}") from exc
    if v <= 0:
        raise WatchdogConfigError(f"{name} must be positive, got {v}")
    return v


def _parse_bool(raw: str, default: bool) -> bool:
    if raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_csv(raw: str, default: tuple[str, ...]) -> tuple[str, ...]:
    if raw == "":
        return default
    return tuple(s.strip() for s in raw.split(",") if s.strip())


def watchdog_policy_from_env() -> WatchdogPolicy:
    """Build a ``WatchdogPolicy`` from ``AUTOFIX_WATCHDOG_*`` env vars."""
    policy = WatchdogPolicy(
        window_seconds=_parse_positive_int(
            "AUTOFIX_WATCHDOG_WINDOW_SECONDS",
            os.getenv("AUTOFIX_WATCHDOG_WINDOW_SECONDS", ""),
            300,
        ),
        poll_interval_seconds=_parse_positive_int(
            "AUTOFIX_WATCHDOG_POLL_INTERVAL",
            os.getenv("AUTOFIX_WATCHDOG_POLL_INTERVAL", ""),
            30,
        ),
        revert_on_first_red=_parse_bool(
            os.getenv("AUTOFIX_WATCHDOG_REVERT_ON_RED", ""),
            True,
        ),
        required_monitors=_parse_csv(
            os.getenv("AUTOFIX_WATCHDOG_REQUIRED_MONITORS", ""),
            ("ci_status",),
        ),
        optional_monitors=_parse_csv(
            os.getenv("AUTOFIX_WATCHDOG_OPTIONAL_MONITORS", ""),
            ("static_recheck",),
        ),
        dry_run=_parse_bool(
            os.getenv("AUTOFIX_WATCHDOG_DRY_RUN", ""),
            True,
        ),
    )
    policy.validate()
    return policy
