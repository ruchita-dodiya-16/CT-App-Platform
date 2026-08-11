"""Shared helpers for the Project Analysis → AutoFix E2E test suite.

These utilities wire together fake services, build canonical fixtures, and
provide assertion helpers with clear, actionable failure messages.  They
do NOT replace the existing unit-level test helpers; they orchestrate above them.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_TESTS_DIR = Path(__file__).parent
_FIXTURES_PA = _TESTS_DIR / "fixtures" / "project_analysis"
_FIXTURES_VULN = _TESTS_DIR / "fixtures" / "vulnerable_repos"

# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------

_VALID_FINDING_TEMPLATE: dict[str, Any] = {
    # Note: 'id' is deliberately absent — THREAT_MODEL_FILE_SCHEMA uses
    # additionalProperties:false and does not include 'id'.  Engine-level
    # callers that need an ID (branch names, result tracking) must pass it
    # as an override; strip it before schema validation tests.
    "title": "Hardcoded API key in authentication module",
    "threat_description": "An API key is hardcoded directly in the source code",
    "categories": ["secrets_management"],
    "archetype": "runtime_exposure_mismatch",
    "severity": "high",
    "confidence": 0.92,
    "locations": [
        {
            "repo": "test-org/test-repo",
            # Schema pattern: ^[^/\\]+/codebase(?:/.*)?$  — no owner prefix, just repo/codebase/...
            "file": "test-repo/codebase/src/auth.py",
            "lines": "10-10",
            "role": "sink",
        }
    ],
    "evidence": "API_KEY = 'sk-hardcoded-value-abc123'",
    "attack": {
        "entry": "Source code repository access",
        "path": ["developer reads code", "extracts credential"],
        "sink": "API_KEY variable",
    },
    "exploit": "Attacker with code access reads hardcoded secret",
    "impact": "Full API access using stolen credential",
    "fix": "Move API_KEY to environment variable using os.getenv('API_KEY')",
}

# Schema-forbidden fields that engine uses internally but schema rejects.
_ENGINE_ONLY_FIELDS = frozenset({"id"})


def create_verified_finding(**overrides: Any) -> dict[str, Any]:
    """Return a finding dict suitable for the AutoFix engine.

    The base template matches THREAT_MODEL_FILE_SCHEMA except that callers
    may add engine-internal fields like 'id' as overrides.  Strip engine-only
    fields before schema validation (see _schema_clean_finding below).
    """
    finding = dict(_VALID_FINDING_TEMPLATE)
    finding.update(overrides)
    return finding


def schema_clean_finding(finding: dict[str, Any]) -> dict[str, Any]:
    """Remove engine-only fields so the finding passes THREAT_MODEL_FILE_SCHEMA validation."""
    return {k: v for k, v in finding.items() if k not in _ENGINE_ONLY_FIELDS}


def create_project_analysis_fixture(
    tmp_path: Path,
    *,
    variant: str = "valid",
    project_id: int = 99,
    org_id: int = 1,
    findings_count: int = 2,
) -> dict[str, Path]:
    """Write the three PA artifact files under tmp_path/analysis/ and return their paths.

    Variants:
      "valid"           – well-formed, verified findings
      "empty"           – validated file has 0 findings (will fail quality gate)
      "invalid_json"    – validated file contains malformed JSON
      "fallback_used"   – validated file has metadata.fallback_used=True
      "unverified_only" – validated file is missing (only raw threat_model.json exists)
    """
    analysis_dir = tmp_path / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)

    # architecture.mmd (always valid)
    arch_path = analysis_dir / "architecture.mmd"
    arch_path.write_text(_FIXTURES_PA / "architecture.mmd" and (_FIXTURES_PA / "architecture.mmd").read_text(), encoding="utf-8")

    # threat_model.json (always present)
    tm_path = analysis_dir / "threat_model.json"
    raw_tm = json.loads((_FIXTURES_PA / "valid_threat_model.json").read_text())
    raw_tm["metadata"]["total_findings"] = findings_count
    tm_path.write_text(json.dumps(raw_tm), encoding="utf-8")

    # validated_deduplicated_threat_model.json (varies by variant)
    val_path = analysis_dir / "validated_deduplicated_threat_model.json"

    if variant == "invalid_json":
        val_path.write_text("{ NOT VALID JSON {{{{", encoding="utf-8")
    elif variant == "empty":
        val_content = {"metadata": {"generated_at": "2026-06-04T00:00:00Z", "total_findings": 0}, "findings": []}
        val_path.write_text(json.dumps(val_content), encoding="utf-8")
    elif variant == "fallback_used":
        base = json.loads((_FIXTURES_PA / "valid_validated_threat_model.json").read_text())
        base["metadata"]["fallback_used"] = True
        val_path.write_text(json.dumps(base), encoding="utf-8")
    elif variant == "unverified_only":
        pass  # validated file intentionally absent
    else:  # "valid"
        base = json.loads((_FIXTURES_PA / "valid_validated_threat_model.json").read_text())
        if findings_count != 2:
            # Trim or extend findings list
            base["findings"] = base["findings"][:findings_count]
            base["metadata"]["total_findings"] = findings_count
        val_path.write_text(json.dumps(base), encoding="utf-8")

    result: dict[str, Path] = {
        "analysis_dir": analysis_dir,
        "architecture_mmd": arch_path,
        "threat_model_json": tm_path,
    }
    if val_path.exists():
        result["validated_deduplicated_threat_model_json"] = val_path
    return result


def load_validated_threat_model() -> dict[str, Any]:
    """Return the canonical validated threat model fixture."""
    return json.loads((_FIXTURES_PA / "valid_validated_threat_model.json").read_text())


def load_vulnerable_finding(name: str) -> dict[str, Any]:
    """Load a finding from fixtures/vulnerable_repos/<name>/finding.json."""
    path = _FIXTURES_VULN / name / "finding.json"
    return json.loads(path.read_text())


def load_vulnerable_source(name: str, filename: str) -> str:
    """Load source content from fixtures/vulnerable_repos/<name>/<filename>."""
    path = _FIXTURES_VULN / name / filename
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Engine / task runners
# ---------------------------------------------------------------------------

def run_autofix_with_apply_gate(
    mode: str,
    findings: list[dict[str, Any]],
    *,
    github_client: Any | None = None,
    llm_gateway: Any | None = None,
    project_id: int = 99,
    dry_run: bool = False,
    approved_tier2_finding_ids: set[str] | None = None,
    env_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run AutoFixEngine simulating either the pipeline hook or the Apply AutoFix action.

    mode="pipeline"  → auto_merge=False (advisory; Tier-1 never auto-merges)
    mode="apply"     → auto_merge=True  (Tier-1 auto-merge when policy allows)
    """
    from project_analysis.Auto.engine import AutoFixEngine

    assert mode in ("pipeline", "apply"), f"mode must be 'pipeline' or 'apply', got {mode!r}"
    auto_merge = mode == "apply"

    env: dict[str, str] = {
        "AUTOFIX_DRY_RUN": "1" if dry_run else "0",
        "AUTOFIX_LLM_ENABLED": "0",
        "AUTOFIX_EXPLOIT_REPLAY_ENABLED": "0",
    }
    if env_overrides:
        env.update(env_overrides)

    with patch.dict(os.environ, env, clear=False):
        engine = AutoFixEngine(
            project_id=project_id,
            github_client=github_client,
            llm_gateway=llm_gateway,
            auto_merge=auto_merge,
            enable_ai_reasoner=False,
            approved_tier2_finding_ids=approved_tier2_finding_ids or set(),
        )
        return engine.run({"findings": findings})


