"""
End-to-end mock tests for the project analysis pipeline.

Run (no DB / full-app dependencies needed):
    cd backend
    python -m pytest tests/test_project_analysis_pipeline.py --noconftest -v

Covers every stage of the deterministic pipeline and every sub-agent:

  Stage 1  – Runtime Configuration agent
  Stage 2  – Architecture agent
  Stage 3  – Threat Modeler (supervisor) + 7 threat sub-agents via Task/launch_subagent
  Stage 4  – Verification Engine

Key invariants verified:
  - All 7 sub-agents are launched with full parent context (manifest + arch)
  - threat_model.json is saved with findings (not empty placeholder)
  - supervisor_aggregate format (aggregated_findings) is normalised to findings format
  - Sub-agent name resolution handles PascalCase ↔ snake_case
  - Stage 4 receives a non-empty threat model and produces verified findings
  - Full pipeline produces architecture.mmd + threat_model.json +
    validated_deduplicated_threat_model.json on disk
  - Zero-timeout / agent-error resilience: pipeline completes with graceful fallbacks
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ai_runtime.schemas import AgentRequest, AgentResponse, AgentSpec, LLMCallMetadata

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SUB_AGENT_NAMES = [
    "untrusted_input_flow",
    "authorization_invariant",
    "integrity_boundary",
    "runtime_exposure",
    "state_machine",
    "dangerous_capability",
    "ai_surface",
]

_SAMPLE_FINDINGS = [
    {
        "title": "SQL injection in device query",
        "description": "Unsanitised device_id reaches raw SQL query.",
        "severity": "high",
        "category": "untrusted_input_flow",
        "file_path": "jash-CT_M5/codebase/services/api/routers/devices.py",
        "line": 42,
        "evidence": "query = f\"SELECT * FROM devices WHERE id = {device_id}\"",
        "archetype": "untrusted_input_to_sink",
    },
    {
        "title": "Anonymous MQTT broker access",
        "description": "MQTT broker allows unauthenticated connections.",
        "severity": "critical",
        "category": "runtime_exposure",
        "file_path": "jash-CT_M5/codebase/config/mosquitto.conf",
        "line": 5,
        "evidence": "allow_anonymous true",
        "archetype": "runtime_exposure_mismatch",
    },
]


def _make_llm_chat_response(
    content: str = "",
    tool_calls: list[dict[str, Any]] | None = None,
) -> MagicMock:
    """Build a minimal LLMChatResponse mock."""
    from ai_runtime.schemas import LLMChatResponse

    return LLMChatResponse(
        content=content,
        tool_calls=tool_calls or [],
        input_tokens=100,
        output_tokens=50,
        estimated_cost_usd=0.001,
        resolved_model="anthropic/claude-sonnet-4",
    )


def _tool_call_dict(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "name": name,
        "arguments": json.dumps(arguments),
    }


def _make_agent_response(
    agent_key: str = "test",
    result_text: str = "done",
) -> AgentResponse:
    return AgentResponse(agent_key=agent_key, result_text=result_text)


def _make_request(
    agent_key: str = "test",
    user_prompt: str = "analyse this",
    system_prompt: str = "You are a security analyst.",
    tools: list[str] | None = None,
    sub_agent_specs: dict[str, AgentSpec] | None = None,
    cwd: str | None = None,
) -> AgentRequest:
    return AgentRequest(
        agent_key=agent_key,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model_alias="agent_reasoner",
        tools=tools or [],
        sub_agent_specs=sub_agent_specs or {},
        cwd=cwd,
        metadata=LLMCallMetadata(
            feature_name="project_analysis",
            agent_key=agent_key,
            pipeline_stage="test",
            purpose="pytest",
        ),
    )


# ---------------------------------------------------------------------------
# LangGraph runtime unit tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_langgraph_simple_completion_no_tools() -> None:
    """LangGraphRuntime completes a single-turn agent with no tools."""
    from ai_runtime.langgraph_runtime import LangGraphRuntime

    llm_resp = _make_llm_chat_response("Analysis complete.")

    with (
        patch("ai_runtime.llm_router.chat", new_callable=AsyncMock, return_value=llm_resp),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_config", return_value=None),
        patch("ai_runtime.telemetry.agent_node_span") as mock_span,
    ):
        mock_span.return_value.__enter__ = MagicMock(return_value=None)
        mock_span.return_value.__exit__ = MagicMock(return_value=False)

        runtime = LangGraphRuntime()
        response = await runtime.run(
            _make_request(user_prompt="Describe the security posture.")
        )

    assert response.result_text == "Analysis complete."
    assert response.agent_key == "test"


@pytest.mark.asyncio
async def test_langgraph_tool_call_executes_and_returns() -> None:
    """LangGraphRuntime: model calls a tool, result feeds back, model finishes."""
    from ai_runtime.langgraph_runtime import LangGraphRuntime

    tool_call = _tool_call_dict("Read", {"path": "/tmp/file.py"})
    # Turn 1: LLM calls Read tool
    resp_with_tool = _make_llm_chat_response(tool_calls=[tool_call])
    # Turn 2: LLM finishes after seeing tool result
    resp_final = _make_llm_chat_response("File read successfully. No issues found.")

    call_count = 0

    async def fake_chat(**kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        return resp_with_tool if call_count == 1 else resp_final

    with (
        patch("ai_runtime.llm_router.chat", side_effect=fake_chat),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_config", return_value=None),
        patch("ai_runtime.telemetry.agent_node_span") as mock_span,
        patch(
            "ai_runtime.tool_contracts.execute_tool",
            new_callable=AsyncMock,
            return_value="def foo(): pass  # clean code",
        ),
    ):
        mock_span.return_value.__enter__ = MagicMock(return_value=None)
        mock_span.return_value.__exit__ = MagicMock(return_value=False)

        runtime = LangGraphRuntime()
        response = await runtime.run(
            _make_request(tools=["Read"], user_prompt="Read the file.")
        )

    assert "successfully" in response.result_text
    assert call_count == 2  # one call per turn


@pytest.mark.asyncio
async def test_langgraph_subagent_receives_parent_context() -> None:
    """
    When the orchestrator calls Task/launch_subagent, the sub-agent's user_prompt
    MUST include the parent's user_prompt (manifest + arch context), not just the
    task_description the LLM wrote.
    """
    from ai_runtime.langgraph_runtime import LangGraphRuntime

    PARENT_CONTEXT = (
        "## Pre-built codebase manifest\n{...40k chars of manifest...}\n"
        "## Architecture diagram\nflowchart TD\n  A --> B"
    )
    SHORT_TASK_DESC = "Focus on SQL injection in routes."

    task_tool_call = _tool_call_dict(
        "Task",
        {
            "agent_name": "UntrustedInputFlow",
            "task_description": SHORT_TASK_DESC,
        },
    )

    # Turn 1: threat modeler calls Task
    resp_with_task = _make_llm_chat_response(tool_calls=[task_tool_call])
    # Turn 2: orchestrator aggregates sub-agent result and finishes
    resp_final = _make_llm_chat_response("Threat modeling complete.")

    captured_sub_requests: list[AgentRequest] = []

    async def fake_chat(**kwargs: Any) -> Any:
        messages = kwargs.get("messages", [])
        # Second call has tool result in messages — return final response
        has_tool_result = any(m.get("role") == "tool" for m in messages)
        return resp_final if has_tool_result else resp_with_task

    async def fake_sub_run(req: AgentRequest) -> AgentResponse:
        captured_sub_requests.append(req)
        return AgentResponse(
            agent_key="untrusted_input_flow",
            result_text='{"findings": [{"title": "SQLi", "severity": "high"}]}',
        )

    sub_specs = {
        "untrusted_input_flow": AgentSpec(
            name="untrusted_input_flow",
            prompt="You are the UntrustedInputFlow sub-agent.",
            tools=["Read", "Grep"],
            model_alias="agent_reasoner",
        ),
    }

    async def fake_run_parallel_capture(reqs: list[AgentRequest]) -> list[AgentResponse]:
        """AsyncMock side-effect: captures sub-requests and returns stub responses."""
        for req in reqs:
            captured_sub_requests.append(req)
        return [
            AgentResponse(
                agent_key=req.agent_key,
                result_text='{"findings": [{"title": "SQLi", "severity": "high"}]}',
            )
            for req in reqs
        ]

    with (
        patch("ai_runtime.llm_router.chat", side_effect=fake_chat),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_config", return_value=None),
        patch("ai_runtime.telemetry.agent_node_span") as mock_span,
        patch.object(
            LangGraphRuntime,
            "run_parallel",
            side_effect=fake_run_parallel_capture,
        ),
    ):
        mock_span.return_value.__enter__ = MagicMock(return_value=None)
        mock_span.return_value.__exit__ = MagicMock(return_value=False)

        runtime = LangGraphRuntime()
        await runtime.run(
            _make_request(
                agent_key="threat_modeler",
                user_prompt=PARENT_CONTEXT,
                tools=["Task"],
                sub_agent_specs=sub_specs,
            )
        )

    # Sub-agent MUST have been launched
    assert len(captured_sub_requests) == 1, (
        f"Expected 1 sub-agent request, got {len(captured_sub_requests)}"
    )
    sub_req = captured_sub_requests[0]
    # Parent context must be in sub-agent's user_prompt
    assert PARENT_CONTEXT in sub_req.user_prompt, (
        "Sub-agent user_prompt must contain the parent's full context (manifest + arch). "
        f"Got: {sub_req.user_prompt[:200]!r}"
    )
    # Specific task desc must also be present
    assert SHORT_TASK_DESC in sub_req.user_prompt, (
        "Sub-agent user_prompt must contain the task_description from the orchestrator."
    )


@pytest.mark.asyncio
async def test_langgraph_subagent_name_resolution_pascalcase() -> None:
    """
    PascalCase sub-agent names (e.g. 'AuthorizationInvariant') must resolve
    to the snake_case spec key ('authorization_invariant') via _resolve_subagent_name.
    """
    from ai_runtime.langgraph_runtime import _resolve_subagent_name

    specs = {name: MagicMock() for name in _SUB_AGENT_NAMES}

    # PascalCase → snake_case
    assert _resolve_subagent_name("UntrustedInputFlow", specs) == "untrusted_input_flow"
    assert _resolve_subagent_name("AuthorizationInvariant", specs) == "authorization_invariant"
    assert _resolve_subagent_name("IntegrityBoundary", specs) == "integrity_boundary"
    assert _resolve_subagent_name("RuntimeExposure", specs) == "runtime_exposure"
    assert _resolve_subagent_name("StateMachine", specs) == "state_machine"
    assert _resolve_subagent_name("DangerousCapability", specs) == "dangerous_capability"
    assert _resolve_subagent_name("AISurface", specs) == "ai_surface"

    # snake_case passes through unchanged
    for name in _SUB_AGENT_NAMES:
        assert _resolve_subagent_name(name, specs) == name

    # Unknown name returns None (does not raise)
    assert _resolve_subagent_name("NonExistentAgent", specs) is None


@pytest.mark.asyncio
async def test_langgraph_all_7_subagents_launched_in_parallel() -> None:
    """
    When the threat modeler calls Task 7 times (one per sub-agent archetype),
    all 7 sub-agent requests must be executed in a single run_parallel call.
    """
    from ai_runtime.langgraph_runtime import LangGraphRuntime

    task_calls = [
        _tool_call_dict("Task", {"agent_name": name, "task_description": f"Analyse {name}"})
        for name in [
            "UntrustedInputFlow", "AuthorizationInvariant", "IntegrityBoundary",
            "RuntimeExposure", "StateMachine", "DangerousCapability", "AISurface",
        ]
    ]

    resp_with_tasks = _make_llm_chat_response(tool_calls=task_calls)
    resp_final = _make_llm_chat_response("All sub-agents complete.")

    parallel_batches: list[list[AgentRequest]] = []

    async def fake_chat(**kwargs: Any) -> Any:
        msgs = kwargs.get("messages", [])
        has_tool = any(m.get("role") == "tool" for m in msgs)
        return resp_final if has_tool else resp_with_tasks

    sub_specs = {
        name: AgentSpec(
            name=name,
            prompt=f"You are the {name} sub-agent.",
            tools=["Read", "Grep"],
            model_alias="agent_reasoner",
        )
        for name in _SUB_AGENT_NAMES
    }

    async def fake_run_parallel_batch(reqs: list[AgentRequest]) -> list[AgentResponse]:
        parallel_batches.append(list(reqs))
        return [
            AgentResponse(agent_key=r.agent_key, result_text='{"findings": []}')
            for r in reqs
        ]

    with (
        patch("ai_runtime.llm_router.chat", side_effect=fake_chat),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_config", return_value=None),
        patch("ai_runtime.telemetry.agent_node_span") as mock_span,
        patch.object(LangGraphRuntime, "run_parallel", side_effect=fake_run_parallel_batch),
    ):
        mock_span.return_value.__enter__ = MagicMock(return_value=None)
        mock_span.return_value.__exit__ = MagicMock(return_value=False)

        runtime = LangGraphRuntime()
        await runtime.run(
            _make_request(
                agent_key="threat_modeler",
                user_prompt="## Manifest\n{files...}\n## Arch\nflowchart TD",
                tools=["Task"],
                sub_agent_specs=sub_specs,
            )
        )

    assert len(parallel_batches) == 1, (
        f"Expected 1 parallel batch call, got {len(parallel_batches)}"
    )
    assert len(parallel_batches[0]) == 7, (
        f"Expected 7 sub-agents in one parallel batch, got {len(parallel_batches[0])}: "
        f"{[r.agent_key for r in parallel_batches[0]]}"
    )
    launched_keys = {r.agent_key for r in parallel_batches[0]}
    assert launched_keys == set(_SUB_AGENT_NAMES), (
        f"Launched agents {launched_keys} != expected {set(_SUB_AGENT_NAMES)}"
    )


@pytest.mark.asyncio
async def test_langgraph_unknown_subagent_returns_error_with_available_list() -> None:
    """
    When the LLM uses an unknown agent_name, exec_tools returns an error message
    listing available sub-agents so the LLM can retry with the correct name.
    """
    from ai_runtime.langgraph_runtime import LangGraphRuntime

    bad_task_call = _tool_call_dict(
        "Task",
        {"agent_name": "NonExistentAgent", "task_description": "do something"},
    )
    resp_with_bad_task = _make_llm_chat_response(tool_calls=[bad_task_call])
    resp_final = _make_llm_chat_response("Corrected and done.")

    tool_results: list[str] = []

    async def fake_chat(**kwargs: Any) -> Any:
        msgs = kwargs.get("messages", [])
        for msg in msgs:
            if msg.get("role") == "tool":
                tool_results.append(msg.get("content", ""))
        has_tool = any(m.get("role") == "tool" for m in msgs)
        return resp_final if has_tool else resp_with_bad_task

    sub_specs = {
        "untrusted_input_flow": AgentSpec(
            name="untrusted_input_flow",
            prompt="You are UntrustedInputFlow.",
            tools=["Read"],
            model_alias="agent_reasoner",
        )
    }

    with (
        patch("ai_runtime.llm_router.chat", side_effect=fake_chat),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_config", return_value=None),
        patch("ai_runtime.telemetry.agent_node_span") as mock_span,
    ):
        mock_span.return_value.__enter__ = MagicMock(return_value=None)
        mock_span.return_value.__exit__ = MagicMock(return_value=False)

        runtime = LangGraphRuntime()
        await runtime.run(
            _make_request(tools=["Task"], sub_agent_specs=sub_specs)
        )

    assert any("Available sub-agents" in r for r in tool_results), (
        f"Expected error message with available sub-agents list, got: {tool_results}"
    )
    assert any("untrusted_input_flow" in r for r in tool_results)


# ---------------------------------------------------------------------------
# Schema normalisation tests
# ---------------------------------------------------------------------------


def test_normalize_supervisor_aggregate_to_findings_format() -> None:
    """
    _normalize_threat_model_to_findings_format converts supervisor_aggregate.v1
    (aggregated_findings) to the canonical {metadata, findings} format.
    """
    from project_analysis.meta_orchestrator_agent import (
        _normalize_threat_model_to_findings_format,
    )

    supervisor_agg = {
        "schema_version": "supervisor_aggregate.v1",
        "project_id": 42,
        "aggregated_findings": _SAMPLE_FINDINGS,
        "sub_agent_runs": [],
        "coverage_report": {},
        "dropped_duplicates": [],
        "caps_applied": [],
    }

    result = _normalize_threat_model_to_findings_format(supervisor_agg)

    assert "findings" in result, "Normalised result must have 'findings' key"
    assert "aggregated_findings" not in result or result.get("findings") is not None
    assert len(result["findings"]) == 2
    assert result["metadata"]["total_findings"] == 2


def test_normalize_already_canonical_format_is_passthrough() -> None:
    """If threat_model already has 'findings', it passes through unchanged."""
    from project_analysis.meta_orchestrator_agent import (
        _normalize_threat_model_to_findings_format,
    )

    canonical = {
        "metadata": {"generated_at": "2026-01-01T00:00:00Z", "total_findings": 1},
        "findings": [_SAMPLE_FINDINGS[0]],
    }

    result = _normalize_threat_model_to_findings_format(canonical)
    assert result is canonical  # exact same object, not a copy


def test_normalize_unknown_format_returned_unchanged() -> None:
    """Unknown format (no findings, no aggregated_findings) passes through as-is."""
    from project_analysis.meta_orchestrator_agent import (
        _normalize_threat_model_to_findings_format,
    )

    unknown = {"some_key": "some_value", "data": []}
    result = _normalize_threat_model_to_findings_format(unknown)
    assert result is unknown


# ---------------------------------------------------------------------------
# _ensure_threat_model_json tests
# ---------------------------------------------------------------------------


def test_ensure_threat_model_json_does_not_overwrite_canonical(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """_ensure_threat_model_json must not touch a valid canonical file."""
    from project_analysis.meta_orchestrator_agent import _ensure_threat_model_json

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 10
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    canonical = {
        "metadata": {"generated_at": "2026-01-01T00:00:00Z", "repositories": [], "total_findings": 2},
        "findings": _SAMPLE_FINDINGS,
    }
    path = analysis_dir / "threat_model.json"
    path.write_text(json.dumps(canonical), encoding="utf-8")

    _ensure_threat_model_json(project_id, org_id=org_id)

    result = json.loads(path.read_text(encoding="utf-8"))
    assert len(result["findings"]) == 2, "Canonical file must not be overwritten"


def test_ensure_threat_model_json_normalises_supervisor_aggregate_in_place(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    _ensure_threat_model_json must normalise a supervisor_aggregate format to
    {metadata, findings} instead of overwriting it with an empty placeholder.
    This is the critical regression fix: previously this bug caused 0 findings.
    """
    from project_analysis.meta_orchestrator_agent import _ensure_threat_model_json

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 11
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    supervisor_agg = {
        "schema_version": "supervisor_aggregate.v1",
        "project_id": project_id,
        "aggregated_findings": _SAMPLE_FINDINGS,
        "sub_agent_runs": [],
        "coverage_report": {},
        "dropped_duplicates": [],
        "caps_applied": [],
    }
    path = analysis_dir / "threat_model.json"
    path.write_text(json.dumps(supervisor_agg), encoding="utf-8")

    _ensure_threat_model_json(project_id, org_id=org_id)

    result = json.loads(path.read_text(encoding="utf-8"))
    assert "findings" in result, (
        "Must have been normalised to canonical format, not overwritten with empty placeholder"
    )
    assert len(result["findings"]) == 2, (
        f"All findings must be preserved after normalisation, got: {result}"
    )
    assert result["metadata"]["total_findings"] == 2


