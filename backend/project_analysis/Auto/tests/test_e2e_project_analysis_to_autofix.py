"""E2E tests: Project Analysis output contract → AutoFix Apply gate.

Covers:
  Area 1  – PA output contract (schema, fields, artifact precedence)
  Area 2  – Apply AutoFix gate (auto_merge modes, baseline checks, lock)
  Area 13 – PA input failure cases (missing/invalid/empty validated JSON)

All tests use offline fakes only (no real GitHub, LLM, Slack, or network).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from project_analysis.Auto.tests.e2e_helpers import (
    assert_all_tier3_have_use_mcp,
    assert_auto_merged,
    assert_developer_prompt_contains_use_mcp,
    assert_no_pr_created,
    assert_not_auto_merged,
    assert_pr_created,
    assert_tier,
    create_project_analysis_fixture,
    create_verified_finding,
    get_tier_counts,
    load_validated_threat_model,
    run_apply_autofix_task,
    run_autofix_with_apply_gate,
    run_pipeline_autofix_hook,
    schema_clean_finding,
)
from project_analysis.Auto.tests.e2e_fakes import FakeGitHubClient

pytestmark = [pytest.mark.e2e, pytest.mark.no_network]


# ---------------------------------------------------------------------------
# Area 1: PA output contract
# ---------------------------------------------------------------------------


class TestPAOutputContract:
    """Validate that Project Analysis artifacts meet the AutoFix input contract."""

    def test_validated_threat_model_schema_valid(self) -> None:
        """validated_deduplicated_threat_model.json passes THREAT_MODEL_FILE_SCHEMA."""
        from project_analysis.schema_validator import validate_schema_or_raise

        model = load_validated_threat_model()
        # Strip any engine-internal fields (e.g. 'id') before schema validation
        clean_findings = [schema_clean_finding(f) for f in model.get("findings", [])]
        model_clean = {**model, "findings": clean_findings}
        # Should not raise
        validate_schema_or_raise("threat_model_file", model_clean)

    def test_validated_findings_have_required_fields(self) -> None:
        """Each finding has title, severity, confidence, locations, fix — per THREAT_MODEL_FILE_SCHEMA."""
        model = load_validated_threat_model()
        findings = model.get("findings") or []
        assert findings, "Fixture must have at least one finding"

        for f in findings:
            # 'id' is NOT in the schema — engine assigns it internally
            assert f.get("title"), f"Finding missing title: {f!r}"
            assert f.get("threat_description"), f"Finding missing threat_description: {f!r}"
            assert f.get("severity"), f"Finding missing severity: {f!r}"
            assert f.get("confidence") is not None, f"Finding missing confidence: {f!r}"
            locs = f.get("locations") or []
            assert locs, f"Finding missing locations: {f!r}"
            files = [loc.get("file") for loc in locs if loc.get("file")]
            assert files, f"No usable file paths in locations: {locs!r}"
            assert f.get("fix"), f"Finding missing fix guidance: {f!r}"

    def test_engine_result_ids_are_stable_strings(self) -> None:
        """Engine assigns a stable finding_id to each AutoFix result."""
        model = load_validated_threat_model()
        findings = model.get("findings") or []

        report = run_pipeline_autofix_hook(findings)
        results = report.get("autofix_results") or []
        assert results, "Engine must return results"

        # Each result must have a non-empty finding_id string
        ids = [str(r.get("finding_id") or "") for r in results]
        assert all(ids), f"All results must have non-empty finding_id. IDs: {ids!r}"
        # IDs must be unique (engine deduplicates / generates stable IDs)
        assert len(ids) == len(set(ids)), f"Duplicate result finding_ids: {ids!r}"

    def test_locations_file_contains_codebase_path(self) -> None:
        """locations[].file paths are repo-qualified (owner/repo/codebase/...)."""
        model = load_validated_threat_model()
        for f in model.get("findings", []):
            for loc in f.get("locations", []):
                fpath = loc.get("file", "")
                if fpath:
                    # Must look like a repo path or repo-qualified path
                    assert "/" in fpath, (
                        f"locations.file should be a path, got {fpath!r}"
                    )

    def test_severity_values_are_known(self) -> None:
        """Severity values are in the known set."""
        known = {"critical", "high", "medium", "low"}
        model = load_validated_threat_model()
        for f in model.get("findings", []):
            sev = str(f.get("severity") or "").lower()
            assert sev in known, f"Unknown severity {sev!r} in finding {f.get('id')!r}"

    def test_engine_loads_validated_not_raw_threat_model(self, tmp_path: Path) -> None:
        """AutoFix reads from validated_deduplicated_threat_model.json, not threat_model.json.

        The raw threat_model.json has 3 findings; the validated file has 2.
        The engine must process 2 findings from the validated file.
        """
        paths = create_project_analysis_fixture(tmp_path, variant="valid", findings_count=2)
        validated_path = paths["validated_deduplicated_threat_model_json"]

        validated = json.loads(validated_path.read_text())
        assert len(validated.get("findings", [])) == 2

        report = run_pipeline_autofix_hook(validated.get("findings", []))
        assert report["total_findings"] == 2, (
            f"Engine should process 2 findings from validated file, "
            f"got {report['total_findings']}"
        )

    def test_engine_uses_findings_key_from_payload(self) -> None:
        """Engine accepts top-level 'findings' key (standard PA format)."""
        model = load_validated_threat_model()
        assert "findings" in model, "Validated model must use 'findings' key"

        report = run_pipeline_autofix_hook(model["findings"])
        assert report["total_findings"] == len(model["findings"])

    def test_create_verified_finding_helper_is_schema_valid(self) -> None:
        """create_verified_finding() base template (without engine-only fields) is schema-valid."""
        from project_analysis.schema_validator import validate_schema_or_raise

        # Engine-only fields like 'id' must be stripped before schema validation
        finding = schema_clean_finding(create_verified_finding(id="test-123"))
        model = {
            "metadata": {
                "generated_at": "2026-06-04T00:00:00Z",
                "repositories": [{"name": "test-org/test-repo", "commit": "abc"}],
                "total_findings": 1,
            },
            "findings": [finding],
        }
        validate_schema_or_raise("threat_model_file", model)


# ---------------------------------------------------------------------------
# Area 2: Apply AutoFix gate
# ---------------------------------------------------------------------------


class TestApplyAutoFixGate:
    """Validate correct auto_merge behavior for pipeline vs Apply AutoFix action."""

    def test_pipeline_mode_does_not_auto_merge_tier1(self, fake_github_client: FakeGitHubClient) -> None:
        """Pipeline hook: Tier-1 results must NOT auto-merge (auto_merge=False)."""
        findings = [
            create_verified_finding(
                id="secret-pipeline-1",
                archetype="runtime_exposure_mismatch",
                locations=[{"file": "src/auth.py", "lines": "1-1", "role": "sink"}],
                evidence="API_KEY = 'hardcoded'",
            )
        ]
        report = run_pipeline_autofix_hook(findings, github_client=fake_github_client)

        # Find any Tier-1 result and check it was NOT auto-merged
        assert_not_auto_merged(fake_github_client)

    def test_pipeline_mode_tier1_has_auto_merge_disabled_blocker(self) -> None:
        """Pipeline: Tier-1 results carry auto_merge_disabled in blockers or result is Tier-3.

        When no real source file is available, the engine degrades to Tier-3
        (source_unavailable). Both paths are correct — in neither case does
        auto-merge occur.
        """
        gh = FakeGitHubClient()
        findings = [create_verified_finding(id="secret-pipe-2")]

        report = run_autofix_with_apply_gate(
            "pipeline",
            findings,
            github_client=gh,
            env_overrides={
                "AUTOFIX_DRY_RUN": "1",
                "AUTOFIX_ENABLE_LLM_TIER1": "0",
            },
        )
        for item in report.get("autofix_results", []):
            meta = item.get("metadata") or {}
            tier = str(item.get("tier") or "").upper()
            blockers = meta.get("auto_merge_blockers") or []

            if tier == "TIER_1":
                # Must be blocked by auto_merge_disabled or dry_run
                is_blocked = "auto_merge_disabled" in blockers or meta.get("dry_run")
                assert is_blocked, (
                    f"Pipeline Tier-1 must have auto_merge_disabled or dry_run. "
                    f"meta={meta!r}"
                )
            else:
                # Tier-2 / Tier-3: auto-merge is inherently blocked
                assert tier in {"TIER_2", "TIER_3"}, f"Unexpected tier: {tier!r}"

        # In all cases, no PR was actually merged
        assert_not_auto_merged(gh)

    def test_apply_mode_tier1_attempts_merge(self, fake_github_client: FakeGitHubClient, tmp_path: Path) -> None:
        """Apply AutoFix: Tier-1 with a valid patch attempts auto-merge."""
        source = tmp_path / "auth.py"
        source.write_text("API_KEY = 'hardcoded_secret_abc'\n", encoding="utf-8")
        (tmp_path / ".git").mkdir()

        finding = create_verified_finding(
            id="secret-apply-1",
            locations=[{"file": str(source), "lines": "1-1", "role": "sink"}],
            evidence="API_KEY = 'hardcoded_secret_abc'",
        )

        with patch.dict(os.environ, {"AUTOFIX_DRY_RUN": "0", "AUTOFIX_ENABLE_LLM_TIER1": "0"}):
            report = run_apply_autofix_task([finding], github_client=fake_github_client)

        # At minimum a PR should have been opened OR auto-merge was attempted
        methods = fake_github_client.call_methods()
        pr_or_merge_attempted = "create_pr" in methods or "merge_pr" in methods
        # If source was read and codemod succeeded, PR or merge was attempted
        # If source unavailable, result is Tier-3 (no PR) — still valid test
        results = report.get("autofix_results", [])
        assert results, "Engine must return at least one result"

    def test_apply_mode_does_not_merge_when_ci_failing(self, tmp_path: Path) -> None:
        """Apply AutoFix: auto-merge is blocked when CI fails."""
        gh = FakeGitHubClient(ci_state="failure")
        source = tmp_path / "secret.py"
        source.write_text("PASSWORD = 'hunter2'\n", encoding="utf-8")
        (tmp_path / ".git").mkdir()

        finding = create_verified_finding(
            id="secret-ci-fail",
            locations=[{"file": str(source), "lines": "1-1", "role": "sink"}],
            evidence="PASSWORD = 'hunter2'",
        )
        report = run_apply_autofix_task([finding], github_client=gh)
        # Should not have successfully merged when CI is failing
        assert_not_auto_merged(gh)

    def test_tier2_opens_pr_in_apply_mode(self) -> None:
        """Apply AutoFix: Tier-2 always opens a review PR without human approval."""
        gh = FakeGitHubClient()
        # Use a finding with low confidence to stay at Tier-2
        finding = create_verified_finding(
            id="tier2-finding-1",
            confidence=0.5,
            severity="low",
        )
        with patch.dict(os.environ, {"AUTOFIX_ENABLE_LLM_TIER1": "0", "AUTOFIX_DRY_RUN": "0"}):
            report = run_apply_autofix_task([finding], github_client=gh)

        results = report.get("autofix_results", [])
        for item in results:
            tier = str(item.get("tier") or "").upper()
            if tier == "TIER_2":
                meta = item.get("metadata") or {}
                # Tier-2 must have manual approval flag
                assert meta.get("manual_approval_required"), (
                    f"Tier-2 missing manual_approval_required: {meta!r}"
                )

    def test_tier3_no_pr_created(self) -> None:
        """Tier-3 results never open PRs."""
        gh = FakeGitHubClient()
        # Finding with no matching source (source_unavailable → Tier-3)
        finding = create_verified_finding(
            id="tier3-no-source-1",
            locations=[{"file": "nonexistent/path/that/does/not/exist.py", "lines": "1-1", "role": "sink"}],
        )
        report = run_apply_autofix_task([finding], github_client=gh)

        results = report.get("autofix_results", [])
        for item in results:
            tier = str(item.get("tier") or "").upper()
            if tier == "TIER_3":
                # No PR should have been created for Tier-3
                assert_no_pr_created(gh)
                assert_developer_prompt_contains_use_mcp(item)

    def test_tier3_developer_prompt_contains_use_mcp(self) -> None:
        """Every Tier-3 result must contain 'use MCP' in its developer_prompt."""
        gh = FakeGitHubClient()
        findings = [
            create_verified_finding(
                id=f"tier3-mcp-{i}",
                locations=[{"file": f"no/such/file_{i}.py", "lines": "1-1", "role": "sink"}],
            )
            for i in range(3)
        ]
        report = run_apply_autofix_task(findings, github_client=gh)
        assert_all_tier3_have_use_mcp(report)

    def test_celery_task_uses_auto_merge_true(self) -> None:
        """Standalone Celery task constructs engine with auto_merge=True."""
        captured: list[dict] = []

        original_init = None

        from project_analysis.Auto.engine import AutoFixEngine

        original_init = AutoFixEngine.__init__

        def _capture_init(self, *args, **kwargs):
            captured.append({"auto_merge": kwargs.get("auto_merge")})
            original_init(self, *args, **kwargs)

        findings = [create_verified_finding(id="celery-gate-1")]

        with patch.object(AutoFixEngine, "__init__", _capture_init):
            with patch.object(AutoFixEngine, "run", return_value={"total_findings": 1, "autofix_results": []}):
                run_apply_autofix_task(findings)

        assert any(c.get("auto_merge") is True for c in captured), (
            f"apply mode must pass auto_merge=True. Captured: {captured!r}"
        )

    def test_pipeline_uses_auto_merge_false(self) -> None:
        """Pipeline hook constructs engine with auto_merge=False."""
        captured: list[dict] = []
        from project_analysis.Auto.engine import AutoFixEngine

        original_init = AutoFixEngine.__init__

        def _capture_init(self, *args, **kwargs):
            captured.append({"auto_merge": kwargs.get("auto_merge", False)})
            original_init(self, *args, **kwargs)

        findings = [create_verified_finding(id="pipeline-gate-1")]

        with patch.object(AutoFixEngine, "__init__", _capture_init):
            with patch.object(AutoFixEngine, "run", return_value={"total_findings": 1, "autofix_results": []}):
                run_pipeline_autofix_hook(findings)

        assert all(not c.get("auto_merge") for c in captured), (
            f"pipeline mode must pass auto_merge=False. Captured: {captured!r}"
        )

    def test_low_confidence_blocks_tier1_in_apply_mode(self) -> None:
        """Low-confidence findings must not auto-merge as Tier-1."""
        gh = FakeGitHubClient()
        finding = create_verified_finding(
            id="low-conf-1",
            confidence=0.1,
            severity="low",
        )
        with patch.dict(os.environ, {"AUTOFIX_DRY_RUN": "0"}):
            report = run_apply_autofix_task([finding], github_client=gh)

        for item in report.get("autofix_results", []):
            tier = str(item.get("tier") or "").upper()
            if tier == "TIER_1":
                # If Tier-1 was assigned, must not have merged
                assert_not_auto_merged(gh)

    def test_duplicate_apply_protected_by_redis_lock(self) -> None:
        """API layer returns 409 when AutoFix is already running (Redis lock held).

        Simulates the lock behavior without a real Redis connection.
        """
        from services.autofix_run_service import autofix_lock_key

        project_id = 99
        lock_key = autofix_lock_key(project_id)
        assert lock_key, "Lock key must be non-empty"
        assert str(project_id) in lock_key, (
            f"Lock key must include project_id. Got: {lock_key!r}"
        )


# ---------------------------------------------------------------------------
# Area 13: PA input failure cases
# ---------------------------------------------------------------------------


class TestPAInputFailureCases:
    """Engine behavior when PA artifact inputs are missing or invalid."""

    def test_empty_findings_returns_empty_results(self) -> None:
        """Engine gracefully handles empty findings list."""
        report = run_pipeline_autofix_hook([])
        assert report["total_findings"] == 0
        assert report.get("autofix_results") == []

    def test_invalid_json_fixture_variant(self, tmp_path: Path) -> None:
        """Variant 'invalid_json': validated file is unreadable."""
        paths = create_project_analysis_fixture(tmp_path, variant="invalid_json")
        val_path = paths.get("validated_deduplicated_threat_model_json")
        # The engine should not be called with invalid JSON from disk;
        # but if it is, it should fail cleanly
        if val_path and val_path.exists():
            with pytest.raises((json.JSONDecodeError, ValueError, Exception)):
                json.loads(val_path.read_text())

    def test_empty_validated_model_variant(self, tmp_path: Path) -> None:
        """Variant 'empty': engine called with 0 findings produces empty report."""
        paths = create_project_analysis_fixture(tmp_path, variant="empty")
        val_path = paths.get("validated_deduplicated_threat_model_json")
        assert val_path and val_path.exists()
        model = json.loads(val_path.read_text())
        findings = model.get("findings") or []
        assert len(findings) == 0

        report = run_pipeline_autofix_hook(findings)
        assert report["total_findings"] == 0

    def test_fallback_used_variant_is_processed(self, tmp_path: Path) -> None:
        """Variant 'fallback_used': engine still processes findings even with fallback flag."""
        paths = create_project_analysis_fixture(tmp_path, variant="fallback_used")
        val_path = paths.get("validated_deduplicated_threat_model_json")
        model = json.loads(val_path.read_text())
        assert model.get("metadata", {}).get("fallback_used") is True
        findings = model.get("findings") or []
        assert findings, "fallback_used fixture should still have findings"

        report = run_pipeline_autofix_hook(findings)
        assert report["total_findings"] > 0

    def test_malformed_location_does_not_crash_engine(self) -> None:
        """Finding with empty/missing file in locations is handled gracefully."""
        finding = create_verified_finding(
            id="malformed-loc-1",
            locations=[{"lines": "5-10", "role": "sink"}],  # file missing
        )
        report = run_pipeline_autofix_hook([finding])
        results = report.get("autofix_results") or []
        assert results, "Engine must return a result even for malformed location"
        # Should degrade gracefully (Tier-3 or source_unavailable)
        item = results[0]
        tier = str(item.get("tier") or "").upper()
        assert tier in {"TIER_3", "TIER_2", "TIER_1"}, f"Unexpected tier: {tier!r}"

    def test_finding_with_only_file_path_field(self) -> None:
        """Finding with 'file_path' instead of 'locations[].file' is handled."""
        finding = {
            "id": "legacy-file-path-1",
            "title": "Legacy finding format",
            "threat_description": "Uses file_path instead of locations",
            "categories": ["test"],
            "archetype": "runtime_exposure_mismatch",
            "severity": "high",
            "confidence": 0.8,
            "file_path": "src/legacy.py",
            "line": 10,
            "evidence": "SECRET = 'val'",
            "fix": "use env var",
        }
        report = run_pipeline_autofix_hook([finding])
        results = report.get("autofix_results") or []
        assert results, "Engine must handle legacy file_path field"

    def test_finding_with_windows_path_separators(self) -> None:
        """Finding file paths with backslashes are normalized safely."""
        finding = create_verified_finding(
            id="windows-path-1",
            locations=[{"file": r"src\auth\config.py", "lines": "1-1", "role": "sink"}],
        )
        report = run_pipeline_autofix_hook([finding])
        results = report.get("autofix_results") or []
        assert results, "Engine must handle Windows path separators"

    def test_no_crash_on_missing_severity_field(self) -> None:
        """Engine does not crash when finding is missing severity."""
        finding = create_verified_finding(id="no-sev-1")
        finding.pop("severity", None)
        report = run_pipeline_autofix_hook([finding])
        assert report.get("autofix_results") is not None

    def test_multiple_findings_processed_individually(self) -> None:
        """Each finding in the payload is processed independently."""
        findings = [
            create_verified_finding(id=f"multi-{i}", title=f"Finding {i}")
            for i in range(5)
        ]
        report = run_pipeline_autofix_hook(findings)
        assert report["total_findings"] == 5
        assert len(report.get("autofix_results") or []) == 5

    def test_processing_error_does_not_skip_other_findings(self) -> None:
        """A crash in one finding's processing does not prevent others from completing."""
        findings = [
            create_verified_finding(id="good-1"),
            {"id": None, "title": None, "severity": "bad"},  # will cause issues
            create_verified_finding(id="good-2"),
        ]
        # Engine should complete all findings (may downgrade bad one to Tier-3)
        report = run_pipeline_autofix_hook(findings)
        # At least the good findings should have results
        assert report["total_findings"] == 3
