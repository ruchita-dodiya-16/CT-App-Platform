"""
Stage time/cost budgets for the AI runtime.

Single source of truth: one ``total_seconds`` value per stage derives all
dependent timeout values used at different layers (proxy, alias, per-call,
retry). Eliminates the "which layer cut me off?" mystery when timeouts cascade.

Budget ratios (of total_seconds):
  alias_timeout     = 40%   — max a single alias attempt may take
  per_call_timeout  = 30%   — max a single LLM API call may take
  retry_budget      = 30%   — remaining time for retries after a failed call
  proxy_timeout     = alias_timeout + 30s flat buffer — must exceed alias

Startup validation asserts that no alias configured in llm_profiles.yaml
has a timeout_seconds exceeding the proxy_timeout for its stage.

Usage::

    from ai_runtime.budgets import get_stage_budget, STAGE_BUDGETS

    budget = get_stage_budget("architecture")
    # Budget respects fast/full mode; pass fast_mode=False for longer budgets.
    budget = get_stage_budget("threat_modeler", fast_mode=False)
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class StageBudget:
    """Unified time budget for a pipeline stage.

    All derived timeout values come from ``total_seconds`` via fixed ratios so
    every layer (proxy, alias, per-call) is always consistent.
    """

    stage_name: str
    total_seconds: float

    # ---------------------------------------------------------------------------
    # Derived timeouts — all computed from total_seconds
    # ---------------------------------------------------------------------------

    @property
    def alias_timeout_seconds(self) -> float:
        """Max time for one model-alias attempt (40% of total budget)."""
        return self.total_seconds * 0.40

    @property
    def per_call_timeout_seconds(self) -> float:
        """Max time for a single LLM API call (30% of total budget, capped at alias)."""
        return min(self.alias_timeout_seconds, self.total_seconds * 0.30)

    @property
    def retry_budget_seconds(self) -> float:
        """Time reserved for retries after a failed call (30% of total budget)."""
        return self.total_seconds * 0.30

    @property
    def proxy_timeout_seconds(self) -> float:
        """LiteLLM proxy / httpx timeout: alias_timeout + 30s flat buffer.

        Must always exceed alias_timeout_seconds so the proxy never cuts off a
        call that the alias timeout would allow to complete.
        """
        return self.alias_timeout_seconds + 30.0

    def __str__(self) -> str:
        return (
            f"StageBudget({self.stage_name!r} total={self.total_seconds:.0f}s "
            f"alias={self.alias_timeout_seconds:.0f}s "
            f"per_call={self.per_call_timeout_seconds:.0f}s "
            f"retry={self.retry_budget_seconds:.0f}s "
            f"proxy={self.proxy_timeout_seconds:.0f}s)"
        )


# ---------------------------------------------------------------------------
# Stage budget tables — fast_mode and full_mode variants
# ---------------------------------------------------------------------------

_FAST_BUDGETS: dict[str, StageBudget] = {
    "runtime_config": StageBudget("runtime_config", 90.0),
    "architecture": StageBudget("architecture", 3 * 60.0),
    "threat_modeler": StageBudget("threat_modeler", 20 * 60.0),
    "verification": StageBudget("verification", 6 * 60.0),
    # Generic / sub-agent budgets
    "sub_agent": StageBudget("sub_agent", 8 * 60.0),
    "default": StageBudget("default", 5 * 60.0),
}

_FULL_BUDGETS: dict[str, StageBudget] = {
    "runtime_config": StageBudget("runtime_config", 3 * 60.0),
    "architecture": StageBudget("architecture", 5 * 60.0),
    "threat_modeler": StageBudget("threat_modeler", 25 * 60.0),
    "verification": StageBudget("verification", 10 * 60.0),
    # Generic / sub-agent budgets
    "sub_agent": StageBudget("sub_agent", 10 * 60.0),
    "default": StageBudget("default", 8 * 60.0),
}

# Environment-variable overrides for total_seconds (useful for testing / tuning).
# Format: STAGE_BUDGET_<STAGE_NAME_UPPER>_SECONDS=<float>
# Example: STAGE_BUDGET_ARCHITECTURE_SECONDS=120
_ENV_OVERRIDES: dict[str, str] = {
    "runtime_config": "STAGE_BUDGET_RUNTIME_CONFIG_SECONDS",
    "architecture": "STAGE_BUDGET_ARCHITECTURE_SECONDS",
    "threat_modeler": "STAGE_BUDGET_THREAT_MODELER_SECONDS",
    "verification": "STAGE_BUDGET_VERIFICATION_SECONDS",
    "sub_agent": "STAGE_BUDGET_SUB_AGENT_SECONDS",
    "default": "STAGE_BUDGET_DEFAULT_SECONDS",
}


def get_stage_budget(stage_name: str, *, fast_mode: bool = True) -> StageBudget:
    """Return the StageBudget for the given stage name.

    Checks for environment-variable overrides before returning the table value.
    Falls back to "default" budget for unknown stage names.

    Args:
        stage_name: One of "runtime_config", "architecture", "threat_modeler",
                    "verification", "sub_agent", or "default".
        fast_mode:  When True (production default), use the fast-mode budget.
                    When False, use the full-mode budget.

    Returns:
        StageBudget instance for the stage.
    """
    table = _FAST_BUDGETS if fast_mode else _FULL_BUDGETS
    budget = table.get(stage_name) or table["default"]

    # Check for env-var override of total_seconds
    env_var = _ENV_OVERRIDES.get(stage_name)
    if env_var:
        raw = os.environ.get(env_var, "").strip()
        if raw:
            try:
                override_seconds = float(raw)
                if override_seconds > 0:
                    budget = StageBudget(stage_name, override_seconds)
            except ValueError:
                pass  # ignore malformed override

    return budget


# Convenience: all budgets for a given mode
def all_budgets(*, fast_mode: bool = True) -> dict[str, StageBudget]:
    """Return a mapping of all stage budgets for the given mode."""
    table = _FAST_BUDGETS if fast_mode else _FULL_BUDGETS
    return {name: get_stage_budget(name, fast_mode=fast_mode) for name in table}


# ---------------------------------------------------------------------------
# Startup validation
# ---------------------------------------------------------------------------


def assert_alias_timeouts_within_proxy_budget(
    stage_name: str,
    alias_timeout_seconds: float,
    *,
    fast_mode: bool = True,
) -> None:
    """Assert that an alias timeout does not exceed the proxy timeout for a stage.

    The proxy timeout is the stage's ``proxy_timeout_seconds``, which is always
    alias_timeout + 30s.  If the alias timeout exceeds this, the proxy will cut
    off calls that should still be running.

    Raises:
        AssertionError: if alias_timeout_seconds > proxy_timeout_seconds for the stage.
    """
    budget = get_stage_budget(stage_name, fast_mode=fast_mode)
    assert alias_timeout_seconds <= budget.proxy_timeout_seconds, (
        f"Alias timeout {alias_timeout_seconds:.0f}s for stage '{stage_name}' exceeds "
        f"proxy timeout {budget.proxy_timeout_seconds:.0f}s. "
        f"Increase the stage budget or lower the alias timeout. Budget: {budget}"
    )


def validate_all_alias_timeouts(*, fast_mode: bool = True) -> list[str]:
    """Validate that configured alias timeouts don't exceed proxy budgets.

    Reads the loaded LLM profile configs and checks each alias's timeout_seconds
    against the proxy budget for the most demanding stage that alias could be
    used in.  Returns a list of violation messages (empty = all OK).

    Since aliases are shared across stages, validation uses the *smallest*
    proxy_timeout across all stages (worst case).

    This is called from ``ai_runtime.config.validate_config()`` on startup.
    """
    violations: list[str] = []
    try:
        from ai_runtime.config import get_all_aliases  # type: ignore[import-not-found]

        aliases = get_all_aliases()
    except (ImportError, Exception):
        # Config not yet loaded or function not available; skip
        return violations

    # Use the smallest proxy_timeout across all defined stages (most restrictive)
    budgets = all_budgets(fast_mode=fast_mode)
    min_proxy = min(b.proxy_timeout_seconds for b in budgets.values())

    for alias_name, alias_cfg in aliases.items():
        alias_timeout = getattr(alias_cfg, "timeout_seconds", 0.0)
        if alias_timeout > min_proxy:
            violations.append(
                f"Alias '{alias_name}' timeout {alias_timeout:.0f}s > "
                f"proxy budget {min_proxy:.0f}s (stage budgets may be too tight)"
            )
    return violations