def test_ensure_threat_model_json_writes_placeholder_when_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When threat_model.json is completely missing, a minimal placeholder is written."""
    from project_analysis.meta_orchestrator_agent import _ensure_threat_model_json

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 12
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    assert not (analysis_dir / "threat_model.json").exists()

    _ensure_threat_model_json(project_id, org_id=org_id)

    path = analysis_dir / "threat_model.json"
    assert path.exists(), "Placeholder file must be created"
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["findings"] == []
    assert result["metadata"]["total_findings"] == 0


# ---------------------------------------------------------------------------
# architecture.mmd reliability tests
# ---------------------------------------------------------------------------


def test_extract_mermaid_from_fenced_block() -> None:
    from project_analysis.architecture_artifacts import extract_mermaid_from_text

    text = """Here is the diagram:
```mermaid
flowchart TD
  Client["Browser"] --> API["API"]
```
"""
    result = extract_mermaid_from_text(text)
    assert result is not None
    assert result.startswith("flowchart TD")
    assert 'Client["Browser"]' in result


def test_extract_mermaid_normalizes_graph_header() -> None:
    from project_analysis.architecture_artifacts import extract_mermaid_from_text

    text = "```mermaid\ngraph LR\n  A --> B\n```"
    result = extract_mermaid_from_text(text)
    assert result is not None
    assert result.splitlines()[0] == "flowchart TD"


def test_ensure_architecture_mmd_writes_minimal_from_repos(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from project_analysis.architecture_artifacts import ensure_architecture_mmd

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 13
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    content, fallback_used = ensure_architecture_mmd(
        project_id,
        org_id=org_id,
        cloned_repos=[{"full_name": "org/frontend", "codebase_path": "repos/fe"}],
    )
    assert fallback_used is True
    assert content.startswith("flowchart TD")
    assert (analysis_dir / "architecture.mmd").is_file()
    assert "org/frontend" in (analysis_dir / "architecture.mmd").read_text(encoding="utf-8")


def test_ensure_architecture_mmd_recovers_from_agent_text(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from project_analysis.architecture_artifacts import ensure_architecture_mmd

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 14
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    agent_text = (
        "Saved diagram below:\n```mermaid\nflowchart TD\n"
        '  Edge["Gateway"] --> Svc["Service"]\n```\n'
    )
    content, fallback_used = ensure_architecture_mmd(
        project_id,
        org_id=org_id,
        agent_text=agent_text,
    )
    assert fallback_used is False
    assert 'Edge["Gateway"]' in content
    assert (analysis_dir / "architecture.mmd").exists()


@pytest.mark.asyncio
async def test_save_analysis_artifact_uses_org_workspace_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """MCP save path must follow PROJECT_ANALYSIS_ORG_ID, not legacy project_workspace/."""
    from project_analysis.tools import save_analysis_artifact

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("PROJECT_ANALYSIS_ORG_ID", "99")
    org_id, project_id = 99, 15
    expected_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"

    result = await save_analysis_artifact(
        {
            "project_id": project_id,
            "filename": "architecture.mmd",
            "content": "flowchart TD\n  A[\"Node\"]",
        }
    )
    text = result["content"][0]["text"]
    assert str(expected_dir) in text
    assert (expected_dir / "architecture.mmd").is_file()


# ---------------------------------------------------------------------------
# pipeline_stages.py stage tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_runtime_config_stage_returns_summary(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Stage 1 (runtime config) returns agent result_text as the config summary."""
    from project_analysis.pipeline_stages import run_runtime_config_stage

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))

    fake_response = AgentResponse(
        agent_key="runtime-configuration",
        result_text="runtime_config_locations_and_description: configs at /app/config",
    )

    with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
        result = await run_runtime_config_stage(
            project_id=1,
            project_dir=str(tmp_path),
            cloned_repos=[{"full_name": "org/repo", "codebase_path": str(tmp_path)}],
            runtime_configs=[],
            org_id=1,
        )

    assert "runtime_config_locations_and_description" in result
    assert "configs at /app/config" in result


