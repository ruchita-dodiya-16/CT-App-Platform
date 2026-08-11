"""Regression and integration tests: AutoFix VFS source reading and zero-clone mode.

Tests cover:
  - Legacy: resolve_source_path falls back to VFS materializer (unchanged)
  - Engine uses VFS source reader for _process_finding without local clone
  - Codemod receives correct content from VFS-sourced temp file
  - LLM repair loop receives VFS-read file_content
  - Validation runs against VFS-sourced temp file
  - Patch paths remain repo-relative and valid for PR path generation
  - source_origin appears in result metadata
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.models import Tier


# ---------------------------------------------------------------------------
# Legacy test (unchanged): _resolve_source_path materializer fallback
# ---------------------------------------------------------------------------

def test_resolve_source_path_uses_vfs_materializer(tmp_path: Path, monkeypatch) -> None:
    """_resolve_source_path falls back to materializer when local path absent."""
    monkeypatch.setenv("PROJECT_ANALYSIS_PROJECT_ROOT", str(tmp_path))
    materialized = tmp_path / "repos" / "jash-CT" / "M1" / "codebase" / "src" / "auth.ts"
    materialized.parent.mkdir(parents=True, exist_ok=True)
    materialized.write_text("export const auth = 1;\n", encoding="utf-8")

    engine = AutoFixEngine(project_id=55, enable_ai_reasoner=False)
    finding = {
        "locations": [{"file": "jash-CT/M1/codebase/src/auth.ts", "lines": "1-1"}],
    }

    with patch(
        "project_analysis.Auto.vfs_source_materializer.materialize_single_source_sync",
        return_value=materialized,
    ):
        resolved = engine._resolve_source_path(finding)

    assert resolved == materialized


# ---------------------------------------------------------------------------
# Helper: build a fake VFS context + service
# ---------------------------------------------------------------------------

def _make_vfs_mocks(file_contents: dict[str, str]):
    """Return (context_mock, svc_mock) that serve *file_contents* as {path: text}."""
    session = MagicMock()
    context = MagicMock()
    context.get_session.return_value = session

    async def _fake_read(_session, path):
        if path in file_contents:
            return file_contents[path]
        raise FileNotFoundError(f"not found: {path}")

    svc = MagicMock()
    svc.read_file = AsyncMock(side_effect=_fake_read)

    async def _fake_batch(_session, paths):
        return {p: file_contents[p] for p in paths if p in file_contents}

    svc.read_files_batch = AsyncMock(side_effect=_fake_batch)
    return context, svc


# ---------------------------------------------------------------------------
# Test 8: Engine uses VFS source reader — no local clone needed
# ---------------------------------------------------------------------------

def test_process_finding_uses_vfs_source_reader(monkeypatch) -> None:
    """_process_finding reads source via VFS and does not fail with source_unavailable."""
    source_code = "export const SECRET = process.env.SECRET_KEY;\n"
    context, svc = _make_vfs_mocks({"src/auth.ts": source_code})

    finding = {
        "id": "f-vfs-1",
        "title": "Hardcoded secret",
        "threat_description": "Secret exposed",
        "threat_type": "hardcoded_secret",
        "archetype": "hardcoded_secret",
        "severity": "high",
        "locations": [{"file": "owner/repo/codebase/src/auth.ts", "lines": "1"}],
    }

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            result = engine._process_finding(finding, 0)

    # Must NOT be source_unavailable — VFS provided the content
    assert result.strategy != "source_unavailable", (
        f"Expected VFS read to succeed, got strategy={result.strategy!r}"
    )
    # source_origin must be recorded
    assert result.metadata.get("source_origin") == "vfs", (
        f"source_origin should be 'vfs', got: {result.metadata.get('source_origin')!r}"
    )


# ---------------------------------------------------------------------------
# Test 9: Codemod receives correct content from VFS-sourced temp file
# ---------------------------------------------------------------------------

def test_codemod_receives_vfs_content_via_temp_file(monkeypatch) -> None:
    """_apply_codemod writes a temp file when source came from VFS and passes it to codemod."""
    source_code = "API_KEY = 'abc123'\n"
    context, svc = _make_vfs_mocks({"secrets/config.py": source_code})

    captured: list[str] = []

    def _fake_codemod(file_path_str: str, finding: dict, ctx: dict):
        captured.append(Path(file_path_str).read_text(encoding="utf-8"))
        from project_analysis.Auto.codemods.base import PatchResult
        return PatchResult(
            original_code=source_code,
            modified_code="API_KEY = os.environ['API_KEY']\n",
            diff="--- a\n+++ b\n@@ -1 +1 @@\n-API_KEY = 'abc123'\n+API_KEY = os.environ['API_KEY']\n",
            success=True,
            metadata={},
        )

    from project_analysis.Auto.models import (
        FixPattern, FixType, MatchConditions, PatternFixability, ValidationRules
    )
    pattern = FixPattern(
        id="hardcoded_secret",
        match_conditions=MatchConditions(
            title_keywords=("secret", "hardcoded"),
            archetypes=("hardcoded_secret",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=_fake_codemod,
        validation_rules=ValidationRules(),
        confidence_base=0.9,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True),
    )

    finding = {
        "id": "f-codemod",
        "locations": [{"file": "owner/repo/codebase/secrets/config.py"}],
    }

    from project_analysis.Auto.source_reader import AutoFixSourceContext, AutoFixSourceReader

    ctx_obj = AutoFixSourceContext(
        repo_full_name="owner/repo",
        path_inside_repo="secrets/config.py",
        normalized_finding_path="owner/repo/codebase/secrets/config.py",
        source_text=source_code,
        language="python",
        source_origin="vfs",
    )

    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)

    with patch("project_analysis.vfs_tools._get_context", return_value=MagicMock()):
        source_file = engine._source_ctx_to_path(ctx_obj)
        result = engine._apply_codemod(
            pattern=pattern,
            finding=finding,
            source_file=source_file,
            original_code=source_code,
        )

    assert result.success
    assert len(captured) == 1
    assert captured[0] == source_code  # codemod received correct VFS content


# ---------------------------------------------------------------------------
# Test 10: LLM repair loop receives file_content from VFS context
# ---------------------------------------------------------------------------

def test_repair_loop_receives_vfs_file_content(monkeypatch) -> None:
    """_run_repair_loop_for_finding passes VFS-sourced file_content, not disk read."""
    source_code = "const token = 'hardcoded-token';\n"
    context, svc = _make_vfs_mocks({"auth/token.ts": source_code})

    # Build a fake v2 result (RepairLoopV2Result-like)
    fake_v2_result = MagicMock()
    fake_v2_result.success = False
    fake_v2_result.tier1_eligible = False
    fake_v2_result.diff = ""
    fake_v2_result.simulation_confidence = 0.0
    fake_v2_result.simulation_reasoning = "test"
    fake_v2_result.failure_reason = "test_failure"
    fake_v2_result.simulation_status = "fail"
    fake_v2_result.parse_recovery_metadata = {}

    # Also build a legacy-compatible fake for the non-v2 path
    fake_loop_result = MagicMock()
    fake_loop_result.success = False
    fake_loop_result.all_attempts = []
    fake_loop_result.best_patch_diff = ""
    fake_loop_result.best_simulation = MagicMock(
        confidence=0.0,
        is_safe=False,
        reasoning="test",
    )
    fake_loop_result.recommended_tier = "tier3"

    captured_content: list[str] = []

    def _fake_run_repair_loop_v2(**kwargs):
        captured_content.append(kwargs.get("source_code", ""))
        return fake_v2_result

    def _fake_run_repair_loop(**kwargs):
        captured_content.append(kwargs.get("file_content", ""))
        return fake_loop_result

    fake_gateway = MagicMock()

    with patch("project_analysis.vfs_tools._get_context", return_value=context):
        with patch("services.vcs_content_service.get_vcs_content_service", return_value=svc):
            with patch(
                "project_analysis.Auto.llm.repair_loop_v2.run_repair_loop_v2",
                side_effect=_fake_run_repair_loop_v2,
            ):
                with patch(
                    "project_analysis.Auto.simulation.repair_loop.run_repair_loop",
                    side_effect=_fake_run_repair_loop,
                ):
                    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
                    # Inject a fake gateway so _run_repair_loop_for_finding proceeds past
                    # the "gateway unavailable" early-exit and actually calls run_repair_loop.
                    engine._llm_gateway = fake_gateway
                    from project_analysis.Auto.source_reader import AutoFixSourceContext

                    ctx_obj = AutoFixSourceContext(
                        repo_full_name="owner/repo",
                        path_inside_repo="auth/token.ts",
                        normalized_finding_path="owner/repo/codebase/auth/token.ts",
                        source_text=source_code,
                        language="typescript",
                        source_origin="vfs",
                    )
                    source_file = engine._source_ctx_to_path(ctx_obj)

                    engine._run_repair_loop_for_finding(
                        finding_id="test-f",
                        finding={"id": "test-f", "title": "test"},
                        pattern_id="unknown_pattern",
                        source_file=source_file,
                        language="typescript",
                        file_content=source_code,
                        fix_intent="Remove hardcoded token",
                        base_result=None,
                        exploit_ctx=None,
                    )

    # Repair loop received the VFS content
    assert len(captured_content) == 1
    assert captured_content[0] == source_code


# ---------------------------------------------------------------------------
# Test 11: Validation runs against temp file when no local repo
# ---------------------------------------------------------------------------

def test_validate_patch_uses_string_content_not_disk(monkeypatch) -> None:
    """_validate_patch works on string content without requiring a real file."""
    original = "const x = eval('bad');\n"
    modified = "const x = safeEval('bad');\n"
    diff = "--- a/file.ts\n+++ b/file.ts\n@@ -1 +1 @@\n-const x = eval('bad');\n+const x = safeEval('bad');\n"

    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)

    from project_analysis.Auto.codemods.base import PatchResult
    from project_analysis.Auto.exploit_context import ExploitContext

    exploit_ctx = MagicMock()
    exploit_ctx.exploit_type = "unknown"

    patch_result = PatchResult(
        original_code=original,
        modified_code=modified,
        diff=diff,
        success=True,
        metadata={},
    )

    # _validate_patch operates on strings — should not raise FileNotFoundError
    validation, ev = engine._validate_patch(
        language="typescript",
        patch_result=patch_result,
        finding={"id": "fv", "title": "test"},
        exploit_context=exploit_ctx,
        intent_bounds="pass",
    )

    # Validation result is returned (pass or fail) — key point is no crash
    assert validation is not None
    assert hasattr(validation, "syntax")


# ---------------------------------------------------------------------------
# Test 12: Patch paths remain repo-relative for PR creation
# ---------------------------------------------------------------------------

def test_source_ctx_to_path_produces_repo_relative_path(monkeypatch) -> None:
    """_source_ctx_to_path returns the full finding path, not a temp path."""
    from project_analysis.Auto.source_reader import AutoFixSourceContext

    ctx = AutoFixSourceContext(
        repo_full_name="jash-CT/M1",
        path_inside_repo="src/auth.ts",
        normalized_finding_path="jash-CT/M1/codebase/src/auth.ts",
        source_text="export const x = 1;\n",
        language="typescript",
        source_origin="vfs",
    )

    engine = AutoFixEngine(project_id=55, enable_ai_reasoner=False)
    path = engine._source_ctx_to_path(ctx)

    # Path encodes the full finding path so diff headers are correct
    assert "jash-CT" in path.as_posix()
    assert "src/auth.ts" in path.as_posix()
    assert path.name == "auth.ts"


# ---------------------------------------------------------------------------
# Test: source_origin appears in result metadata for source_unavailable
# ---------------------------------------------------------------------------

def test_source_unavailable_result_has_source_origin() -> None:
    """_no_fix_result without source_ctx has source_origin='unknown' in metadata."""
    result = AutoFixEngine._no_fix_result(
        finding_id="f-test",
        strategy="source_unavailable",
        finding={"id": "f-test", "title": "Test"},
    )
    assert result.metadata.get("source_origin") == "unknown"
    assert result.tier == Tier.TIER_3


def test_source_unavailable_result_with_ctx_has_vfs_origin() -> None:
    """_no_fix_result with source_ctx records source_origin from the context."""
    from project_analysis.Auto.source_reader import AutoFixSourceContext

    ctx = AutoFixSourceContext(
        repo_full_name="owner/repo",
        path_inside_repo="src/auth.ts",
        normalized_finding_path="owner/repo/codebase/src/auth.ts",
        source_text="",
        language="typescript",
        source_origin="vfs",
        debug_metadata={"hint": "owner/repo/codebase/src/auth.ts"},
    )
    result = AutoFixEngine._no_fix_result(
        finding_id="f-test2",
        strategy="intent_bounds_invalid",
        finding={"id": "f-test2", "title": "Test"},
        source_ctx=ctx,
    )
    assert result.metadata.get("source_origin") == "vfs"
    assert "source_debug" in result.metadata


# ---------------------------------------------------------------------------
# Test: batch prefetch warms engine source reader cache
# ---------------------------------------------------------------------------

def test_batch_prefetch_sources_warms_cache(monkeypatch, tmp_path) -> None:
    """Engine.run() calls _batch_prefetch_sources before per-finding loop."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "org_workspace"))

    prefetch_called: list[bool] = []
    original_batch = None

    def _patched_batch_prefetch(self, findings):
        prefetch_called.append(True)

    with patch.object(AutoFixEngine, "_batch_prefetch_sources", _patched_batch_prefetch):
        with patch.object(AutoFixEngine, "_process_finding", return_value=MagicMock(
            to_dict=lambda: {"finding_id": "f1", "tier": "TIER_3", "strategy": "test"}
        )):
            engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
            engine.run({"findings": [{"id": "f1", "locations": []}]})

    assert len(prefetch_called) == 1, "batch_prefetch_sources must be called once per run()"


