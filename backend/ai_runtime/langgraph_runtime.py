"""
LangGraph-based agent runtime implementation.

Architecture:
  - Each AgentRequest compiles into a LangGraph StateGraph with two nodes:
    1. call_model  — trim context window, call LLM via llm_router, record tool calls
    2. exec_tools  — execute tool calls concurrently, handle sub-agent delegation
  - Conditional edges: call_model → exec_tools (if tool calls) or END (if done)
  - exec_tools → call_model (always loop back for next LLM turn)
  - MemorySaver checkpointer: in-memory per-run, enables resume-from-checkpoint on timeout

Provider tool-call format:
  OpenAI function-calling format is used throughout.
  LiteLLM translates provider differences transparently.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from typing import Any, Literal

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

import ai_runtime.tools  # noqa: F401 — ensure MCP/fs tools are registered before agent runs
from ai_runtime import llm_router
from ai_runtime.agent_runtime import AgentRuntime
from ai_runtime.context_window import get_context_policy, trim_messages_for_context
from ai_runtime.errors import AgentRuntimeError, AgentTimeoutError
from ai_runtime.schemas import (
    AgentMessage,
    AgentRequest,
    AgentResponse,
    LLMCallMetadata,
    ToolCall,
)
from ai_runtime.telemetry import (
    LLMOutcome,
    agent_node_span,
    build_usage_metadata,
    emit_llm_outcome,
    finalize_langsmith_trace_usage,
    get_langsmith_config,
)
from ai_runtime.tool_contracts import execute_tool, get_tool_definitions

logger = logging.getLogger(__name__)

_MAX_ITERATIONS = 30  # Safety limit per agent run (30 matches old-SDK predecessor; was 50)
_SUBAGENT_TOOL_NAMES = frozenset({"launch_subagent", "Task", "run_child_agent"})

# Read-only exploration tools — repeated calls are expected during codebase sweeps.
# Do not treat consecutive rounds of only these tools as a non-progress loop.
_EXPLORATION_TOOL_NAMES = frozenset(
    {
        "Read",
        "Glob",
        "Grep",
        "vfs_read_file",
        "vfs_read_files_batch",
        "vfs_glob",
        "vfs_grep",
        "vfs_list_repos",
        "list_project_workspace",
    }
)

# Per-agent truncation policy is now in context_window.TRUNCATION_POLICY.
# architecture / threat_modeler / all 7 specialists / verification-engine → no truncation;
# runtime-configuration → 20k; everything else → 20k.
# The runtime consults get_context_policy() for per-agent settings.

# When True (production default), sub-agents inherit the full parent user_prompt
# (manifest + architecture diagram + runtime config summary) so they start with
# full situational awareness. Set SUBAGENT_INHERIT_PARENT_CONTEXT=false to revert
# to parity mode where sub-agents receive only {task_description, context}.
_SUBAGENT_INHERIT_PARENT_CONTEXT: bool = os.getenv("SUBAGENT_INHERIT_PARENT_CONTEXT", "true").strip().lower() not in (
    "0",
    "false",
    "no",
)

from project_analysis.threat_aggregation import (  # noqa: E402
    THREAT_SUB_AGENT_KEYS as _THREAT_SUB_AGENT_KEYS,
)
from project_analysis.threat_aggregation import (
    extract_findings_from_messages,
    extract_findings_from_text,
)


def _extract_sub_agent_findings(
    result_text: str,
    agent_key: str,
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pull threat_candidate findings from sub-agent output (text or prior turns)."""
    findings = extract_findings_from_text(result_text, agent_key=agent_key)
    if findings:
        return findings
    return extract_findings_from_messages(messages, agent_key=agent_key)


def _resolve_subagent_name(agent_name: str, specs: dict[str, Any]) -> str | None:
    """Resolve agent_name against specs keys with fuzzy matching.

    Handles:
    - Exact match
    - Hyphen/underscore swap
    - Trailing _agent/-agent suffix stripping
    - PascalCase/camelCase → snake_case (e.g. 'UntrustedInputFlow' → 'untrusted_input_flow',
      'AISurface' → 'ai_surface')
    - Partial prefix matching (e.g. 'runtime_config' → 'runtime-configuration')
    """
    if agent_name in specs:
        return agent_name

    def _norm(s: str) -> str:
        # PascalCase/camelCase → snake_case: handle runs of caps then a cap+lower (e.g. AISurface)
        s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
        # Insert underscore between lowercase/digit and uppercase (e.g. InputFlow)
        s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
        s = s.lower().replace("-", "_")
        for suffix in ("_agent", "_agents"):
            if s.endswith(suffix):
                s = s[: -len(suffix)]
        return s

    norm_input = _norm(agent_name)
    # Exact normalized match
    for key in specs:
        if _norm(key) == norm_input:
            return key
    # Prefix match (e.g. "runtime_config" matches "runtime_configuration")
    for key in specs:
        norm_key = _norm(key)
        if norm_key.startswith(norm_input) or norm_input.startswith(norm_key):
            return key
    return None


