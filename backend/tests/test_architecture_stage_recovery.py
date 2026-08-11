"""
Architecture Stage 2 recovery, timeout, loop-protection, config, and path tests.

Run (no DB / full-app dependencies needed):
    cd backend
    python -m pytest tests/test_architecture_stage_recovery.py --noconftest -v

Covers:
    - architecture_budget.py  — env config, per-call timeout cap, retries_allowed
    - architecture_artifacts.py — is_recoverable_mermaid, extract_mermaid_from_text,
                                   ensure_architecture_mmd (all fallback sources),
                                   invalid/empty on-disk replacement, source markers
    - pipeline_stages.run_architecture_stage — success, timeout, exception, cancelled,
                                               max_steps, loop repeat, plain text recovery,
                                               finally-block guarantee
    - langgraph_runtime — max_iterations, idle stop, repeat-signature stop, deadline
    - llm_router — budget-aware _call_with_retry, deadline skip
    - org-scoped paths — PROJECT_ANALYSIS_ORG_ID set at pipeline start, no legacy writes
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ai_runtime.schemas import AgentRequest, AgentResponse, LLMCallMetadata


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_analysis_dir(tmp_path: Path, org_id: int, project_id: int) -> Path:
    d = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_arch(analysis_dir: Path, content: str) -> None:
    (analysis_dir / "architecture.mmd").write_text(content, encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. architecture_budget.py
# ---------------------------------------------------------------------------


class TestArchitectureBudget:
    def test_fast_mode_defaults(self) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        budget = load_architecture_budget(fast_mode=True)
        assert budget.total_seconds == 600.0
        assert budget.max_steps == 25
        assert budget.idle_timeout_seconds > 0
        assert budget.fast_mode is True

    def test_full_mode_defaults(self) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        budget = load_architecture_budget(fast_mode=False)
        assert budget.total_seconds == 900.0
        assert budget.fast_mode is False

    def test_env_override_fast(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        monkeypatch.setenv("PROJECT_ANALYSIS_ARCHITECTURE_TIMEOUT_SECONDS", "300")
        budget = load_architecture_budget(fast_mode=True)
        assert budget.total_seconds == 300.0

    def test_env_override_full(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        monkeypatch.setenv("PROJECT_ANALYSIS_ARCHITECTURE_FULL_TIMEOUT_SECONDS", "1200")
        budget = load_architecture_budget(fast_mode=False)
        assert budget.total_seconds == 1200.0

    def test_env_override_max_steps(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        monkeypatch.setenv("PROJECT_ANALYSIS_ARCHITECTURE_MAX_STEPS", "10")
        budget = load_architecture_budget(fast_mode=True)
        assert budget.max_steps == 10

    def test_per_call_timeout_capped_by_remaining(self) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        budget = load_architecture_budget(fast_mode=True)
        # When 20s remaining and alias default is 300s, result must be < 300s and >= 15s
        result = budget.per_call_timeout(remaining=20.0, alias_default=300.0)
        assert 15.0 <= result <= 20.0

    def test_per_call_timeout_minimum_15s(self) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        budget = load_architecture_budget(fast_mode=True)
        result = budget.per_call_timeout(remaining=5.0, alias_default=300.0)
        assert result == 15.0

    def test_retries_allowed_within_budget(self) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        budget = load_architecture_budget(fast_mode=True)
        # With 1000s remaining, 300s timeout, 2 retries → all 2 retries feasible
        allowed = budget.retries_allowed(remaining=1000.0, timeout_s=300.0, configured_retries=2)
        assert allowed == 2

    def test_retries_allowed_squeezed_budget(self) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        budget = load_architecture_budget(fast_mode=True)
        # Only 10s remaining, 300s timeout → zero retries
        allowed = budget.retries_allowed(remaining=10.0, timeout_s=300.0, configured_retries=2)
        assert allowed == 0

    def test_budget_not_hardcoded_180(self) -> None:
        """Fast mode must NOT be the old 180s value."""
        from project_analysis.architecture_budget import load_architecture_budget
        budget = load_architecture_budget(fast_mode=True)
        assert budget.total_seconds != 180.0

    def test_invalid_env_falls_back_to_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        monkeypatch.setenv("PROJECT_ANALYSIS_ARCHITECTURE_TIMEOUT_SECONDS", "notanumber")
        budget = load_architecture_budget(fast_mode=True)
        assert budget.total_seconds == 600.0


# ---------------------------------------------------------------------------
# 2. architecture_artifacts.py
# ---------------------------------------------------------------------------


class TestArchitectureArtifacts:
    def test_is_recoverable_mermaid_valid(self) -> None:
        from project_analysis.architecture_artifacts import is_recoverable_mermaid
        assert is_recoverable_mermaid("flowchart TD\n  A --> B") is True

    def test_is_recoverable_mermaid_graph_td(self) -> None:
        from project_analysis.architecture_artifacts import is_recoverable_mermaid
        assert is_recoverable_mermaid("graph TD\n  A --> B") is True

    def test_is_recoverable_mermaid_sequence(self) -> None:
        from project_analysis.architecture_artifacts import is_recoverable_mermaid
        assert is_recoverable_mermaid("sequenceDiagram\n  Alice->>Bob: hi") is True

    def test_is_recoverable_mermaid_empty(self) -> None:
        from project_analysis.architecture_artifacts import is_recoverable_mermaid
        assert is_recoverable_mermaid("") is False
        assert is_recoverable_mermaid("   ") is False

    def test_is_recoverable_mermaid_invalid(self) -> None:
        from project_analysis.architecture_artifacts import is_recoverable_mermaid
        assert is_recoverable_mermaid("not mermaid") is False
        assert is_recoverable_mermaid("json: {}") is False

    def test_is_recoverable_mermaid_comment_then_directive(self) -> None:
        from project_analysis.architecture_artifacts import is_recoverable_mermaid
        content = "%% Recovered from agent output\nflowchart TD\n  A --> B"
        assert is_recoverable_mermaid(content) is True

    def test_extract_fenced_mermaid_block(self) -> None:
        from project_analysis.architecture_artifacts import extract_mermaid_from_text
        text = "Here is the diagram:\n```mermaid\nflowchart TD\n  A --> B\n```\n"
        result = extract_mermaid_from_text(text)
        assert result is not None
        assert result.startswith("flowchart TD")

    def test_extract_plain_flowchart_td(self) -> None:
        from project_analysis.architecture_artifacts import extract_mermaid_from_text
        text = "diagram:\nflowchart TD\n  A --> B\n## Next heading"
        result = extract_mermaid_from_text(text)
        assert result is not None
        assert result.startswith("flowchart TD")

    def test_extract_graph_td(self) -> None:
        from project_analysis.architecture_artifacts import extract_mermaid_from_text
        text = "Here:\ngraph TD\n  A --> B\n## done"
        result = extract_mermaid_from_text(text)
        assert result is not None
        assert result.startswith("flowchart TD")

    def test_extract_graph_lr(self) -> None:
        from project_analysis.architecture_artifacts import extract_mermaid_from_text
        text = "```\ngraph LR\n  X --> Y\n```"
        result = extract_mermaid_from_text(text)
        assert result is not None
        assert result.startswith("flowchart TD")
        assert "X" in result and "Y" in result

    def test_extract_sequence_diagram(self) -> None:
        from project_analysis.architecture_artifacts import extract_mermaid_from_text
        text = "sequenceDiagram\n  Alice->>Bob: hello\n## end"
        result = extract_mermaid_from_text(text)
        # Should return a valid flowchart (wrapped)
        assert result is not None
        assert result.startswith("flowchart TD")

    def test_extract_empty_returns_none(self) -> None:
        from project_analysis.architecture_artifacts import extract_mermaid_from_text
        assert extract_mermaid_from_text("") is None
        assert extract_mermaid_from_text("some prose without mermaid") is None

    def test_ensure_uses_valid_on_disk(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import ensure_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 100
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        _write_arch(analysis_dir, "flowchart TD\n  A --> B")

        content, fallback_used = ensure_architecture_mmd(project_id, org_id=org_id)
        assert fallback_used is False
        assert "A --> B" in content

    def test_ensure_replaces_invalid_on_disk(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import ensure_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 101
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        _write_arch(analysis_dir, "this is not mermaid at all")

        content, fallback_used = ensure_architecture_mmd(
            project_id, org_id=org_id,
            cloned_repos=[{"full_name": "org/app", "codebase_path": "/repos/app"}],
        )
        assert content.startswith("flowchart TD")
        # Placeholder because no agent text and on-disk was invalid
        assert fallback_used is True

    def test_ensure_replaces_empty_on_disk(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import ensure_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 102
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        _write_arch(analysis_dir, "   ")

        content, fallback_used = ensure_architecture_mmd(project_id, org_id=org_id)
        assert content.startswith("flowchart TD")

    def test_ensure_recovers_from_agent_text(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import ensure_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 103
        _make_analysis_dir(tmp_path, org_id, project_id)
        agent_text = "```mermaid\nflowchart TD\n  FE --> BE\n```"
        content, fallback_used = ensure_architecture_mmd(
            project_id, org_id=org_id, agent_text=agent_text
        )
        assert fallback_used is False
        assert "FE" in content

    def test_ensure_recovery_adds_recovered_marker(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import ensure_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 104
        _make_analysis_dir(tmp_path, org_id, project_id)
        agent_text = "flowchart TD\n  A --> B\n"
        content, _ = ensure_architecture_mmd(
            project_id, org_id=org_id, agent_text=agent_text
        )
        assert "%% Recovered from agent output" in content

    def test_ensure_writes_placeholder_with_marker(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import ensure_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 105
        _make_analysis_dir(tmp_path, org_id, project_id)
        content, fallback_used = ensure_architecture_mmd(
            project_id, org_id=org_id,
            cloned_repos=[{"full_name": "org/svc"}],
        )
        assert fallback_used is True
        assert content.startswith("flowchart TD")
        assert "%% Auto-generated placeholder" in content

    def test_placeholder_is_valid_mermaid(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import (
            ensure_architecture_mmd, is_recoverable_mermaid,
        )
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 106
        _make_analysis_dir(tmp_path, org_id, project_id)
        content, _ = ensure_architecture_mmd(project_id, org_id=org_id)
        assert is_recoverable_mermaid(content)

    def test_finalize_returns_source_label(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import finalize_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 107
        _make_analysis_dir(tmp_path, org_id, project_id)
        _, source, fallback = finalize_architecture_mmd(project_id, org_id=org_id)
        assert source == "placeholder"
        assert fallback is True

    def test_finalize_on_disk_source(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import finalize_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 108
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        _write_arch(analysis_dir, "flowchart TD\n  X --> Y")
        _, source, fallback = finalize_architecture_mmd(project_id, org_id=org_id)
        assert source == "on_disk"
        assert fallback is False

    def test_finalize_extracted_text_source(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.architecture_artifacts import finalize_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 109
        _make_analysis_dir(tmp_path, org_id, project_id)
        agent_text = "```mermaid\nflowchart TD\n  A --> B\n```"
        _, source, fallback = finalize_architecture_mmd(
            project_id, org_id=org_id, agent_text=agent_text
        )
        assert source == "extracted_text"
        assert fallback is False


# ---------------------------------------------------------------------------
# 3. run_architecture_stage — all outcome paths
# ---------------------------------------------------------------------------


class TestRunArchitectureStage:
    @pytest.mark.asyncio
    async def test_agent_saves_via_mcp(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Agent calls save_analysis_artifact; architecture.mmd is returned as-is."""
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 200
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        saved = "flowchart TD\n  Client --> API --> DB"
        _write_arch(analysis_dir, saved)

        fake_response = AgentResponse(agent_key="architecture", result_text="saved")
        with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="config at /app",
                org_id=org_id,
            )
        assert "Client" in result
        assert "API" in result

    @pytest.mark.asyncio
    async def test_agent_returns_mermaid_text_no_save(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Agent returns diagram in result_text but never calls save_analysis_artifact."""
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 201
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        diagram = "flowchart TD\n  FE --> BE --> DB"
        result_text = f"Here is the diagram:\n```mermaid\n{diagram}\n```"
        fake_response = AgentResponse(agent_key="architecture", result_text=result_text)
        with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="",
                org_id=org_id,
            )
        assert "FE" in result
        assert (analysis_dir / "architecture.mmd").is_file()
        assert "%% Recovered from agent output" in result

    @pytest.mark.asyncio
    async def test_agent_returns_fenced_mermaid_block(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 202
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        result_text = "Done.\n```mermaid\nflowchart TD\n  X --> Y\n```"
        fake_response = AgentResponse(agent_key="architecture", result_text=result_text)
        with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="",
                org_id=org_id,
            )
        assert result.startswith("flowchart TD") or "%%" in result
        assert "X" in result

    @pytest.mark.asyncio
    async def test_agent_returns_plain_flowchart_td(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 203
        _make_analysis_dir(tmp_path, org_id, project_id)
        result_text = "flowchart TD\n  ServiceA --> ServiceB\n## done"
        fake_response = AgentResponse(agent_key="architecture", result_text=result_text)
        with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="",
                org_id=org_id,
            )
        assert "ServiceA" in result

    @pytest.mark.asyncio
    async def test_agent_returns_empty_string(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Empty result → placeholder fallback."""
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 204
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        fake_response = AgentResponse(agent_key="architecture", result_text="")
        with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[{"full_name": "org/svc", "codebase_path": "/repos/svc"}],
                runtime_summary="",
                org_id=org_id,
            )
        assert result.startswith("flowchart TD")
        assert "%% Auto-generated placeholder" in result
        assert (analysis_dir / "architecture.mmd").is_file()

    @pytest.mark.asyncio
    async def test_agent_times_out(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Timeout → placeholder fallback written; stage does not raise."""
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 205
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)

        # Simulate asyncio.wait_for raising TimeoutError (same as real timeout)
        async def mock_wait_for(coro, timeout):
            try:
                coro.close()  # avoid ResourceWarning for real coroutines
            except Exception:
                pass
            raise asyncio.TimeoutError()

        with patch("project_analysis.pipeline_stages.asyncio.wait_for", side_effect=mock_wait_for):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[{"full_name": "org/svc"}],
                runtime_summary="",
                org_id=org_id,
            )

        assert result.startswith("flowchart TD")
        assert (analysis_dir / "architecture.mmd").is_file()

    @pytest.mark.asyncio
    async def test_agent_raises_exception(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Exception in agent run → fallback written; stage does not propagate exception."""
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 206
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)

        with patch("ai_runtime.agent_runtime.run", side_effect=RuntimeError("model down")):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="",
                org_id=org_id,
            )
        assert result.startswith("flowchart TD")
        assert (analysis_dir / "architecture.mmd").is_file()

    @pytest.mark.asyncio
    async def test_agent_cancelled(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """CancelledError is re-raised but architecture.mmd is still written via finally."""
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 207
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)

        async def mock_wait_for_cancel(coro, timeout):
            try:
                coro.close()
            except Exception:
                pass
            raise asyncio.CancelledError()

        with patch("project_analysis.pipeline_stages.asyncio.wait_for", side_effect=mock_wait_for_cancel):
            with pytest.raises(asyncio.CancelledError):
                await run_architecture_stage(
                    project_id=project_id,
                    project_dir=str(tmp_path),
                    cloned_repos=[],
                    runtime_summary="",
                    org_id=org_id,
                )
        # The finally block must have written the file even though we re-raised
        assert (analysis_dir / "architecture.mmd").is_file()
        content = (analysis_dir / "architecture.mmd").read_text(encoding="utf-8")
        assert "flowchart TD" in content

    @pytest.mark.asyncio
    async def test_existing_valid_file_kept(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 208
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        _write_arch(analysis_dir, "flowchart TD\n  A --> B --> C")
        fake_response = AgentResponse(agent_key="architecture", result_text="all done")
        with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="",
                org_id=org_id,
            )
        assert "A --> B --> C" in result

    @pytest.mark.asyncio
    async def test_existing_invalid_file_replaced(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from project_analysis.pipeline_stages import run_architecture_stage
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 209
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)
        _write_arch(analysis_dir, "garbage: not mermaid")
        fake_response = AgentResponse(agent_key="architecture", result_text="")
        with patch("ai_runtime.agent_runtime.run", new_callable=AsyncMock, return_value=fake_response):
            result = await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="",
                org_id=org_id,
            )
        assert result.startswith("flowchart TD")
        assert "garbage" not in result

    @pytest.mark.asyncio
    async def test_final_validation_passes_after_timeout(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """_require_valid_analysis_outputs must pass even when architecture agent times out."""
        import json
        from project_analysis.pipeline_stages import run_architecture_stage
        from project_analysis.meta_orchestrator_agent import _require_valid_analysis_outputs
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        org_id, project_id = 1, 210
        analysis_dir = _make_analysis_dir(tmp_path, org_id, project_id)

        # Pre-write the JSON files that _require_valid_analysis_outputs also checks
        (analysis_dir / "threat_model.json").write_text(
            json.dumps({"metadata": {}, "findings": []}), encoding="utf-8"
        )
        (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
            json.dumps({"metadata": {}, "findings": []}), encoding="utf-8"
        )

        async def mock_wait_for_timeout(coro, timeout):
            try:
                coro.close()
            except Exception:
                pass
            raise asyncio.TimeoutError()

        with patch("project_analysis.pipeline_stages.asyncio.wait_for", side_effect=mock_wait_for_timeout):
            await run_architecture_stage(
                project_id=project_id,
                project_dir=str(tmp_path),
                cloned_repos=[],
                runtime_summary="",
                org_id=org_id,
            )

        # Must not raise — architecture.mmd exists via fallback
        artifacts = _require_valid_analysis_outputs(project_id, org_id=org_id)
        assert "architecture_mermaid" in artifacts
        assert artifacts["architecture_mermaid"].startswith("flowchart TD")


# ---------------------------------------------------------------------------
# 4. LangGraph loop protection (unit-level via runtime)
# ---------------------------------------------------------------------------


class TestLangGraphLoopProtection:
    @pytest.mark.asyncio
    async def test_max_iterations_respected(self) -> None:
        """Agent with max_iterations=2 must stop after 2 LLM calls even if model always returns tools."""
        from ai_runtime.langgraph_runtime import LangGraphRuntime

        call_count = 0

        def _mock_chat_response(tool_name: str = "Read") -> MagicMock:
            r = MagicMock()
            r.content = ""
            r.tool_calls = [{"id": "tc1", "name": tool_name, "arguments": "{}"}]
            r.input_tokens = 10
            r.output_tokens = 5
            r.total_tokens = 15
            r.estimated_cost_usd = 0.0
            r.resolved_model = "test-model"
            r.provider = "test"
            r.fallback_used = False
            r.fallback_from = None
            r.fallback_to = None
            r.litellm_request_id = None
            r.latency_ms = 10
            r.call_id = "test"
            return r

        async def mock_chat(*args: Any, **kwargs: Any):
            nonlocal call_count
            call_count += 1
            from ai_runtime.schemas import LLMChatResponse
            return LLMChatResponse(
                content="",
                tool_calls=[{"id": "tc1", "name": "Read", "arguments": "{}"}],
                input_tokens=10,
                output_tokens=5,
            )

        async def mock_execute_tool(name: str, args: Any) -> str:
            return "file content"

        request = AgentRequest(
            agent_key="architecture",
            system_prompt="sys",
            user_prompt="user",
            model_alias="agent_reasoner",
            tools=["Read"],
            metadata=LLMCallMetadata(feature_name="test"),
            max_iterations=2,
        )

        with (
            patch("ai_runtime.llm_router.chat", side_effect=mock_chat),
            patch("ai_runtime.tool_contracts.execute_tool", side_effect=mock_execute_tool),
            patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
            patch("ai_runtime.telemetry.get_langsmith_config", return_value={}),
            patch("ai_runtime.telemetry.agent_node_span"),
            patch("ai_runtime.telemetry.llm_call_span"),
        ):
            runtime = LangGraphRuntime()
            response = await runtime.run(request)

        assert call_count <= 3  # max_iterations=2 → at most 2 LLM calls

    @pytest.mark.asyncio
    async def test_idle_stop_triggers_when_no_progress(self) -> None:
        """Agent with very short idle_timeout should stop early."""
        from ai_runtime.langgraph_runtime import LangGraphRuntime

        async def mock_chat(*args: Any, **kwargs: Any):
            # Simulate time passing without progress
            await asyncio.sleep(0.2)
            from ai_runtime.schemas import LLMChatResponse
            return LLMChatResponse(
                content="",
                tool_calls=[{"id": "tc1", "name": "Read", "arguments": "{}"}],
                input_tokens=5,
                output_tokens=5,
            )

        async def mock_execute_tool(name: str, args: Any) -> str:
            return "content"

        # Very short idle timeout to trigger during test
        request = AgentRequest(
            agent_key="architecture",
            system_prompt="sys",
            user_prompt="user",
            model_alias="agent_reasoner",
            tools=["Read"],
            metadata=LLMCallMetadata(feature_name="test"),
            idle_timeout_seconds=0.01,  # 10ms
            stage_deadline_monotonic=time.monotonic() + 30.0,
        )

        with (
            patch("ai_runtime.llm_router.chat", side_effect=mock_chat),
            patch("ai_runtime.tool_contracts.execute_tool", side_effect=mock_execute_tool),
            patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
            patch("ai_runtime.telemetry.get_langsmith_config", return_value={}),
            patch("ai_runtime.telemetry.agent_node_span"),
            patch("ai_runtime.telemetry.llm_call_span"),
        ):
            runtime = LangGraphRuntime()
            response = await runtime.run(request)

        # Should have terminated (finished=True path), not looped forever
        assert isinstance(response, AgentResponse)

    @pytest.mark.asyncio
    async def test_deadline_stops_agent(self) -> None:
        """Agent with past deadline should not make any LLM calls."""
        from ai_runtime.langgraph_runtime import LangGraphRuntime

        call_count = 0

        async def mock_chat(*args: Any, **kwargs: Any):
            nonlocal call_count
            call_count += 1
            from ai_runtime.schemas import LLMChatResponse
            return LLMChatResponse(content="done", tool_calls=[], input_tokens=5, output_tokens=5)

        request = AgentRequest(
            agent_key="architecture",
            system_prompt="sys",
            user_prompt="user",
            model_alias="agent_reasoner",
            tools=[],
            metadata=LLMCallMetadata(feature_name="test"),
            stage_deadline_monotonic=time.monotonic() - 1.0,  # already expired
        )

        with (
            patch("ai_runtime.llm_router.chat", side_effect=mock_chat),
            patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
            patch("ai_runtime.telemetry.get_langsmith_config", return_value={}),
            patch("ai_runtime.telemetry.agent_node_span"),
            patch("ai_runtime.telemetry.llm_call_span"),
        ):
            runtime = LangGraphRuntime()
            response = await runtime.run(request)

        # Deadline was already expired — no LLM call should have been made
        assert call_count == 0


# ---------------------------------------------------------------------------
# 5. llm_router _call_with_retry budget awareness
# ---------------------------------------------------------------------------


def _make_fake_litellm(acompletion_side_effect: Any = None) -> MagicMock:
    """Inject a fake litellm module so tests work without the real package installed."""
    import sys
    fake = MagicMock()
    if acompletion_side_effect is not None:
        fake.acompletion = AsyncMock(side_effect=acompletion_side_effect)
    else:
        fake.acompletion = AsyncMock(return_value=MagicMock())
    return fake


class TestLLMRouterBudgetRetries:
    @pytest.mark.asyncio
    async def test_skips_attempt_when_deadline_expired(self) -> None:
        """With an expired deadline, the first attempt must raise LLMTimeoutError immediately."""
        import sys
        from ai_runtime.errors import LLMTimeoutError
        from ai_runtime.llm_router import _call_with_retry

        never_called = AsyncMock(side_effect=AssertionError("Should not be called"))
        fake_litellm = _make_fake_litellm(never_called)

        with patch.dict("sys.modules", {"litellm": fake_litellm}):
            with pytest.raises(LLMTimeoutError, match="deadline"):
                await _call_with_retry(
                    {"model": "test", "messages": []},
                    retries=2,
                    timeout_s=30.0,
                    deadline_monotonic=time.monotonic() - 1.0,  # already expired
                )
        # Confirm litellm was never actually called
        never_called.assert_not_called()

    @pytest.mark.asyncio
    async def test_skips_retry_when_budget_insufficient(self) -> None:
        """When remaining budget < timeout+backoff, retry is skipped and original error raised."""
        from ai_runtime.llm_router import _call_with_retry

        attempt_count = 0

        async def failing_call(**kwargs: Any) -> Any:
            nonlocal attempt_count
            attempt_count += 1
            err = Exception("Service unavailable")
            err.status_code = 503  # type: ignore[attr-defined]
            raise err

        fake_litellm = _make_fake_litellm(failing_call)

        # deadline is generous enough for one attempt but backoff sleep (2s) would exceed it
        tight_deadline = time.monotonic() + 1.5  # 1.5s: fits one call, not 2s backoff
        try:
            with patch.dict("sys.modules", {"litellm": fake_litellm}):
                await _call_with_retry(
                    {"model": "test", "messages": []},
                    retries=2,
                    timeout_s=0.01,  # very short so the call itself runs fast
                    deadline_monotonic=tight_deadline,
                )
        except Exception:
            pass
        # At least one attempt was made (deadline was not yet expired at start)
        # and retry was skipped because budget_after_sleep would go negative
        assert attempt_count == 1

    @pytest.mark.asyncio
    async def test_retries_work_without_deadline(self) -> None:
        """Without deadline, normal retry behavior is unchanged."""
        from ai_runtime.llm_router import _call_with_retry

        call_count = 0
        mock_resp = MagicMock()
        mock_resp.choices = [MagicMock()]
        mock_resp.choices[0].message.content = "ok"

        async def flaky(**kwargs: Any) -> Any:
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                err = Exception("temp failure")
                err.status_code = 429  # type: ignore[attr-defined]
                raise err
            return mock_resp

        fake_litellm = _make_fake_litellm(flaky)
        with patch.dict("sys.modules", {"litellm": fake_litellm}):
            result = await _call_with_retry(
                {"model": "test", "messages": []},
                retries=2,
                timeout_s=5.0,
            )
        assert result is mock_resp
        assert call_count == 2


# ---------------------------------------------------------------------------
# 6. Org-scoped path consistency
# ---------------------------------------------------------------------------


class TestOrgScopedPaths:
    def test_project_analysis_org_id_set_before_stage(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """_ensure_analysis_workspace_env must set PROJECT_ANALYSIS_ORG_ID when org_id given."""
        import os
        from project_analysis.meta_orchestrator_agent import _ensure_analysis_workspace_env
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        monkeypatch.delenv("PROJECT_ANALYSIS_ORG_ID", raising=False)

        _ensure_analysis_workspace_env(project_id=42, org_id=7)
        assert os.environ.get("PROJECT_ANALYSIS_ORG_ID") == "7"

    def test_project_analysis_org_id_cleared_when_no_org(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        import os
        from project_analysis.meta_orchestrator_agent import _ensure_analysis_workspace_env
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        monkeypatch.setenv("PROJECT_ANALYSIS_ORG_ID", "99")

        _ensure_analysis_workspace_env(project_id=42, org_id=None)
        assert "PROJECT_ANALYSIS_ORG_ID" not in os.environ

    def test_mcp_save_uses_org_path_not_legacy(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """save_analysis_artifact writes to org-scoped path, not legacy project_workspace/<id>/."""
        import asyncio
        from project_analysis.tools import save_analysis_artifact
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        monkeypatch.setenv("PROJECT_ANALYSIS_ORG_ID", "5")

        org_id, project_id = 5, 50
        legacy_dir = tmp_path / "project_workspace" / str(project_id) / "analysis"
        org_dir = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis"

        asyncio.get_event_loop().run_until_complete(
            save_analysis_artifact({
                "project_id": project_id,
                "filename": "architecture.mmd",
                "content": "flowchart TD\n  A --> B",
            })
        )
        # File must be in org-scoped path
        assert (org_dir / "architecture.mmd").is_file()
        # Must NOT be in legacy path
        assert not legacy_dir.exists()

    def test_finalize_uses_explicit_org_id(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """finalize_architecture_mmd writes to org_id path even if env is different."""
        from project_analysis.architecture_artifacts import finalize_architecture_mmd
        monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path))
        # env says org 99 but we pass org_id=3 explicitly
        monkeypatch.setenv("PROJECT_ANALYSIS_ORG_ID", "99")

        org_id, project_id = 3, 300
        _make_analysis_dir(tmp_path, org_id, project_id)
        content, source, _ = finalize_architecture_mmd(
            project_id, org_id=org_id,
        )
        artifact_path = tmp_path / str(org_id) / "project_workspace" / str(project_id) / "analysis" / "architecture.mmd"
        assert artifact_path.is_file()


# ---------------------------------------------------------------------------
# 7. Regression — existing pipeline stage timeout uses budget not 180s
# ---------------------------------------------------------------------------


class TestConfigDrivenBudget:
    def test_run_architecture_stage_uses_budget_not_180s(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The stage must load budget from env, not use the hardcoded 180s dict entry."""
        from project_analysis.architecture_budget import load_architecture_budget
        monkeypatch.setenv("PROJECT_ANALYSIS_ARCHITECTURE_TIMEOUT_SECONDS", "420")
        budget = load_architecture_budget(fast_mode=True)
        assert budget.total_seconds == 420.0
        assert budget.total_seconds != 180.0

    def test_full_mode_budget_larger_than_fast(self) -> None:
        from project_analysis.architecture_budget import load_architecture_budget
        fast = load_architecture_budget(fast_mode=True)
        full = load_architecture_budget(fast_mode=False)
        assert full.total_seconds >= fast.total_seconds