# ---------------------------------------------------------------------------
# Test: _ensure_source_on_disk returns existing file unchanged
# ---------------------------------------------------------------------------

def test_ensure_source_on_disk_existing_file(tmp_path) -> None:
    """_ensure_source_on_disk returns existing file path unchanged."""
    real_file = tmp_path / "auth.ts"
    real_file.write_text("const x = 1;\n", encoding="utf-8")

    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    result = engine._ensure_source_on_disk(real_file, "const x = 1;\n")
    assert result == real_file


def test_ensure_source_on_disk_writes_temp_when_missing(tmp_path) -> None:
    """_ensure_source_on_disk writes a temp file when the path doesn't exist."""
    missing = tmp_path / "nonexistent" / "auth.ts"
    content = "export const y = 2;\n"

    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    result = engine._ensure_source_on_disk(missing, content)

    assert result.is_file()
    assert result.name == "auth.ts"
    assert result.read_text(encoding="utf-8") == content


def test_ensure_source_on_disk_returns_original_when_no_content(tmp_path) -> None:
    """_ensure_source_on_disk returns source_file when content is None."""
    missing = tmp_path / "nonexistent" / "auth.ts"
    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    result = engine._ensure_source_on_disk(missing, None)
    assert result == missing


def test_resolve_apply_path_materializes_vfs_logical_path(tmp_path) -> None:
    """VFS logical paths are materialized to temp files before apply."""
    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    logical = Path("jash-CT/fixsmall/codebase/synthetic_tier_lab/vulnerable_lab.py")
    content = "SECRET = 'bad'\n"

    apply_path = engine._resolve_apply_path(logical, content)

    assert apply_path.is_file()
    assert apply_path.name == "vulnerable_lab.py"
    assert apply_path.read_text(encoding="utf-8") == content