def _resolve_result_text(final_state: dict[str, Any]) -> str:
    """Return the best final assistant output from graph state.

    ``result_text`` is updated on every assistant turn that includes prose,
    including turns that also request tools. If the agent stops after a
    tool-only turn or mid-exploration, ``result_text`` can be a one-line
    interim message (e.g. "Now let me examine…"). Prefer the last assistant
    message that has content and no pending tool calls.
    """
    stored = (final_state.get("result_text") or "").strip()
    messages = final_state.get("messages") or []

    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if msg.get("tool_calls"):
            continue
        return content

    for msg in reversed(messages):
        if msg.get("role") == "assistant":
            content = (msg.get("content") or "").strip()
            if content:
                return content

    return stored


def _is_exploration_only_tool_batch(pending: list[dict[str, Any]]) -> bool:
    """True when every tool in the batch is read-only exploration."""
    names = {tc.get("name", "") for tc in pending}
    return bool(names) and names <= _EXPLORATION_TOOL_NAMES


def _tool_call_progress_part(tc: dict[str, Any]) -> str:
    """Stable progress signature fragment for one pending tool call.

      Sub-agent launches (Task / launch_subagent) include agent_name so sequential
    delegation of different specialists does not look like a no-progress loop.
    """
    name = tc.get("name", "")
    if name not in _SUBAGENT_TOOL_NAMES:
        return name
    raw_args = tc.get("arguments", "{}")
    try:
        args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
    except json.JSONDecodeError:
        args = {}
    agent_name = str(args.get("agent_name") or "").strip()
    if agent_name:
        return f"{name}:{agent_name}"
    return name


def _batch_tool_progress_signature(pending: list[dict[str, Any]]) -> str:
    """Signature for a batch of tool calls (sorted for order-independence)."""
    return ",".join(sorted(_tool_call_progress_part(tc) for tc in pending))


def _threat_modeler_delegation_incomplete(
    request: AgentRequest,
    state: AgentGraphState,
    sub_agent_specs: dict[str, AgentRequest],
) -> bool:
    if request.agent_key != "threat_modeler" or not sub_agent_specs:
        return False
    launched = set((state.get("sub_results") or {}).keys())
    return len(launched) < len(sub_agent_specs)


def _loop_recovery_user_message(
    request: AgentRequest,
    state: AgentGraphState,
    sub_agent_specs: dict[str, AgentRequest],
) -> str:
    """User message injected when identical tool-call patterns repeat."""
    if _threat_modeler_delegation_incomplete(request, state, sub_agent_specs):
        launched = set((state.get("sub_results") or {}).keys())
        expected = set(sub_agent_specs.keys())
        missing = sorted(expected - launched)
        return (
            "⚠️ Threat modeling delegation is incomplete: "
            f"{len(launched)}/{len(expected)} sub-agents have returned. "
            f"Still required: {', '.join(missing)}. "
            "In your NEXT assistant message, issue one Task tool call per remaining "
            "sub-agent, ALL in the same message so they run in parallel. "
            "Do NOT save threat_model.json until every specialist completes and "
            "Phase 3 coverage gap analysis is finished."
        )
    return (
        "⚠️ You have called the same tool twice in a row without making progress. "
        "Stop reading/exploring. You have enough information to complete your task. "
        "Produce your final output from what you have already gathered, then IMMEDIATELY "
        "save it using mcp__patools__save_analysis_artifact. Do not make any more "
        "exploration tool calls — produce your output and save it right now."
    )


# ---------------------------------------------------------------------------
# LangGraph state schema
# ---------------------------------------------------------------------------


class AgentGraphState(TypedDict):
    agent_key: str
    messages: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    result_text: str
    finished: bool
    iteration: int
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: float
    sub_results: dict[str, str]
    _pending_tool_calls: list[dict[str, Any]]
    _all_tool_calls: list[ToolCall]
    _last_response: Any
    # Loop-protection fields (used when request.idle_timeout_seconds is set)
    _last_progress_at: float  # time.monotonic() of last meaningful progress
    _progress_signatures: list[str]  # rolling window of recent tool-call signatures
    # Consecutive tool-error counter for tool_error_threshold guard
    _consecutive_tool_errors: int


# ---------------------------------------------------------------------------
# Node factory functions
# ---------------------------------------------------------------------------


