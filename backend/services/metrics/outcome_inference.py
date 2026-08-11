"""Deterministic outcome inference for AgentTrace.generation_outcome.

Runs on the hot path (<1 ms). No LLM call. Async LLM enrichment can
overwrite this value later for traces that remain ``None`` (unknown).

Outcome vocabulary
------------------
blocked    policy verdict blocked the action
failed     tool/shell exited non-zero OR tool output indicates an error
abandoned  user cancelled / stopped the agent mid-run
completed  session or agent loop ended cleanly (stop event + allow verdict)
accepted   prompt was submitted and policy allowed it
None       cannot be inferred deterministically — left for async LLM enrichment
"""

from __future__ import annotations

from typing import Optional

# ── Outcome vocabulary constants ─────────────────────────────────────────────
# Use these instead of raw string literals to avoid typos and ease refactoring.
OUTCOME_BLOCKED = "blocked"
OUTCOME_FAILED = "failed"
OUTCOME_ABANDONED = "abandoned"
OUTCOME_COMPLETED = "completed"
OUTCOME_ACCEPTED = "accepted"

# ── Event groups used by the inference rules ──────────────────────────────────
_STOP_EVENTS = frozenset(
    [
        "sessionEnd",
        "SessionEnd",
        "agentStop",
        "AgentStop",
        "subagentStop",
        "SubagentStop",
        "preCompact",
    ]
)

_PROMPT_EVENTS = frozenset(
    [
        "beforeSubmitPrompt",
        "UserPromptSubmit",
    ]
)


def infer_outcome(
    event_type: str,
    verdict: str,
    stop_status: Optional[str] = None,
    exit_code: Optional[int] = None,
    tool_output_summary: Optional[str] = None,
) -> Optional[str]:
    """Return a deterministic generation_outcome string, or None if unknown.

    Args:
        event_type:          The IDE hook event name.
        verdict:             "allow" | "warn" | "block"
        stop_status:         Value from AgentTrace.stop_status (may be None).
        exit_code:           Shell/tool exit code (may be None).
        tool_output_summary: Compact summary from hook.js summarizeToolOutput()
                             e.g. "ok:1024b" or "err:Error:42b" (may be None).

    Returns:
        One of: "blocked", "failed", "abandoned", "completed", "accepted",
        or None when the outcome cannot be determined without an LLM.
    """
    # 1. Policy block — highest priority
    if verdict == "block":
        return OUTCOME_BLOCKED

    # 2. Non-zero exit code → failure
    if exit_code is not None and exit_code != 0:
        return OUTCOME_FAILED

    # 3. Tool output signals an error
    if tool_output_summary and tool_output_summary.startswith("err:"):
        return OUTCOME_FAILED

    # 4. User-initiated stop/cancel
    if stop_status in ("user_stopped", "cancelled", "user_cancelled"):
        return OUTCOME_ABANDONED

    # 5. Clean session/agent stop with an allow verdict
    if event_type in _STOP_EVENTS and verdict == "allow":
        return OUTCOME_COMPLETED

    # 6. Prompt event allowed by policy
    if event_type in _PROMPT_EVENTS and verdict == "allow":
        return OUTCOME_ACCEPTED

    # Unknown — async LLM enrichment will fill this in later
    return None