def test_auto_apply_tier1_uses_in_memory_content_for_vfs_path(monkeypatch) -> None:
    """Tier-1 apply must not read_text() a VFS-only logical path."""
    from project_analysis.Auto.codemods.base import PatchResult
    from project_analysis.Auto.source_reader import AutoFixSourceContext
    from project_analysis.Auto.models import ValidationResults

    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    source_code = "SECRET = 'bad'\n"
    ctx = AutoFixSourceContext(
        repo_full_name="jash-CT/fixsmall",
        path_inside_repo="synthetic_tier_lab/vulnerable_lab.py",
        normalized_finding_path="jash-CT/fixsmall/codebase/synthetic_tier_lab/vulnerable_lab.py",
        source_text=source_code,
        language="python",
        source_origin="vfs",
    )
    source_file = engine._source_ctx_to_path(ctx)
    patch_result = PatchResult(
        original_code=source_code,
        modified_code="SECRET = os.getenv('SECRET')\n",
        diff="--- a/file\n+++ b/file\n@@ -1 +1 @@\n-SECRET = 'bad'\n+SECRET = os.getenv('SECRET')\n",
        success=True,
    )
    validation = ValidationResults(
        syntax="pass",
        static="pass",
        semantic="pass",
        safe=True,
        exploit_replay="pass",
        invariants="pass",
        diff_consistency="pass",
        intent_bounds="pass",
    )

    with patch.object(Path, "read_text", side_effect=AssertionError("must not read VFS logical path")):
        result = engine._auto_apply_tier1_if_allowed(
            finding_id="finding_1",
            finding={"id": "finding_1", "title": "secret"},
            pattern_id="hardcoded_secret",
            tier=Tier.TIER_1,
            patch_result=patch_result,
            confidence=0.95,
            validation=validation,
            strategy="repair_loop_llm",
            source_file=source_file,
            source_ctx=ctx,
        )

    assert result.strategy == "tier1_dry_run_simulated"


def test_diff_target_matches_repo_relative_on_temp_basename() -> None:
    from project_analysis.Auto.applier.apply_patch import _diff_target_matches_apply_path

    apply_path = Path("/tmp/autofix_vfs_abc/vulnerable_lab.py")
    assert _diff_target_matches_apply_path(
        "synthetic_tier_lab/vulnerable_lab.py",
        apply_path,
        repo_relative_path="synthetic_tier_lab/vulnerable_lab.py",
    )


def test_github_api_resolve_repo_relative_strips_owner_repo_prefix() -> None:
    from project_analysis.Auto.applier.github_api_applier import GitHubAPIApplier

    rel = GitHubAPIApplier._resolve_repo_relative(
        Path("jash-CT/fixsmall/codebase/synthetic_tier_lab/vulnerable_lab.py")
    )
    assert rel == "synthetic_tier_lab/vulnerable_lab.py"