def _make_call_model_node(
    request: AgentRequest,
    tool_schemas: list[dict[str, Any]],
):
    """Return a call_model node function bound to the given request."""

    async def call_model(state: AgentGraphState) -> dict[str, Any]:
        """LLM call node: trim context window, then call LLM router."""
        now = time.monotonic()

        # --- Deadline check: skip LLM call if stage budget is exhausted ---
        deadline = request.stage_deadline_monotonic
        if deadline is not None and now >= deadline:
            logger.warning(
                "Agent '%s' stage deadline reached before LLM call — stopping (iteration=%d)",
                request.agent_key,
                state.get("iteration", 0),
            )
            return {
                "finished": True,
                "_pending_tool_calls": [],
                "result_text": state.get("result_text", ""),
            }

        # --- Idle / no-progress check ---
        idle_limit = request.idle_timeout_seconds
        last_progress = state.get("_last_progress_at") or now
        if idle_limit is not None and (now - last_progress) > idle_limit:
            logger.warning(
                "Agent '%s' idle for %.0fs (limit %.0fs) — stopping (iteration=%d)",
                request.agent_key,
                now - last_progress,
                idle_limit,
                state.get("iteration", 0),
            )
            return {
                "finished": True,
                "_pending_tool_calls": [],
                "result_text": state.get("result_text", "") or "[Agent stopped: no progress within idle timeout]",
            }

        with agent_node_span(
            "llm_call",
            agent_key=request.agent_key,
            feature_name=request.metadata.feature_name,
        ):
            metadata = LLMCallMetadata(
                org_id=request.metadata.org_id,
                user_id=request.metadata.user_id,
                project_id=request.metadata.project_id,
                repo_id=request.metadata.repo_id,
                feature_name=request.metadata.feature_name,
                agent_key=request.agent_key,
                pipeline_stage=request.metadata.pipeline_stage,
                purpose=request.metadata.purpose,
            )

            # Apply context window trimming before each LLM call.
            # Per-agent policy from context_window.TRUNCATION_POLICY:
            # architecture / threat specialists / threat_modeler / verification-engine → no truncation.
            raw_messages = state.get("messages", [])
            _ctx_policy = get_context_policy(request.agent_key)
            messages = trim_messages_for_context(
                raw_messages,
                max_tool_result_chars=_ctx_policy.max_tool_result_chars,
                keep_recent_pairs=10,
            )

            # Cap per-call timeout to fit within remaining stage budget
            remaining: float | None = (deadline - now) if deadline is not None else None
            if remaining is not None and remaining > 0:
                from ai_runtime.config import get_alias_config as _get_alias_cfg

                try:
                    _alias_default = _get_alias_cfg(request.model_alias).timeout_seconds
                except Exception:
                    _alias_default = request.timeout_seconds or 300.0
                _per_call_timeout = min(remaining * 0.9, _alias_default)
                _per_call_timeout = max(15.0, _per_call_timeout)
            else:
                _per_call_timeout = request.timeout_seconds

            response = await llm_router.chat(
                alias=request.model_alias,
                messages=messages,
                profile_id=request.profile_id,
                tools=tool_schemas if tool_schemas else None,
                tool_choice="auto" if tool_schemas else None,
                metadata=metadata,
                timeout_override=_per_call_timeout,
                max_tokens_override=request.max_tokens,
                deadline_monotonic=deadline,
            )

            # Accumulate token usage
            new_input = (state.get("input_tokens") or 0) + (response.input_tokens or 0)
            new_output = (state.get("output_tokens") or 0) + (response.output_tokens or 0)
            new_cost = (state.get("estimated_cost_usd") or 0.0) + (response.estimated_cost_usd or 0.0)

            usage_metadata = build_usage_metadata(
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                total_cost=response.estimated_cost_usd,
                resolved_model=response.resolved_model,
            )

            updates: dict[str, Any] = {
                "input_tokens": new_input,
                "output_tokens": new_output,
                "estimated_cost_usd": new_cost,
                "_last_response": response,
                "iteration": (state.get("iteration") or 0) + 1,
            }
            if usage_metadata:
                # LangSmith extracts per-node usage from traced function outputs.
                updates["usage_metadata"] = usage_metadata

            # Append assistant message and record tool calls
            # Use raw_messages (untrimmed) for state storage; only trimmed view is sent to LLM
            if response.tool_calls:
                updates["_pending_tool_calls"] = response.tool_calls
                tool_calls_block = [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                    for tc in response.tool_calls
                ]
                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": response.content or None,
                    "tool_calls": tool_calls_block,
                }
                updates["messages"] = list(raw_messages) + [assistant_msg]
                if response.content:
                    updates["result_text"] = response.content
                    updates["_last_progress_at"] = time.monotonic()
            else:
                updates["_pending_tool_calls"] = []
                updates["finished"] = True
                if response.content:
                    updates["messages"] = list(raw_messages) + [{"role": "assistant", "content": response.content}]
                    updates["result_text"] = response.content
                    updates["_last_progress_at"] = time.monotonic()

            return updates

    return call_model