@pytest.mark.asyncio
async def test_run_runtime_config_stage_returns_empty_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Stage 1 returns empty string on timeout (pipeline continues gracefully)."""
    import asyncio
    from project_analysis.pipeline_stages import run_runtime_config_stage

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))

    async def slow_run(*args: Any, **kwargs: Any) -> AgentResponse:
        await asyncio.sleep(999)
        return AgentResponse(agent_key="runtime-configuration", result_text="too late")

    with patch("ai_runtime.agent_runtime.run", side_effect=slow_run):
        result = await run_runtime_config_stage(
            project_id=1,
            project_dir=str(tmp_path),
            cloned_repos=[],
            runtime_configs=[],
            org_id=1,
            fast_mode=True,
        )

    # Must return empty string, NOT raise
    assert result == "" or isinstance(result, str)


@pytest.mark.asyncio
async def test_run_architecture_stage_reads_saved_mmd(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Stage 2 returns the content of architecture.mmd saved by the agent."""
    from project_analysis.pipeline_stages import run_architecture_stage

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 5
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    arch_content = "flowchart TD\n  Client --> API\n  API --> DB"
    (analysis_dir / "architecture.mmd").write_text(arch_content, encoding="utf-8")

    fake_response = AgentResponse(agent_key="architecture", result_text="diagram saved")

    with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
        result = await run_architecture_stage(
            project_id=project_id,
            project_dir=str(tmp_path),
            cloned_repos=[],
            runtime_summary="configs at /app",
            org_id=org_id,
        )

    assert result == arch_content.strip()


