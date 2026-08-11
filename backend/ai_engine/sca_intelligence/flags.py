# SCA v2.5 - Spec §15 / §17 - Centralized feature-flag and kill-switch reads.
"""Single source of truth for SCA AI feature-flag and kill-switch env-var lookups.

Tests rebind ``os.environ`` via ``patch.dict`` between calls, so reads are kept
explicit (per-call) rather than module-level memoized.
"""

from __future__ import annotations

import os

from ai_engine.sca_intelligence._metrics import emit_metric

KILL_SWITCH_ENV = "MCP_SECURITY_SCA_AI_KILL_SWITCH"

EXPLAIN_ENV = "MCP_SECURITY_SCA_AI_EXPLAIN_ENABLED"
REMEDIATE_ENV = "MCP_SECURITY_SCA_AI_REMEDIATE_ENABLED"
PR_COMMENT_ENV = "MCP_SECURITY_SCA_AI_PR_COMMENT_ENABLED"
SEMANTIC_REACHABILITY_ENV = "MCP_SECURITY_SCA_AI_SEMANTIC_REACHABILITY_ENABLED"
COPILOT_ENV = "MCP_SECURITY_SCA_AI_COPILOT_ENABLED"


def _truthy(name: str) -> bool:
    return os.getenv(name, "").strip().lower() == "true"


def kill_switch_active() -> bool:
    """Return ``True`` when the master AI kill switch is engaged.

    Emits the ``sca_ai_kill_switch_active`` gauge as a side effect to mirror the
    historical behavior of the per-agent helper.
    """
    active = _truthy(KILL_SWITCH_ENV)
    emit_metric("sca_ai_kill_switch_active", 1.0 if active else 0.0)
    return active


def layer_enabled(env: str) -> bool:
    """Return ``True`` only when the named per-layer flag is on AND kill switch is off."""
    return _truthy(env) and not kill_switch_active()