def _make_tool_exec_node(
    request: AgentRequest,
    sub_agent_specs: dict[str, AgentRequest],
):
    """Return an exec_tools node function bound to the given request."""
    # Parent user_prompt injection into sub-agents:
    #   SUBAGENT_INHERIT_PARENT_CONTEXT=true  → inject full parent prompt (richer context)
    #   SUBAGENT_INHERIT_PARENT_CONTEXT=false → sub-agents receive only task_description
    #                                           (matches old-SDK Task behavior; parity default)
    _parent_user_prompt: str = request.user_prompt or "" if _SUBAGENT_INHERIT_PARENT_CONTEXT else ""

    async def exec_tools(state: AgentGraphState) -> dict[str, Any]:
        """Tool execution node: run all pending tool calls concurrently."""
        pending: list[dict[str, Any]] = state.get("_pending_tool_calls", [])
        if not pending:
            return {"finished": True}

        messages = list(state.get("messages", []))
        tool_results: list[dict[str, Any]] = list(state.get("tool_results", []))
        all_tool_calls: list[ToolCall] = list(state.get("_all_tool_calls", []))
        sub_results: dict[str, str] = dict(state.get("sub_results", {}))

        # Separate sub-agent calls from regular tool calls
        subagent_calls: list[dict[str, Any]] = []
        regular_calls: list[dict[str, Any]] = []
        for tc in pending:
            name = tc.get("name", "")
            if name in _SUBAGENT_TOOL_NAMES:
                subagent_calls.append(tc)
            else:
                regular_calls.append(tc)

        # Execute regular tools concurrently
        async def _exec_regular(tc: dict[str, Any]) -> dict[str, Any]:
            name = tc.get("name", "")
            raw_args = tc.get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                args = {}
            if request.cwd:
                args.setdefault("workspace_root", request.cwd)
            try:
                with agent_node_span(f"tool.{name}", agent_key=request.agent_key):
                    result_text = await execute_tool(name, args)
            except asyncio.CancelledError:
                logger.warning(
                    "Tool call cancelled: agent=%s tool=%s tc_id=%s",
                    request.agent_key,
                    name,
                    tc.get("id"),
                )
                result_text = (
                    f"ERROR: Tool '{name}' was interrupted (stage deadline or shutdown). "
                    "Prefer vfs_glob + vfs_read_file for config discovery; use vfs_grep only "
                    "with a narrow file_glob."
                )
            all_tool_calls.append(ToolCall(id=tc["id"], name=name, arguments=args))
            result_str = str(result_text) if result_text is not None else ""
            return {
                "tool_call_id": tc["id"],
                "role": "tool",
                "name": name,
                "content": result_str,
            }

        if regular_calls:
            # Keep one bad/cancelled tool call from aborting the whole tool batch.
            gathered = await asyncio.gather(
                *[_exec_regular(tc) for tc in regular_calls],
                return_exceptions=True,
            )
            tool_messages: list[dict[str, Any]] = []
            for tc, result in zip(regular_calls, gathered):
                if isinstance(result, BaseException):
                    err_name = tc.get("name", "")
                    logger.warning(
                        "Tool call failed inside exec_tools: agent=%s tool=%s tc_id=%s err=%s",
                        request.agent_key,
                        err_name,
                        tc.get("id"),
                        result,
                    )
                    tool_messages.append(
                        {
                            "tool_call_id": tc["id"],
                            "role": "tool",
                            "name": err_name,
                            "content": f"ERROR: Tool '{err_name}' failed: {result}",
                        }
                    )
                    continue
                tool_messages.append(result)
            messages.extend(tool_messages)
            tool_results.extend([{"tool_call_id": m["tool_call_id"], "content": m["content"]} for m in tool_messages])

        # Execute sub-agent calls (may be parallel)
        if subagent_calls and sub_agent_specs:
            sub_requests: list[AgentRequest] = []
            sub_call_ids: list[str] = []
            for tc in subagent_calls:
                raw_args = tc.get("arguments", "{}")
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = {}
                agent_name = args.get("agent_name", tc.get("name", ""))
                resolved_name = _resolve_subagent_name(agent_name, sub_agent_specs)
                if resolved_name is None:
                    logger.warning(
                        "Sub-agent '%s' not found in specs; available: %s. "
                        "Check that agent_name matches one of these keys.",
                        agent_name,
                        list(sub_agent_specs.keys()),
                    )
                if resolved_name is not None:
                    sub_req = sub_agent_specs[resolved_name]
                    task_desc = args.get("task_description", "")
                    context_str = args.get("context", "")

                    # Build sub-agent user_prompt.
                    # Parity mode (SUBAGENT_INHERIT_PARENT_CONTEXT=false):
                    #   Sub-agents receive only {context, task_description} — exactly
                    #   what the old SDK's Task tool passed. _parent_user_prompt is "".
                    # Non-parity (SUBAGENT_INHERIT_PARENT_CONTEXT=true):
                    #   Parent prompt is prepended so sub-agents always have manifest +
                    #   arch diagram even when the orchestrator writes a short task_description.
                    parts: list[str] = []
                    if _parent_user_prompt:
                        parts.append(_parent_user_prompt)
                    if context_str:
                        parts.append(f"## Additional context from orchestrator\n{context_str}")
                    if task_desc:
                        parts.append(f"## Your specific focus for this pass\n{task_desc}")
                    combined_user_prompt = "\n\n---\n\n".join(p for p in parts if p)

                    logger.info(
                        "Launching sub-agent '%s' (resolved from '%s') "
                        "task_desc_len=%d parent_ctx_len=%d combined_len=%d",
                        resolved_name,
                        agent_name,
                        len(task_desc),
                        len(_parent_user_prompt),
                        len(combined_user_prompt),
                    )

                    sub_req = AgentRequest(
                        **{
                            **sub_req.model_dump(),
                            "user_prompt": combined_user_prompt,
                            # Share parent stage budget so parallel sub-agents stop
                            # before the threat-modeler stage times out.
                            "stage_deadline_monotonic": request.stage_deadline_monotonic,
                        }
                    )
                    sub_requests.append(sub_req)
                    sub_call_ids.append(tc["id"])
                else:
                    available = list(sub_agent_specs.keys())
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "name": tc.get("name", ""),
                            "content": (
                                f"ERROR: Sub-agent '{agent_name}' not found. "
                                f"Available sub-agents: {available}. "
                                "Use one of these exact names (or PascalCase equivalent) in agent_name."
                            ),
                        }
                    )

            if sub_requests:
                from ai_runtime.langgraph_runtime import LangGraphRuntime

                runtime = LangGraphRuntime()
                _dispatch_t0 = time.monotonic()
                logger.info(
                    "Parallel sub-agent dispatch: launching %d sub-agent(s) concurrently for agent_key=%s keys=%s",
                    len(sub_requests),
                    request.agent_key,
                    [r.agent_key for r in sub_requests],
                )
                sub_responses = await runtime.run_parallel(sub_requests)
                _dispatch_elapsed = int((time.monotonic() - _dispatch_t0) * 1000)
                logger.info(
                    "Parallel sub-agent dispatch complete: %d sub-agent(s) finished "
                    "in %dms (wall-clock) for agent_key=%s",
                    len(sub_responses),
                    _dispatch_elapsed,
                    request.agent_key,
                )
                for tc_id, sub_resp in zip(sub_call_ids, sub_responses):
                    result_text = sub_resp.result_text or ""
                    agent_key = sub_resp.agent_key

                    if agent_key in _THREAT_SUB_AGENT_KEYS:
                        sub_msgs = [{"role": m.role, "content": m.content} for m in (sub_resp.messages or [])]
                        extracted = _extract_sub_agent_findings(
                            result_text,
                            agent_key,
                            sub_msgs,
                        )
                        if extracted:
                            payload = {
                                "schema_version": "threat_candidate.v1",
                                "agent_name": agent_key,
                                "findings": extracted,
                            }
                            result_text = json.dumps(payload, ensure_ascii=False) + "\n\n---\n\n" + result_text

                    sub_results[agent_key] = result_text
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "name": "launch_subagent",
                            "content": sub_resp.result_text,
                        }
                    )
        elif subagent_calls:
            for tc in subagent_calls:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "name": tc.get("name", ""),
                        "content": f"[Sub-agent '{tc.get('name', '')}' result placeholder]",
                    }
                )

        result_updates: dict[str, Any] = {
            "messages": messages,
            "tool_results": tool_results,
            "_all_tool_calls": all_tool_calls,
            "_pending_tool_calls": [],
            "sub_results": sub_results,
        }

        # --- Consecutive tool-error threshold guard ---
        _MAX_CONSECUTIVE_TOOL_ERRORS = 3
        any_error = any(tr.get("is_error") for tr in tool_results)
        prev_err_count: int = state.get("_consecutive_tool_errors", 0)
        if any_error:
            new_err_count = prev_err_count + 1
        else:
            new_err_count = 0
        result_updates["_consecutive_tool_errors"] = new_err_count
        if new_err_count >= _MAX_CONSECUTIVE_TOOL_ERRORS:
            logger.warning(
                "Agent '%s' hit %d consecutive tool errors — stopping gracefully (iteration=%d)",
                request.agent_key,
                new_err_count,
                state.get("iteration", 0),
            )
            emit_llm_outcome(
                LLMOutcome.tool_error,
                correlation_id=request.metadata.workflow_id or request.workflow_id,
                stage_name=request.metadata.pipeline_stage,
                agent_key=request.agent_key,
                alias=request.model_alias,
            )
            result_updates["finished"] = True
            result_updates["_pending_tool_calls"] = []
            if not state.get("result_text", ""):
                result_updates["result_text"] = f"[Agent stopped: {new_err_count} consecutive tool errors]"
            return result_updates

        # --- Progress tracking and loop detection ---
        # Signature = sorted tool names called this round.
        # Detects:
        #   (a) identical consecutive: A,A,A → stop
        #   (b) alternating 2-pattern: A,B,A,B → stop (4+ sigs, alternates between 2 values)
        # Exploration-only batches (vfs_read_*, Grep, etc.) are excluded — threat
        # sub-agents legitimately call the same read tool many times while sweeping
        # the manifest.
        if pending and not _is_exploration_only_tool_batch(pending):
            sig = _batch_tool_progress_signature(pending)
            prev_sigs: list[str] = list(state.get("_progress_signatures") or [])
            prev_sigs.append(sig)
            if len(prev_sigs) > 8:
                prev_sigs = prev_sigs[-8:]
            result_updates["_progress_signatures"] = prev_sigs
            result_updates["_last_progress_at"] = time.monotonic()

            # (a) identical consecutive: 2 same → inject a "save now" warning;
            #     3 same in a row → stop the agent.
            if len(prev_sigs) >= 2 and len(set(prev_sigs[-2:])) == 1:
                if len(prev_sigs) >= 3 and len(set(prev_sigs[-3:])) == 1:
                    logger.warning(
                        "Agent '%s' repeated identical tool-call pattern '%s' 3 times — stopping (iteration=%d)",
                        request.agent_key,
                        sig,
                        state.get("iteration", 0),
                    )
                    result_updates["finished"] = True
                    result_updates["_pending_tool_calls"] = []
                    if not state.get("result_text", ""):
                        result_updates["result_text"] = "[Agent stopped: repeated identical tool-call pattern]"
                    return result_updates
                else:
                    # First repetition: warn and let the agent recover
                    logger.warning(
                        "Agent '%s' repeated tool-call pattern '%s' twice — injecting save-now reminder (iteration=%d)",
                        request.agent_key,
                        sig,
                        state.get("iteration", 0),
                    )
                    warn_msg = {
                        "role": "user",
                        "content": _loop_recovery_user_message(request, state, sub_agent_specs),
                    }
                    result_updates["messages"] = list(messages) + [warn_msg]

            # (b) alternating 2-pattern: A,B,A,B... in last 6 sigs
            if len(prev_sigs) >= 6:
                recent = prev_sigs[-6:]
                even_set = set(recent[::2])
                odd_set = set(recent[1::2])
                if len(even_set) == 1 and len(odd_set) == 1 and even_set != odd_set:
                    logger.warning(
                        "Agent '%s' detected alternating tool-call pattern %s/%s — stopping (iteration=%d)",
                        request.agent_key,
                        even_set,
                        odd_set,
                        state.get("iteration", 0),
                    )
                    result_updates["finished"] = True
                    result_updates["_pending_tool_calls"] = []
                    if not state.get("result_text", ""):
                        result_updates["result_text"] = "[Agent stopped: alternating tool-call pattern detected]"
                    return result_updates

        return result_updates

    return exec_tools


