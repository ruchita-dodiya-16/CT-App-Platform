"""AutoFix SLA and concurrency configuration.

All values are loaded from environment variables so they can be tuned per
environment without code changes.  Import ``AutoFixSLAConfig`` and call
``AutoFixSLAConfig.from_env()`` to get a runtime-resolved instance.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except (ValueError, TypeError):
        return default


@dataclass(frozen=True)
class AutoFixSLAConfig:
    """Runtime-resolved SLA and concurrency knobs for AutoFix."""

    # Total internal deadline passed into the engine (seconds from task start).
    total_sla_seconds: int

    # Celery task-level limits applied to run_autofix_standalone.
    celery_soft_limit_seconds: int
    celery_hard_limit_seconds: int

    # Parallel finding processing (AUTOFIX_MAX_PARALLEL_FINDINGS is an alias).
    finding_concurrency: int

    # Simultaneous LLM calls across all parallel findings.
    llm_concurrency: int

    # Max time a finding may wait in the pool queue before a worker picks it up.
    # The per-finding processing budget starts at worker_started_at, not enqueue time.
    queue_wait_timeout_seconds: int

    # Per-finding processing budget (starts when a worker thread begins the finding).
    per_finding_timeout_seconds: int

    # Budget passed into the LLM repair loop / gateway deadline.
    llm_repair_loop_timeout_seconds: int

    # Repair loop cycle caps.
    max_patch_attempts: int
    max_simulation_attempts: int

    # Branch/commit/PR operations serialised per repo.
    apply_concurrency_per_repo: int

    @classmethod
    def from_env(cls) -> "AutoFixSLAConfig":
        # AUTOFIX_MAX_PARALLEL_FINDINGS is an alias for AUTOFIX_FINDING_CONCURRENCY.
        finding_concurrency_raw = (
            _int_env("AUTOFIX_MAX_PARALLEL_FINDINGS", 0)
            or _int_env("AUTOFIX_FINDING_CONCURRENCY", 5)
        )
        return cls(
            total_sla_seconds=_int_env("AUTOFIX_TOTAL_SLA_SECONDS", 540),
            celery_soft_limit_seconds=_int_env("AUTOFIX_CELERY_SOFT_LIMIT_SECONDS", 570),
            celery_hard_limit_seconds=_int_env("AUTOFIX_CELERY_HARD_LIMIT_SECONDS", 600),
            finding_concurrency=max(1, finding_concurrency_raw),
            llm_concurrency=max(1, _int_env("AUTOFIX_LLM_CONCURRENCY", 5)),
            queue_wait_timeout_seconds=max(60, _int_env("AUTOFIX_QUEUE_WAIT_TIMEOUT_SECONDS", 1800)),
            per_finding_timeout_seconds=max(30, _int_env("AUTOFIX_PER_FINDING_TIMEOUT_SECONDS", 300)),
            llm_repair_loop_timeout_seconds=max(30, _int_env("AUTOFIX_LLM_REPAIR_LOOP_TIMEOUT_SECONDS", 240)),
            max_patch_attempts=max(1, _int_env("AUTOFIX_MAX_PATCH_ATTEMPTS", 2)),
            max_simulation_attempts=max(1, _int_env("AUTOFIX_MAX_SIMULATION_ATTEMPTS", 2)),
            apply_concurrency_per_repo=max(1, _int_env("AUTOFIX_APPLY_CONCURRENCY_PER_REPO", 1)),
        )