def run_pipeline_autofix_hook(
    findings: list[dict[str, Any]],
    *,
    github_client: Any | None = None,
    project_id: int = 99,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Run AutoFix as the MetaOrchestratorAgent pipeline hook (auto_merge=False)."""
    return run_autofix_with_apply_gate(
        "pipeline",
        findings,
        github_client=github_client,
        project_id=project_id,
        dry_run=dry_run,
    )


def run_apply_autofix_task(
    findings: list[dict[str, Any]],
    *,
    github_client: Any | None = None,
    llm_gateway: Any | None = None,
    project_id: int = 99,
    approved_tier2_finding_ids: set[str] | None = None,
    env_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run AutoFix as the standalone Celery task (auto_merge=True)."""
    return run_autofix_with_apply_gate(
        "apply",
        findings,
        github_client=github_client,
        llm_gateway=llm_gateway,
        project_id=project_id,
        approved_tier2_finding_ids=approved_tier2_finding_ids,
        env_overrides=env_overrides,
    )


# ---------------------------------------------------------------------------
# Assertion helpers
# ---------------------------------------------------------------------------

def _get_results(report: dict[str, Any]) -> list[dict[str, Any]]:
    return report.get("autofix_results") or []


def assert_tier(
    result: dict[str, Any],
    expected_tier: str,
    *,
    blocker: str | None = None,
) -> None:
    """Assert a single autofix result has the expected tier.

    Args:
        result: A single item from autofix_results[].
        expected_tier: One of "TIER_1", "TIER_2", "TIER_3".
        blocker: Optional substring expected in tier_blockers/downgrade_reasons.
    """
    actual = str(result.get("tier") or result.get("status") or "").upper()
    assert actual == expected_tier.upper(), (
        f"Expected tier {expected_tier}, got {actual!r}. "
        f"finding_id={result.get('finding_id')!r}, "
        f"strategy={result.get('strategy')!r}, "
        f"metadata={result.get('metadata', {})}"
    )
    if blocker:
        meta = result.get("metadata") or {}
        blockers = (
            meta.get("tier_blockers")
            or meta.get("downgrade_reasons")
            or meta.get("auto_merge_blockers")
            or []
        )
        blocker_str = " ".join(str(b) for b in blockers)
        assert blocker.lower() in blocker_str.lower(), (
            f"Expected blocker {blocker!r} in blockers. "
            f"Actual blockers: {blockers!r}"
        )


def assert_pr_created(
    fake_gh: Any,
    *,
    finding_id: str | None = None,
    tier: str | None = None,
    min_count: int = 1,
) -> None:
    """Assert that at least one PR was created by the fake GitHub client."""
    count = fake_gh.pr_count()
    assert count >= min_count, (
        f"Expected >= {min_count} PR(s) to be created, got {count}. "
        f"finding_id={finding_id!r}, tier={tier!r}"
    )
    if finding_id and tier:
        branch_prefix = "autofix/tier2/" if tier == "TIER_2" else "autofix/"
        titles = fake_gh.pr_titles()
        found = any(finding_id in t or finding_id in str(fake_gh._branch_to_pr) for t in titles)
        # Also check branch names contain finding_id
        branch_found = any(finding_id in b for b in fake_gh._branch_to_pr)
        assert found or branch_found, (
            f"No PR with finding_id={finding_id!r} in branches. "
            f"Branches: {list(fake_gh._branch_to_pr.keys())!r}"
        )


def assert_no_pr_created(fake_gh: Any) -> None:
    """Assert that no PRs were created (Tier-3 or blocked)."""
    count = fake_gh.pr_count()
    assert count == 0, (
        f"Expected 0 PRs but {count} were created. "
        f"PR titles: {fake_gh.pr_titles()!r}"
    )


def assert_auto_merged(fake_gh: Any, *, count: int = 1) -> None:
    """Assert that the expected number of PRs were auto-merged."""
    merged = fake_gh.merged_prs()
    assert len(merged) >= count, (
        f"Expected >= {count} merged PR(s), got {len(merged)}. "
        f"All PRs: {list(fake_gh._prs.values())!r}"
    )


def assert_not_auto_merged(fake_gh: Any) -> None:
    """Assert that no PRs were auto-merged."""
    merged = fake_gh.merged_prs()
    assert len(merged) == 0, (
        f"Expected no merged PRs, got {len(merged)}: {merged!r}"
    )


def assert_developer_prompt_contains_use_mcp(result: dict[str, Any]) -> None:
    """Assert that a Tier-3 result includes 'use MCP' in its developer_prompt."""
    meta = result.get("metadata") or {}
    prompt = meta.get("developer_prompt") or result.get("developer_prompt") or ""
    assert "use MCP" in prompt, (
        f"Expected 'use MCP' in developer_prompt. "
        f"finding_id={result.get('finding_id')!r}, "
        f"tier={result.get('tier')!r}, "
        f"prompt (first 300 chars): {prompt[:300]!r}"
    )


def assert_source_origin(result: dict[str, Any], expected_origin: str) -> None:
    """Assert that result metadata.source_origin matches the expected value.

    expected_origin: one of 'vfs', 'materialized', 'local_fallback', 'unavailable'
    """
    meta = result.get("metadata") or {}
    actual = meta.get("source_origin")
    assert actual == expected_origin, (
        f"Expected source_origin={expected_origin!r}, got {actual!r}. "
        f"finding_id={result.get('finding_id')!r}"
    )


def assert_all_tier3_have_use_mcp(report: dict[str, Any]) -> None:
    """Assert every Tier-3 result in a report has a 'use MCP' developer prompt."""
    for item in _get_results(report):
        tier = str(item.get("tier") or "").upper()
        if tier == "TIER_3":
            assert_developer_prompt_contains_use_mcp(item)


def get_tier_counts(report: dict[str, Any]) -> dict[str, int]:
    """Return counts of each tier in an AutoFix report."""
    counts: dict[str, int] = {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}
    for item in _get_results(report):
        tier = str(item.get("tier") or "").upper()
        if tier in counts:
            counts[tier] += 1
    return counts


def create_fake_vfs_context(file_map: dict[str, str]) -> Any:
    """Create a FakeVFSContext from a path→content dict and return it.

    Returns the FakeVFSContext object; callers use `.context` and `.service`.
    """
    from project_analysis.Auto.tests.e2e_fakes.fake_vfs import FakeVFSContext
    return FakeVFSContext(file_map)