# ---------------------------------------------------------------------------
# Graph routing
# ---------------------------------------------------------------------------


def _make_route_after_model(request: AgentRequest):
    """Return a routing function that respects per-request max_iterations."""

    def _route_after_model(state: AgentGraphState) -> Literal["exec_tools", "__end__"]:
        """Route to exec_tools if there are pending tool calls; otherwise END."""
        effective_max = request.max_iterations if request.max_iterations is not None else _MAX_ITERATIONS
        iteration = state.get("iteration", 0)
        if iteration >= effective_max:
            logger.warning(
                "Agent '%s' exceeded max iterations (%d) — stopping",
                request.agent_key,
                effective_max,
            )
            return END  # type: ignore[return-value]
        if state.get("finished", False):
            return END  # type: ignore[return-value]
        if state.get("_pending_tool_calls"):
            return "exec_tools"
        return END  # type: ignore[return-value]

    return _route_after_model


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------


def _build_agent_graph(
    request: AgentRequest,
    tool_schemas: list[dict[str, Any]],
    sub_agent_specs: dict[str, AgentRequest],
):
    """Compile a LangGraph StateGraph for a single agent request."""
    graph: StateGraph = StateGraph(AgentGraphState)

    call_model = _make_call_model_node(request, tool_schemas)
    exec_tools = _make_tool_exec_node(request, sub_agent_specs)
    route_after_model = _make_route_after_model(request)

    graph.add_node("call_model", call_model)
    graph.add_node("exec_tools", exec_tools)

    graph.add_edge(START, "call_model")
    graph.add_conditional_edges(
        "call_model",
        route_after_model,
        {
            "exec_tools": "exec_tools",
            END: END,
        },
    )
    graph.add_edge("exec_tools", "call_model")

    checkpointer = MemorySaver()
    return graph.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------------------
