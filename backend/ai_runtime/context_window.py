"""
Context window management for LLM calls.

Prevents unbounded context growth within agent sessions by compressing old tool
results before each LLM call. Later messages are kept intact; earlier tool results
are truncated to max_tool_result_chars.

This is called inside the LangGraph call_model node before every llm_router.chat()
invocation. Full tool results remain in the LangGraph state for checkpointing; only
the LLM-facing view is trimmed.

Per-agent policy:
  - ``architecture``: no truncation (must see complete file content)
  - ``threat_modeler`` + all 7 threat specialists: no truncation (old SDK never trimmed tool results)
  - ``verification`` / ``verification-engine``: no truncation (verifier must re-read full file evidence)
  - ``runtime_config`` / ``runtime-configuration``: 20 000 chars
  - all others: 20 000 chars default
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Per-agent context policy
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ContextPolicy:
    """Context-window truncation policy for a specific agent type."""

    max_tool_result_chars: int | None
    """Maximum characters to keep in each tool result for older messages.
    ``None`` means no truncation (architecture agent)."""

    strategy: str = "head_tail"
    """Truncation strategy: 'head_tail' (keep first+last N//2 chars)
    or 'head' (keep only first N chars)."""


TRUNCATION_POLICY: dict[str, ContextPolicy] = {
    # Architecture must see complete files — no truncation
    "architecture": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    # Threat modeler + specialists: no truncation — matches old Claude Agent SDK behavior.
    # Head-tail truncation at 50k was dropping mid-file auth/sink logic and reducing recall.
    "threat_modeler": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "untrusted_input_flow": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "authorization_invariant": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "dangerous_capability": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "runtime_exposure": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "state_machine": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "ai_surface": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "integrity_boundary": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    # Verification re-reads cited files across many findings — must not lose earlier reads.
    "verification": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    "verification-engine": ContextPolicy(max_tool_result_chars=None, strategy="preserve"),
    # Runtime config is typically small config files
    "runtime_config": ContextPolicy(max_tool_result_chars=20_000, strategy="head_tail"),
    "runtime-configuration": ContextPolicy(max_tool_result_chars=20_000, strategy="head_tail"),
    # Default for all other agents
    "_default": ContextPolicy(max_tool_result_chars=20_000, strategy="head_tail"),
}


def get_context_policy(agent_key: str) -> ContextPolicy:
    """Return the ContextPolicy for the given agent key.

    Matches by exact key, then by prefix match (for sub-agents whose keys
    include a suffix), then falls back to ``_default``.
    """
    if agent_key in TRUNCATION_POLICY:
        return TRUNCATION_POLICY[agent_key]
    # Prefix match (e.g. "threat_modeler_sub1" → threat_modeler policy)
    for key, policy in TRUNCATION_POLICY.items():
        if key.startswith("_"):
            continue
        if agent_key.startswith(key):
            return policy
    return TRUNCATION_POLICY["_default"]


def trim_messages_for_context(
    messages: list[dict[str, Any]],
    max_tool_result_chars: int | None = 20000,
    keep_recent_pairs: int = 6,
) -> list[dict[str, Any]]:
    """Before each LLM call: compress old tool results to prevent context blowup.

    Strategy:
    - Always keeps the system prompt (index 0) and first user message (index 1) intact.
    - Always keeps the last `keep_recent_pairs` message exchanges (assistant + tool/user)
      intact so the LLM has full context of recent actions.
    - Truncates tool_result content in older messages to max_tool_result_chars, adding a
      "[truncated from N chars]" suffix so the LLM knows a truncation occurred.

    Args:
        messages: Full message list in OpenAI format.
        max_tool_result_chars: Maximum characters to keep in each tool result for old messages.
            Pass ``None`` to disable truncation entirely (old-SDK parity: SDK never truncated
            tool results mid-turn). When None, this function returns messages unchanged.
        keep_recent_pairs: Number of recent assistant+response exchanges to preserve intact.

    Returns:
        Trimmed message list safe to send to the LLM.
    """
    # None means no truncation (old-SDK behavior)
    if max_tool_result_chars is None:
        return messages

    # Minimum messages to preserve: system + first user + (keep_recent_pairs * 2 responses)
    min_preserve = 2 + keep_recent_pairs * 2
    if len(messages) <= min_preserve:
        return messages

    # Index of the first message subject to trimming
    # We protect index 0 (system), index 1 (first user), and the last keep_recent_pairs*2.
    trim_cutoff = len(messages) - (keep_recent_pairs * 2)

    trimmed: list[dict[str, Any]] = []
    total_compressed = 0

    for i, msg in enumerate(messages):
        # Always keep system prompt and first user message intact
        if i <= 1 or i >= trim_cutoff:
            trimmed.append(msg)
            continue

        # For older messages: compress tool results
        compressed = _compress_tool_result(msg, max_tool_result_chars, strategy="head_tail")
        if compressed is not msg:
            total_compressed += 1
        trimmed.append(compressed)

    if total_compressed:
        logger.debug(
            "trim_messages_for_context: compressed %d tool result(s) in %d messages "
            "(keep_recent_pairs=%d, max_chars=%d)",
            total_compressed,
            len(messages),
            keep_recent_pairs,
            max_tool_result_chars,
        )

    return trimmed


def _apply_head_tail(content: str, max_chars: int) -> str:
    """Truncate a string using head+tail strategy.

    Keeps the first max_chars//2 and last max_chars//2 characters so the LLM
    sees both the beginning (imports, function signatures) and the end (return
    values, exception handling) of large file contents.
    """
    if len(content) <= max_chars:
        return content
    half = max_chars // 2
    omitted = len(content) - max_chars
    return content[:half] + f"\n...[{omitted} chars omitted]...\n" + content[-half:]


def _compress_tool_result(msg: dict[str, Any], max_chars: int, strategy: str = "head_tail") -> dict[str, Any]:
    """Compress a tool result message if its content exceeds max_chars.

    Handles both:
    - OpenAI format: {"role": "tool", "content": "<string>", "tool_call_id": "..."}
    - Anthropic format: {"role": "user", "content": [{"type": "tool_result", ...}]}
    """
    role = msg.get("role", "")
    content = msg.get("content")

    def _truncate(text: str) -> str:
        if strategy == "head_tail":
            return _apply_head_tail(text, max_chars)
        return text[:max_chars] + f"...[truncated from {len(text)} chars]"

    # OpenAI tool result format: role == "tool" with string content
    if role == "tool" and isinstance(content, str):
        if len(content) > max_chars:
            return {**msg, "content": _truncate(content)}
        return msg

    # Anthropic-style user message with tool_result content blocks
    if role == "user" and isinstance(content, list):
        new_blocks = []
        changed = False
        for block in content:
            if not isinstance(block, dict):
                new_blocks.append(block)
                continue
            if block.get("type") == "tool_result":
                block_content = block.get("content", "")
                if isinstance(block_content, str) and len(block_content) > max_chars:
                    new_blocks.append({**block, "content": _truncate(block_content)})
                    changed = True
                    continue
                elif isinstance(block_content, list):
                    # Nested content blocks (e.g. Anthropic text blocks inside tool_result)
                    new_nested = []
                    nested_changed = False
                    for nested in block_content:
                        if isinstance(nested, dict) and nested.get("type") == "text":
                            text = nested.get("text", "")
                            if len(text) > max_chars:
                                new_nested.append({**nested, "text": _truncate(text)})
                                nested_changed = True
                                continue
                        new_nested.append(nested)
                    if nested_changed:
                        new_blocks.append({**block, "content": new_nested})
                        changed = True
                        continue
            new_blocks.append(block)
        if changed:
            return {**msg, "content": new_blocks}
        return msg

    return msg


def estimate_message_tokens(messages: list[dict[str, Any]]) -> int:
    """Rough token estimate for a message list (4 chars ≈ 1 token).

    Used for logging/telemetry; not for billing.
    """
    total_chars = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    total_chars += len(str(block.get("text", block.get("content", ""))))
    return total_chars // 4
