"""Env-based configuration for the AutoFix validator sandbox and probe subsystem.

Env vars:
    AUTOFIX_SANDBOX_RUNNER
        Which sandbox runner to use.  Default: ``noop``.
        Allowed values: ``noop``, ``local``, ``dagger_stub``, ``firecracker_stub``.
        ``noop``  — CI-safe, deterministic, no subprocess execution.
        ``local`` — subprocess execution on the host machine; opt-in only.
        ``dagger_stub`` / ``firecracker_stub`` — placeholder stubs for staging config.

    AUTOFIX_VALIDATOR_PROBES
        Comma-separated list of exploit-replay probe names to run.  Default: ``noop``.
        Allowed values: ``noop``, ``trufflehog``, ``zap``.
        Unknown names raise a ``ValueError`` at config-parse time (fail-fast).

    AUTOFIX_EXPLOIT_REPLAY_ENABLED
        Enable the exploit-replay sub-pipeline.  Default: ``1`` (enabled).
        Set to ``0`` to skip all exploit-replay checks (regex and probes).

    AUTOFIX_EXPLOIT_REPLAY_TIMEOUT_SECONDS
        Per-command timeout in seconds for sandbox execution.  Default: ``30``.

    AUTOFIX_VALIDATOR_FAIL_ON_PROBE_ERROR
        When ``0`` (default): probe execution errors become structured warnings
        that are recorded in ``ValidationResults.validator_warnings`` but do NOT
        fail the exploit-replay gate.
        When ``1``: any probe error (status=``error``) also fails exploit replay
        (fail-closed behaviour, suitable for high-assurance staging environments).
"""

from __future__ import annotations

import os

VALID_SANDBOX_RUNNERS: frozenset[str] = frozenset({"noop", "local", "dagger_stub", "firecracker_stub"})
VALID_PROBE_NAMES: frozenset[str] = frozenset({"noop", "trufflehog", "zap"})


def get_sandbox_runner_name() -> str:
    """Return the configured sandbox runner name (validated)."""
    val = os.getenv("AUTOFIX_SANDBOX_RUNNER", "noop").strip().lower()
    if val not in VALID_SANDBOX_RUNNERS:
        raise ValueError(f"Unknown AUTOFIX_SANDBOX_RUNNER={val!r}. Allowed: {sorted(VALID_SANDBOX_RUNNERS)}")
    return val


def get_probe_names() -> list[str]:
    """Return the list of configured probe names (validated, fail-fast on unknown)."""
    raw = os.getenv("AUTOFIX_VALIDATOR_PROBES", "noop").strip()
    if not raw:
        return ["noop"]
    names = [n.strip().lower() for n in raw.split(",") if n.strip()]
    if not names:
        return ["noop"]
    unknown = [n for n in names if n not in VALID_PROBE_NAMES]
    if unknown:
        raise ValueError(
            f"Unknown probe name(s) in AUTOFIX_VALIDATOR_PROBES: {unknown}. Allowed: {sorted(VALID_PROBE_NAMES)}"
        )
    return names


def exploit_replay_enabled() -> bool:
    """Return True when the exploit-replay sub-pipeline is enabled (default: True)."""
    return os.getenv("AUTOFIX_EXPLOIT_REPLAY_ENABLED", "1").strip().lower() in {"1", "true", "yes"}


def exploit_replay_timeout_seconds() -> int:
    """Return the per-sandbox-command timeout in seconds (default: 30)."""
    try:
        return int(os.getenv("AUTOFIX_EXPLOIT_REPLAY_TIMEOUT_SECONDS", "30"))
    except ValueError:
        return 30


def fail_on_probe_error() -> bool:
    """Return True when probe execution errors should fail exploit replay (default: False)."""
    return os.getenv("AUTOFIX_VALIDATOR_FAIL_ON_PROBE_ERROR", "0").strip().lower() in {"1", "true", "yes"}