# LangGraph runtime
# ---------------------------------------------------------------------------


class LangGraphRuntime(AgentRuntime):
    """LangGraph-based implementation of the provider-neutral agent runtime.

    Uses a compiled StateGraph with MemorySaver checkpointer per agent run.
    Context window trimming is applied inside call_model before each LLM call.
    """

    async def run(self, request: AgentRequest) -> AgentResponse:
        """Execute a single agent using a LangGraph StateGraph."""
        start_ms = time.monotonic()
        call_id = str(uuid.uuid4())
        thread_id = str(uuid.uuid4())

        logger.debug(
            "Agent run start agent_key=%s tools=%s sub_agents=%d timeout_s=%s",
            request.agent_key,
            request.tools,
            len(request.sub_agent_specs or {}),
            request.timeout_seconds,
        )

        with agent_node_span(
            f"agent.{request.agent_key}",
            agent_key=request.agent_key,
            feature_name=request.metadata.feature_name,
        ):
            # Build tool schemas
            tool_schemas = get_tool_definitions(request.tools)

            # Build sub-agent request map
            sub_agent_specs: dict[str, AgentRequest] = {}
            for name, spec in (request.sub_agent_specs or {}).items():
                sub_req = AgentRequest(
                    agent_key=spec.name,
                    system_prompt=spec.prompt,
                    user_prompt="",
                    model_alias=spec.model_alias,
                    tools=spec.tools,
                    profile_id=request.profile_id,
                    metadata=request.metadata,
                    cwd=request.cwd,
                    sub_agent_specs=request.sub_agent_specs,
                )
                sub_agent_specs[name] = sub_req

            # Compile the graph
            graph = _build_agent_graph(request, tool_schemas, sub_agent_specs)

            # Initial state
            initial_state: AgentGraphState = {
                "agent_key": request.agent_key,
                "messages": [
                    {"role": "system", "content": request.system_prompt},
                    {"role": "user", "content": request.user_prompt},
                ],
                "tool_results": [],
                "result_text": "",
                "finished": False,
                "iteration": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "estimated_cost_usd": 0.0,
                "sub_results": {},
                "_pending_tool_calls": [],
                "_all_tool_calls": [],
                "_last_response": None,
                "_last_progress_at": time.monotonic(),
                "_progress_signatures": [],
                "_consecutive_tool_errors": 0,
            }

            langsmith_cfg = get_langsmith_config(
                call_id=call_id,
                feature_name=request.metadata.feature_name,
                agent_key=request.agent_key,
                model_alias=request.model_alias,
                pipeline_stage=request.metadata.pipeline_stage,
                purpose=request.metadata.purpose,
                org_id=request.metadata.org_id,
                project_id=request.metadata.project_id,
            )
            # Each iteration = 2 node executions (call_model + exec_tools).
            # LangGraph default recursion_limit is 25, which only allows ~12 LLM turns.
            # Set it to effective_max_iterations * 3 to give agents enough room.
            effective_max = request.max_iterations if request.max_iterations is not None else _MAX_ITERATIONS
            config = {
                "configurable": {"thread_id": thread_id},
                "recursion_limit": effective_max * 3,
                **(langsmith_cfg or {}),
            }

            try:
                final_state: AgentGraphState = await graph.ainvoke(
                    initial_state,
                    config=config,
                )
            except AgentTimeoutError as exc:
                _corr = request.metadata.workflow_id or request.workflow_id or call_id
                emit_llm_outcome(
                    LLMOutcome.timeout,
                    correlation_id=_corr,
                    stage_name=request.metadata.pipeline_stage,
                    agent_key=request.agent_key,
                    alias=request.model_alias,
                    latency_ms=int((time.monotonic() - start_ms) * 1000),
                    error_type=type(exc).__name__,
                )
                raise
            except (AgentRuntimeError, AgentTimeoutError):
                raise
            except Exception as exc:
                _corr = request.metadata.workflow_id or request.workflow_id or call_id
                emit_llm_outcome(
                    LLMOutcome.error,
                    correlation_id=_corr,
                    stage_name=request.metadata.pipeline_stage,
                    agent_key=request.agent_key,
                    alias=request.model_alias,
                    latency_ms=int((time.monotonic() - start_ms) * 1000),
                    error_type=type(exc).__name__,
                )
                raise AgentRuntimeError(f"Agent '{request.agent_key}' failed: {exc}") from exc

        latency_ms = int((time.monotonic() - start_ms) * 1000)
        last_response = final_state.get("_last_response")
        iteration = final_state.get("iteration", 0)

        finalize_langsmith_trace_usage(
            input_tokens=final_state.get("input_tokens"),
            output_tokens=final_state.get("output_tokens"),
            total_cost=final_state.get("estimated_cost_usd"),
            resolved_model=getattr(last_response, "resolved_model", None),
            provider=getattr(last_response, "provider", None),
        )

        logger.debug(
            "Agent run finished agent_key=%s iterations=%d latency_ms=%d result_len=%d",
            request.agent_key,
            iteration,
            latency_ms,
            len(final_state.get("result_text", "")),
        )

        result_text = _resolve_result_text(final_state)
        _outcome = LLMOutcome.empty_output if not result_text.strip() else LLMOutcome.success
        emit_llm_outcome(
            _outcome,
            correlation_id=request.metadata.workflow_id or request.workflow_id or call_id,
            stage_name=request.metadata.pipeline_stage,
            agent_key=request.agent_key,
            alias=request.model_alias,
            token_in=final_state.get("input_tokens"),
            token_out=final_state.get("output_tokens"),
            latency_ms=latency_ms,
        )

        return AgentResponse(
            agent_key=request.agent_key,
            result_text=result_text,
            messages=[
                AgentMessage(
                    role=m.get("role", "user"),
                    content=str(m.get("content") or ""),
                )
                for m in final_state.get("messages", [])
                if isinstance(m, dict)
            ],
            tool_calls_made=final_state.get("_all_tool_calls", []),
            input_tokens=final_state.get("input_tokens"),
            output_tokens=final_state.get("output_tokens"),
            total_tokens=((final_state.get("input_tokens") or 0) + (final_state.get("output_tokens") or 0)) or None,
            estimated_cost_usd=final_state.get("estimated_cost_usd") or None,
            call_id=call_id,
            trace_id=request.trace_id,
            resolved_model=getattr(last_response, "resolved_model", None),
            provider=getattr(last_response, "provider", None),
            latency_ms=latency_ms,
            sub_results=dict(final_state.get("sub_results") or {}),
        )

    async def run_parallel(
        self,
        requests: list[AgentRequest],
        max_concurrent: int | None = None,
    ) -> list[AgentResponse]:
        """Execute multiple agents concurrently with bounded parallelism.

        ``max_concurrent`` caps simultaneous agent executions to prevent
        timeout/cost spikes when many specialists are dispatched at once.
        Defaults to ``THREAT_SPECIALIST_MAX_PARALLEL`` env (default 7 — all specialists in parallel).
        Pass ``max_concurrent=0`` or a negative value to use full parallelism
        (matches old behavior; useful for tests or small request counts).
        """
        if not requests:
            return []

        _env_cap = int(os.environ.get("THREAT_SPECIALIST_MAX_PARALLEL", "7"))
        _cap = max_concurrent if max_concurrent is not None else _env_cap
        # Full parallelism when cap is not positive or fewer requests than cap
        if _cap <= 0 or len(requests) <= _cap:
            tasks = [self.run(req) for req in requests]
            results = await asyncio.gather(*tasks, return_exceptions=True)
        else:
            # Semaphore-bounded dispatch preserves insertion order in results
            semaphore = asyncio.Semaphore(_cap)
            logger.info(
                "run_parallel: bounding %d sub-agents to max %d concurrent (THREAT_SPECIALIST_MAX_PARALLEL=%d)",
                len(requests),
                _cap,
                _env_cap,
            )

            async def _run_bounded(req: AgentRequest) -> AgentResponse | BaseException:
                async with semaphore:
                    return await self.run(req)

            results = await asyncio.gather(
                *[_run_bounded(req) for req in requests],
                return_exceptions=True,
            )

        responses: list[AgentResponse] = []
        for req, result in zip(requests, results):
            if isinstance(result, BaseException):
                logger.error("Parallel sub-agent '%s' failed: %s", req.agent_key, result)
                responses.append(
                    AgentResponse(
                        agent_key=req.agent_key,
                        result_text=f"ERROR: {result}",
                    )
                )
            else:
                responses.append(result)  # type: ignore[arg-type]
        return responses