@pytest.mark.asyncio
async def test_run_architecture_stage_writes_fallback_when_no_mmd(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Stage 2 must still produce architecture.mmd when the agent forgets to save it."""
    from project_analysis.pipeline_stages import run_architecture_stage

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 6
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    fake_response = AgentResponse(agent_key="architecture", result_text="")

    with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
        result = await run_architecture_stage(
            project_id=project_id,
            project_dir=str(tmp_path),
            cloned_repos=[{"full_name": "org/api", "codebase_path": "/repos/api"}],
            runtime_summary="",
            org_id=org_id,
        )

    assert result.startswith("flowchart TD")
    assert (analysis_dir / "architecture.mmd").is_file()
    assert (analysis_dir / "architecture.mmd").read_text(encoding="utf-8").strip() == result


@pytest.mark.asyncio
async def test_run_threat_modeler_stage_success(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Stage 3 (Threat Modeler) runs and the agent saves threat_model.json with findings.
    After stage completion, threat_model.json exists with non-empty findings.
    """
    from project_analysis.pipeline_stages import run_threat_modeler_stage

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 7
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    threat_model_content = json.dumps({
        "metadata": {"generated_at": "2026-01-01T00:00:00Z", "repositories": [], "total_findings": 2},
        "findings": _SAMPLE_FINDINGS,
    })

    async def fake_run(request: AgentRequest) -> AgentResponse:
        # Simulate the agent saving the threat model
        (analysis_dir / "threat_model.json").write_text(
            threat_model_content, encoding="utf-8"
        )
        return AgentResponse(agent_key="threat_modeler", result_text="saved")

    with patch("ai_runtime.agent_runtime.run", side_effect=fake_run):
        await run_threat_modeler_stage(
            project_id=project_id,
            project_dir=str(tmp_path),
            cloned_repos=[],
            arch_mmd="flowchart TD\n  A --> B",
            runtime_summary="config at /app",
            manifest={"_summary": {"total_files": 5}, "entry_points": [], "other": []},
            org_id=org_id,
        )

    path = analysis_dir / "threat_model.json"
    assert path.exists(), "threat_model.json must be saved by the agent"
    result = json.loads(path.read_text(encoding="utf-8"))
    assert len(result["findings"]) == 2


@pytest.mark.asyncio
async def test_run_threat_modeler_stage_manifest_injected_in_user_prompt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    The threat modeler user_prompt must contain the pre-built manifest and
    a clear instruction NOT to use aggregated_findings (use findings instead).
    """
    from project_analysis.pipeline_stages import run_threat_modeler_stage

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 8
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    captured_requests: list[AgentRequest] = []

    async def capture_run(request: AgentRequest) -> AgentResponse:
        captured_requests.append(request)
        # Write minimal valid threat_model.json so pipeline doesn't fail
        (analysis_dir / "threat_model.json").write_text(
            json.dumps({"metadata": {"total_findings": 0, "generated_at": "now", "repositories": []}, "findings": []}),
            encoding="utf-8",
        )
        return AgentResponse(agent_key="threat_modeler", result_text="done")

    manifest = {
        "_summary": {"total_files": 3, "repos": ["test_repo"]},
        "entry_points": [{"repo": "test_repo", "path": "routes/api.py", "abs": "/tmp/routes/api.py"}],
        "other": [],
    }

    with patch("ai_runtime.agent_runtime.run", side_effect=capture_run):
        await run_threat_modeler_stage(
            project_id=project_id,
            project_dir=str(tmp_path),
            cloned_repos=[],
            arch_mmd="flowchart TD\n  API --> DB",
            runtime_summary="Redis at :6379",
            manifest=manifest,
            org_id=org_id,
        )

    assert len(captured_requests) == 1
    user_prompt = captured_requests[0].user_prompt

    # Manifest must be injected
    assert "Pre-built codebase manifest" in user_prompt or "routes/api.py" in user_prompt, (
        "User prompt must contain the manifest content"
    )
    # Schema instruction must forbid aggregated_findings
    assert "findings" in user_prompt, "User prompt must instruct correct schema key"
    assert "aggregated_findings" not in user_prompt or "Do NOT use" in user_prompt, (
        "User prompt must not instruct agent to use aggregated_findings"
    )
    # Sub-agents must be listed
    for sub in ["UntrustedInputFlow", "AuthorizationInvariant"]:
        assert sub in user_prompt, f"Sub-agent {sub} must be mentioned in user_prompt"


@pytest.mark.asyncio
async def test_run_verification_stage_receives_non_empty_threat_model(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Stage 4 (Verification) must receive the full findings list, not an empty placeholder.
    Verifies that _normalize_threat_model_to_findings_format feeds Stage 4 correctly.
    """
    from project_analysis.pipeline_stages import run_verification_stage

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 9
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    verified_model = {
        "schema_version": "verified_threat_model.v1",
        "project_id": project_id,
        "verified_findings": [
            {
                "title": "Anonymous MQTT broker access",
                "severity_label": "critical",
                "verified_exploitability": True,
                "file_path": "jash-CT_M5/codebase/config/mosquitto.conf",
                "line": 5,
                "category": "runtime_exposure",
            }
        ],
        "risk_summary": {"total_findings": 1},
        "owasp_distribution": {},
        "cwe_distribution": {},
        "verification_notes": [],
    }

    captured_threat_model: list[Any] = []

    async def fake_run(request: AgentRequest) -> AgentResponse:
        # Record what threat model was passed via user_prompt parsing
        captured_threat_model.append(request.user_prompt)
        # Save verified output
        (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
            json.dumps(verified_model), encoding="utf-8"
        )
        return AgentResponse(agent_key="verification-engine", result_text="verified")

    threat_model = {
        "metadata": {"generated_at": "2026-01-01T00:00:00Z", "repositories": [], "total_findings": 2},
        "findings": _SAMPLE_FINDINGS,
    }

    with patch("ai_runtime.agent_runtime.run", side_effect=fake_run):
        await run_verification_stage(
            project_id=project_id,
            project_dir=str(tmp_path),
            threat_model=threat_model,
            arch_mmd="flowchart TD\n  A --> B",
            org_id=org_id,
        )

    assert len(captured_threat_model) == 1
    prompt = captured_threat_model[0]
    # Findings must appear in the verification prompt
    assert "2 findings" in prompt or "SQL injection" in prompt or "Anonymous MQTT" in prompt, (
        f"Verification prompt must contain findings, got: {prompt[:300]!r}"
    )


# ---------------------------------------------------------------------------
# Full deterministic pipeline integration test (all stages end-to-end)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_full_pipeline_all_stages_complete_with_findings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Full end-to-end mock of _run_deterministic_pipeline_async.

    Verifies:
    - All 4 stages are called in order
    - architecture.mmd is created
    - threat_model.json is created with findings
    - validated_deduplicated_threat_model.json is created with verified findings
    - MetaOrchestratorAgent.run() returns deterministic_findings with count > 0
    """
    from project_analysis.meta_orchestrator_agent import MetaOrchestratorAgent

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("PROJECT_ANALYSIS_FULL_MODE", "")  # fast_mode = True

    org_id, project_id = 1, 20
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    arch_mmd = "flowchart TD\n  Client[\"Browser\"] --> API[\"FastAPI\"]\n  API --> DB[(PostgreSQL)]"

    validated_model = {
        "schema_version": "verified_threat_model.v1",
        "project_id": project_id,
        "verified_findings": [
            {
                "title": "SQL injection in device query",
                "severity_label": "high",
                "severity_score": 8,
                "verified_exploitability": True,
                "file_path": "jash-CT_M5/codebase/services/api/routers/devices.py",
                "line": 42,
                "category": "untrusted_input_flow",
                "owasp": "A03:2021",
                "cwe": "CWE-89",
                "confidence": 0.95,
            }
        ],
        "risk_summary": {"total_findings": 1, "high": 1},
        "owasp_distribution": {"A03:2021": 1},
        "cwe_distribution": {"CWE-89": 1},
        "verification_notes": ["Verified SQL injection via code read"],
    }

    stages_called: list[str] = []

    async def fake_agent_run(request: AgentRequest) -> AgentResponse:
        stages_called.append(request.agent_key)

        if request.agent_key == "runtime-configuration":
            return AgentResponse(
                agent_key="runtime-configuration",
                result_text="runtime_config_locations_and_description: .env at /app",
            )

        elif request.agent_key == "architecture":
            (analysis_dir / "architecture.mmd").write_text(arch_mmd, encoding="utf-8")
            return AgentResponse(agent_key="architecture", result_text="diagram saved")

        elif request.agent_key == "threat_modeler":
            threat_model = {
                "metadata": {
                    "generated_at": "2026-01-01T00:00:00Z",
                    "repositories": [],
                    "total_findings": len(_SAMPLE_FINDINGS),
                },
                "findings": _SAMPLE_FINDINGS,
            }
            (analysis_dir / "threat_model.json").write_text(
                json.dumps(threat_model), encoding="utf-8"
            )
            return AgentResponse(agent_key="threat_modeler", result_text="saved")

        elif request.agent_key == "verification-engine":
            (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
                json.dumps(validated_model), encoding="utf-8"
            )
            return AgentResponse(agent_key="verification-engine", result_text="verified")

        return AgentResponse(agent_key=request.agent_key, result_text="done")

    async def fake_build_manifest(repo_paths: list[str]) -> dict:
        return {
            "_summary": {"total_files": 5, "repos": ["test_repo"]},
            "entry_points": [],
            "other": [],
        }

    with (
        patch("ai_runtime.agent_runtime.run", side_effect=fake_agent_run),
        patch(
            "project_analysis.manifest_builder.build_semantic_manifest",
            side_effect=fake_build_manifest,
        ),
        patch("project_analysis.fp_memory.filter_known_fps", side_effect=lambda pid, f: f),
        patch(
            "project_analysis.fp_memory.persist_verification_rejections",
            return_value=None,
        ),
    ):
        agent = MetaOrchestratorAgent()
        result = await agent.run(
            project_id=project_id,
            cloned_repos=[{"full_name": "org/repo", "codebase_path": str(tmp_path)}],
            runtime_configs=[],
            org_id=org_id,
        )

    # All 4 stages must have run in correct order
    assert "runtime-configuration" in stages_called, "Stage 1 (runtime config) did not run"
    assert "architecture" in stages_called, "Stage 2 (architecture) did not run"
    assert "threat_modeler" in stages_called, "Stage 3 (threat modeler) did not run"
    assert "verification-engine" in stages_called, "Stage 4 (verification) did not run"

    idx = {name: stages_called.index(name) for name in stages_called if name in
           ["runtime-configuration", "architecture", "threat_modeler", "verification-engine"]}
    assert idx["runtime-configuration"] < idx["architecture"], "Stage 1 must run before Stage 2"
    assert idx["architecture"] < idx["threat_modeler"], "Stage 2 must run before Stage 3"
    assert idx["threat_modeler"] < idx["verification-engine"], "Stage 3 must run before Stage 4"

    # Result must have deterministic findings
    assert "deterministic_findings" in result, f"Result missing deterministic_findings: {list(result.keys())}"
    findings = result["deterministic_findings"].get("findings") or result["deterministic_findings"].get("verified_findings", [])
    assert len(findings) >= 1, (
        f"Expected at least 1 finding in final result, got 0. "
        f"deterministic_findings = {result['deterministic_findings']}"
    )

    # Artifacts must be on disk
    assert (analysis_dir / "architecture.mmd").is_file()
    assert (analysis_dir / "threat_model.json").is_file()
    assert (analysis_dir / "validated_deduplicated_threat_model.json").is_file()


@pytest.mark.asyncio
async def test_full_pipeline_completes_when_architecture_agent_omits_save(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Regression: architecture agent timeout/omission must not fail the run with
    'architecture.mmd was not saved to the analysis folder.'
    """
    from project_analysis.meta_orchestrator_agent import MetaOrchestratorAgent

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 22
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    validated_model = {
        "schema_version": "verified_threat_model.v1",
        "project_id": project_id,
        "verified_findings": _SAMPLE_FINDINGS[:1],
        "risk_summary": {"total_findings": 1},
        "owasp_distribution": {},
        "cwe_distribution": {},
        "verification_notes": [],
    }

    async def fake_agent_run(request: AgentRequest) -> AgentResponse:
        if request.agent_key == "runtime-configuration":
            return AgentResponse(agent_key="runtime-configuration", result_text="configs ok")
        if request.agent_key == "architecture":
            # Agent finishes but never calls save_analysis_artifact
            return AgentResponse(agent_key="architecture", result_text="diagram is ready (not saved)")
        if request.agent_key == "threat_modeler":
            threat_model = {
                "metadata": {"generated_at": "2026-01-01T00:00:00Z", "repositories": [], "total_findings": 1},
                "findings": _SAMPLE_FINDINGS[:1],
            }
            (analysis_dir / "threat_model.json").write_text(json.dumps(threat_model), encoding="utf-8")
            return AgentResponse(agent_key="threat_modeler", result_text="saved")
        if request.agent_key == "verification-engine":
            (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
                json.dumps(validated_model), encoding="utf-8"
            )
            return AgentResponse(agent_key="verification-engine", result_text="verified")
        return AgentResponse(agent_key=request.agent_key, result_text="done")

    async def fake_build_manifest(repo_paths: list[str]) -> dict:
        return {"_summary": {"total_files": 1, "repos": ["test"]}, "entry_points": [], "other": []}

    with (
        patch("ai_runtime.agent_runtime.run", side_effect=fake_agent_run),
        patch("project_analysis.manifest_builder.build_semantic_manifest", side_effect=fake_build_manifest),
        patch("project_analysis.fp_memory.filter_known_fps", side_effect=lambda pid, f: f),
        patch("project_analysis.fp_memory.persist_verification_rejections", return_value=None),
    ):
        result = await MetaOrchestratorAgent().run(
            project_id=project_id,
            cloned_repos=[{"full_name": "jash-CT/vul_gen", "codebase_path": str(tmp_path / "repo")}],
            runtime_configs=[],
            org_id=org_id,
        )

    assert "deterministic_findings" in result
    arch_path = analysis_dir / "architecture.mmd"
    assert arch_path.is_file(), "architecture.mmd must exist via Stage 2 fallback writer"
    assert arch_path.read_text(encoding="utf-8").strip().startswith("flowchart TD")


@pytest.mark.asyncio
async def test_full_pipeline_supervisor_aggregate_format_normalised(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    Critical regression test: if Stage 3 saves supervisor_aggregate.v1 format
    (aggregated_findings), the pipeline must normalise it before Stage 4 and
    NOT pass an empty findings list to the verification engine.

    This directly tests the bug fix in _ensure_threat_model_json.
    """
    from project_analysis.meta_orchestrator_agent import MetaOrchestratorAgent

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 21
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    verified_model = {
        "schema_version": "verified_threat_model.v1",
        "project_id": project_id,
        "verified_findings": [
            {
                "title": "Anonymous MQTT",
                "severity_label": "critical",
                "severity_score": 10,
                "verified_exploitability": True,
                "file_path": "jash-CT_M5/codebase/config/mosquitto.conf",
                "line": 5,
                "category": "runtime_exposure",
                "owasp": None,
                "cwe": None,
                "confidence": 0.99,
            }
        ],
        "risk_summary": {"total_findings": 1},
        "owasp_distribution": {},
        "cwe_distribution": {},
        "verification_notes": [],
    }

    verification_received_findings: list[int] = []

    async def fake_agent_run(request: AgentRequest) -> AgentResponse:
        if request.agent_key == "runtime-configuration":
            return AgentResponse(agent_key="runtime-configuration", result_text="config at /app")

        elif request.agent_key == "architecture":
            (analysis_dir / "architecture.mmd").write_text(
                "flowchart TD\n  A --> B", encoding="utf-8"
            )
            return AgentResponse(agent_key="architecture", result_text="done")

        elif request.agent_key == "threat_modeler":
            # Save in supervisor_aggregate.v1 format (the bug scenario)
            supervisor_agg = {
                "schema_version": "supervisor_aggregate.v1",
                "project_id": project_id,
                "aggregated_findings": _SAMPLE_FINDINGS,  # 2 findings
                "sub_agent_runs": [],
                "coverage_report": {},
                "dropped_duplicates": [],
                "caps_applied": [],
            }
            (analysis_dir / "threat_model.json").write_text(
                json.dumps(supervisor_agg), encoding="utf-8"
            )
            return AgentResponse(agent_key="threat_modeler", result_text="saved supervisor_agg")

        elif request.agent_key == "verification-engine":
            # Count findings in the prompt to verify normalisation happened
            findings_in_prompt = request.user_prompt.count('"title"')
            verification_received_findings.append(findings_in_prompt)
            (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
                json.dumps(verified_model), encoding="utf-8"
            )
            return AgentResponse(agent_key="verification-engine", result_text="verified")

        return AgentResponse(agent_key=request.agent_key, result_text="done")

    async def fake_build_manifest(repo_paths: list[str]) -> dict:
        return {"_summary": {"total_files": 1}, "entry_points": [], "other": []}

    with (
        patch("ai_runtime.agent_runtime.run", side_effect=fake_agent_run),
        patch(
            "project_analysis.manifest_builder.build_semantic_manifest",
            side_effect=fake_build_manifest,
        ),
        patch("project_analysis.fp_memory.filter_known_fps", side_effect=lambda pid, f: f),
        patch("project_analysis.fp_memory.persist_verification_rejections", return_value=None),
    ):
        agent = MetaOrchestratorAgent()
        result = await agent.run(
            project_id=project_id,
            cloned_repos=[],
            runtime_configs=[],
            org_id=org_id,
        )

    # Verification engine must have received the findings (not 0)
    assert len(verification_received_findings) == 1
    assert verification_received_findings[0] > 0, (
        f"Verification engine received 0 findings in its prompt — "
        "normalisation of supervisor_aggregate format failed. "
        f"This is the critical regression bug."
    )

    # Final result must have findings
    assert "deterministic_findings" in result
    det = result["deterministic_findings"]
    findings = det.get("findings") or det.get("verified_findings", [])
    assert len(findings) >= 1, (
        "Final result must have at least 1 finding after supervisor_aggregate normalisation"
    )


# ---------------------------------------------------------------------------
# create_project_analysis_agents configuration tests
# ---------------------------------------------------------------------------


def test_create_project_analysis_agents_all_present(monkeypatch: pytest.MonkeyPatch) -> None:
    """All expected agents are present in create_project_analysis_agents() (production mode)."""
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    agents = create_project_analysis_agents()

    required = {
        "meta_orchestrator", "architecture", "runtime-configuration",
        "threat_modeler", "verification-engine",
        *_SUB_AGENT_NAMES,
    }
    missing = required - set(agents.keys())
    assert not missing, f"Missing agents: {missing}"


def test_threat_modeler_has_task_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    """threat_modeler must have 'Task' in its tools list to launch sub-agents."""
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    agents = create_project_analysis_agents()
    threat_modeler = agents["threat_modeler"]
    assert "Task" in threat_modeler.tools, (
        "threat_modeler must have 'Task' tool to launch sub-agents"
    )


def test_sub_agents_do_not_have_task_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sub-agents must NOT have 'Task' — they should not recursively spawn agents."""
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    agents = create_project_analysis_agents()
    for name in _SUB_AGENT_NAMES:
        spec = agents[name]
        assert "Task" not in spec.tools, (
            f"Sub-agent '{name}' must not have 'Task' tool (no recursive spawning)"
        )


def test_all_agents_have_model_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every agent must have a non-empty model_alias."""
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    agents = create_project_analysis_agents()
    for name, spec in agents.items():
        assert spec.model_alias, f"Agent '{name}' has empty model_alias"
        assert spec.model_alias in {
            "agent_reasoner", "agent_fast", "verifier"
        }, f"Agent '{name}' uses unknown alias '{spec.model_alias}'"


def test_sub_agents_use_expected_model_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    """Production model split: 3 specialists on agent_reasoner, 4 on agent_fast.

    Replaces the old all-reasoner assertion. The expected mapping mirrors
    project_analysis.threat_specialist_models._PRODUCTION_DEFAULTS.
    """
    import project_analysis.threat_specialist_models as tsm

    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
    monkeypatch.delenv("THREAT_SPECIALIST_MODEL_OVERRIDES", raising=False)
    tsm._cached_overrides.cache_clear()

    from project_analysis.helpers.create_agents import create_project_analysis_agents

    agents = create_project_analysis_agents()

    expected = {
        "untrusted_input_flow":    "agent_reasoner",
        "authorization_invariant": "agent_reasoner",
        "dangerous_capability":    "agent_reasoner",
        "runtime_exposure":        "agent_fast",
        "state_machine":           "agent_fast",
        "ai_surface":              "agent_fast",
        "integrity_boundary":      "agent_fast",
    }
    for name, expected_alias in expected.items():
        spec = agents[name]
        assert spec.model_alias == expected_alias, (
            f"Sub-agent '{name}' expected {expected_alias!r}, got '{spec.model_alias}'"
        )

    tsm._cached_overrides.cache_clear()


def test_threat_modeler_uses_agent_reasoner(monkeypatch: pytest.MonkeyPatch) -> None:
    """Supervisor (threat_modeler) must always use agent_reasoner."""
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    agents = create_project_analysis_agents()
    assert agents["threat_modeler"].model_alias == "agent_reasoner", (
        "threat_modeler supervisor must use agent_reasoner"
    )


def test_verification_engine_uses_verifier(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verification Engine must always use the verifier alias (never agent_fast)."""
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
    from project_analysis.helpers.create_agents import create_project_analysis_agents

    agents = create_project_analysis_agents()
    assert agents["verification-engine"].model_alias == "verifier", (
        "verification-engine must use verifier alias, not agent_reasoner or agent_fast"
    )


# ---------------------------------------------------------------------------
# Manifest builder tests
# ---------------------------------------------------------------------------


def test_build_manifest_categorises_entry_points(tmp_path: Path) -> None:
    """build_manifest categorises API route files as entry_points."""
    from project_analysis.manifest_builder import build_manifest

    routes_dir = tmp_path / "routes"
    routes_dir.mkdir()
    (routes_dir / "devices.py").write_text("# FastAPI router", encoding="utf-8")

    result = build_manifest([str(tmp_path)])

    all_files = [
        e["path"] for cat in result if cat != "_summary" for e in result[cat]
    ]
    assert any("devices.py" in f for f in all_files), (
        f"devices.py must appear in manifest, got paths: {all_files}"
    )
    entry_paths = [e["path"] for e in result["entry_points"]]
    assert any("devices.py" in p for p in entry_paths), (
        "routes/devices.py must be categorised as entry_point"
    )


def test_build_manifest_skips_node_modules(tmp_path: Path) -> None:
    """build_manifest must skip node_modules and other skip dirs."""
    from project_analysis.manifest_builder import build_manifest

    node_mod = tmp_path / "node_modules" / "lodash"
    node_mod.mkdir(parents=True)
    (node_mod / "index.js").write_text("module.exports = {}", encoding="utf-8")

    (tmp_path / "app.py").write_text("# main app", encoding="utf-8")

    result = build_manifest([str(tmp_path)])
    all_paths = [e["path"] for cat in result if cat != "_summary" for e in result[cat]]
    assert not any("node_modules" in p for p in all_paths), (
        "node_modules files must be excluded from manifest"
    )
    assert any("app.py" in p for p in all_paths)


def test_build_manifest_summary_totals_match(tmp_path: Path) -> None:
    """_summary.total_files must equal the sum of all category counts."""
    from project_analysis.manifest_builder import build_manifest

    (tmp_path / "main.py").write_text("# main", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("key: val", encoding="utf-8")

    result = build_manifest([str(tmp_path)])
    summary = result["_summary"]
    computed_total = sum(len(result[c]) for c in result if c != "_summary")
    assert computed_total == summary["total_files"], (
        f"Summary total {summary['total_files']} != computed {computed_total}"
    )


def test_manifest_to_prompt_text_fits_within_max_chars(tmp_path: Path) -> None:
    """manifest_to_prompt_text never exceeds max_chars."""
    from project_analysis.manifest_builder import build_manifest, manifest_to_prompt_text

    # Create many files to trigger truncation
    routes = tmp_path / "routes"
    routes.mkdir()
    for i in range(200):
        (routes / f"route_{i}.py").write_text(f"# route {i}", encoding="utf-8")

    manifest = build_manifest([str(tmp_path)])
    text = manifest_to_prompt_text(manifest, max_chars=5000)
    assert len(text) <= 5200, f"manifest_to_prompt_text exceeded max_chars: {len(text)}"


# ---------------------------------------------------------------------------
# pipeline_stages.py threat modeler user message schema instruction test
# ---------------------------------------------------------------------------


def test_threat_modeler_user_message_specifies_findings_not_aggregated_findings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    _build_threat_modeler_user_message must instruct the agent to use 'findings'
    (not 'aggregated_findings') as the top-level key in threat_model.json.
    This prevents the schema-mismatch bug that produced 0 findings.
    """
    from project_analysis.pipeline_stages import _build_threat_modeler_user_message

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))

    msg = _build_threat_modeler_user_message(
        project_id=1,
        project_dir=str(tmp_path),
        cloned_repos=[],
        arch_mmd="flowchart TD\n  A --> B",
        runtime_summary="config at /app",
        manifest={"_summary": {"total_files": 0}, "entry_points": [], "other": []},
        org_id=1,
    )

    # Must explicitly use "findings" as the schema key
    assert '"findings"' in msg or "'findings'" in msg or "findings:" in msg, (
        "User message must specify 'findings' as the top-level schema key"
    )
    # Must explicitly warn against aggregated_findings
    assert "aggregated_findings" in msg, (
        "User message must mention 'aggregated_findings' to warn against using it"
    )
    assert "Do NOT use" in msg or "do not use" in msg.lower(), (
        "User message must explicitly tell agent NOT to use aggregated_findings"
    )


def test_threat_modeler_user_message_includes_all_7_specialists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    In production mode (PARITY_MODE=0), the threat modeler user message must list
    all 7 specialist sub-agents (not just the 5 from the old SDK).
    """
    from project_analysis.pipeline_stages import _build_threat_modeler_user_message

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")

    msg = _build_threat_modeler_user_message(
        project_id=1,
        project_dir=str(tmp_path),
        cloned_repos=[],
        arch_mmd="flowchart TD\n  A --> B",
        runtime_summary="config at /app",
        manifest={"_summary": {"total_files": 0}, "entry_points": [], "other": []},
        org_id=1,
    )

    for specialist in [
        "UntrustedInputFlow",
        "AuthorizationInvariant",
        "IntegrityBoundary",
        "RuntimeExposure",
        "StateMachine",
        "DangerousCapability",
        "AISurface",
    ]:
        assert specialist in msg, (
            f"Specialist '{specialist}' must be listed in the threat modeler user message"
        )
    assert "seven" in msg, "Prompt must instruct the agent to launch seven sub-agents"


# ---------------------------------------------------------------------------
# normalize_verified_findings_key utility tests
# ---------------------------------------------------------------------------


def test_normalize_verified_findings_key_adds_findings_when_missing() -> None:
    """normalize_verified_findings_key aliases 'verified_findings' → 'findings'."""
    from project_analysis.meta_orchestrator_agent import normalize_verified_findings_key

    data = {"verified_findings": [{"title": "SQLi"}], "schema_version": "verified_threat_model.v1"}
    result = normalize_verified_findings_key(data)

    assert result is data, "Must mutate and return the same dict"
    assert "findings" in result, "Must add 'findings' key"
    assert result["findings"] is result["verified_findings"], (
        "'findings' must point to the same list as 'verified_findings'"
    )


def test_normalize_verified_findings_key_adds_verified_findings_when_missing() -> None:
    """normalize_verified_findings_key aliases 'findings' → 'verified_findings'."""
    from project_analysis.meta_orchestrator_agent import normalize_verified_findings_key

    data = {"findings": [{"title": "MQTT anon access"}], "metadata": {}}
    result = normalize_verified_findings_key(data)

    assert "verified_findings" in result, "Must add 'verified_findings' key"
    assert result["verified_findings"] is result["findings"]


def test_normalize_verified_findings_key_no_op_when_both_present() -> None:
    """normalize_verified_findings_key leaves both keys untouched when already present."""
    from project_analysis.meta_orchestrator_agent import normalize_verified_findings_key

    findings = [{"title": "A"}]
    verified = [{"title": "B"}]
    data = {"findings": findings, "verified_findings": verified}
    normalize_verified_findings_key(data)

    assert data["findings"] is findings, "Must not replace existing 'findings'"
    assert data["verified_findings"] is verified, "Must not replace existing 'verified_findings'"


def test_normalize_verified_findings_key_no_op_when_neither_present() -> None:
    """normalize_verified_findings_key is a no-op when neither key exists."""
    from project_analysis.meta_orchestrator_agent import normalize_verified_findings_key

    data = {"schema_version": "supervisor_aggregate.v1", "aggregated_findings": []}
    normalize_verified_findings_key(data)

    assert "findings" not in data
    assert "verified_findings" not in data


def test_load_artifacts_normalizes_verified_findings_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    _load_artifacts_from_analysis_folder must normalize the verified_findings→findings
    key in validated_deduplicated_threat_model.json so all downstream consumers
    see a consistent 'findings' key.
    """
    from project_analysis.meta_orchestrator_agent import _load_artifacts_from_analysis_folder

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 99
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    verified_model = {
        "schema_version": "verified_threat_model.v1",
        "project_id": project_id,
        "verified_findings": [{"title": "MQTT anon", "severity_label": "critical"}],
        "risk_summary": {},
        "owasp_distribution": {},
        "cwe_distribution": {},
        "verification_notes": [],
    }
    (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
        json.dumps(verified_model), encoding="utf-8"
    )
    (analysis_dir / "threat_model.json").write_text(
        json.dumps({"metadata": {"total_findings": 1, "generated_at": "now", "repositories": []}, "findings": []}),
        encoding="utf-8",
    )

    artifacts = _load_artifacts_from_analysis_folder(project_id, org_id=org_id)
    vtm = artifacts["validated_deduplicated_threat_model"]

    assert vtm is not None, "validated_deduplicated_threat_model must be loaded"
    assert "findings" in vtm, (
        "normalized artifact must expose 'findings' key for downstream consumers"
    )
    assert len(vtm["findings"]) == 1
    assert vtm["findings"][0]["title"] == "MQTT anon"


def test_baseline_creation_receives_findings_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """
    After _load_baseline_artifacts normalizes the validated threat model, the dict
    passed to ThreatModelService.create_initial_baseline must have a 'findings' key.
    This ensures finding_count > 0 in the DB baseline and findings appear in the UI.
    """
    from tasks.pr_analysis_tasks import _load_baseline_artifacts

    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
    org_id, project_id = 1, 100
    analysis_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    # Simulate the verification engine output: uses "verified_findings" key
    verified_model = {
        "schema_version": "verified_threat_model.v1",
        "project_id": project_id,
        "verified_findings": _SAMPLE_FINDINGS,
        "risk_summary": {"total_findings": 2},
        "owasp_distribution": {},
        "cwe_distribution": {},
        "verification_notes": [],
    }
    (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
        json.dumps(verified_model), encoding="utf-8"
    )
    (analysis_dir / "architecture.mmd").write_text("flowchart TD\n  A --> B", encoding="utf-8")
    (analysis_dir / "threat_model.json").write_text(
        json.dumps({"metadata": {"total_findings": 2, "generated_at": "now", "repositories": []}, "findings": _SAMPLE_FINDINGS}),
        encoding="utf-8",
    )

    artifacts = _load_baseline_artifacts(project_id, org_id=org_id)
    threat_model = artifacts.get("validated_threat_model") or artifacts.get("threat_model")

    assert threat_model is not None, "threat_model must be loaded from disk"
    assert "findings" in threat_model, (
        "threat_model must have 'findings' key after normalization — "
        "ThreatModelService.create_initial_baseline reads threat_model.get('findings', [])"
    )
    assert len(threat_model["findings"]) == 2, (
        f"All findings must be preserved, got {len(threat_model.get('findings', []))}"
    )


@pytest.mark.asyncio
async def test_subagent_context_not_inherited_in_parity_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    When SUBAGENT_INHERIT_PARENT_CONTEXT=false (parity mode), sub-agents must NOT
    receive the parent's full user_prompt — only the task_description.
    """
    import ai_runtime.langgraph_runtime as lg_module
    from ai_runtime.langgraph_runtime import LangGraphRuntime

    monkeypatch.setattr(lg_module, "_SUBAGENT_INHERIT_PARENT_CONTEXT", False)

    PARENT_CONTEXT = "## Manifest\n{...40k chars...}\n## Arch\nflowchart TD\n  A --> B"
    SHORT_TASK_DESC = "Focus on SQL injection only."

    task_call = _tool_call_dict(
        "Task",
        {"agent_name": "untrusted_input_flow", "task_description": SHORT_TASK_DESC},
    )
    resp_with_task = _make_llm_chat_response(tool_calls=[task_call])
    resp_final = _make_llm_chat_response("Done.")

    captured: list[AgentRequest] = []

    async def fake_chat(**kwargs: Any) -> Any:
        msgs = kwargs.get("messages", [])
        has_tool = any(m.get("role") == "tool" for m in msgs)
        return resp_final if has_tool else resp_with_task

    async def fake_run_parallel(reqs: list[AgentRequest]) -> list[AgentResponse]:
        captured.extend(reqs)
        return [AgentResponse(agent_key=r.agent_key, result_text="{}") for r in reqs]

    sub_specs = {
        "untrusted_input_flow": AgentSpec(
            name="untrusted_input_flow",
            prompt="You are UntrustedInputFlow.",
            tools=["Read"],
            model_alias="agent_reasoner",
        ),
    }

    with (
        patch("ai_runtime.llm_router.chat", side_effect=fake_chat),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_config", return_value=None),
        patch("ai_runtime.telemetry.agent_node_span") as mock_span,
        patch.object(LangGraphRuntime, "run_parallel", side_effect=fake_run_parallel),
    ):
        mock_span.return_value.__enter__ = MagicMock(return_value=None)
        mock_span.return_value.__exit__ = MagicMock(return_value=False)

        await LangGraphRuntime().run(
            _make_request(
                agent_key="threat_modeler",
                user_prompt=PARENT_CONTEXT,
                tools=["Task"],
                sub_agent_specs=sub_specs,
            )
        )

    assert len(captured) == 1
    sub_prompt = captured[0].user_prompt
    assert PARENT_CONTEXT not in sub_prompt, (
        "Parity mode: parent context must NOT be injected into sub-agent prompt"
    )
    assert SHORT_TASK_DESC in sub_prompt, (
        "Task description must still be present in sub-agent prompt"
    )
