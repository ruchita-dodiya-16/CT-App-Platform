"""Tests for meta-orchestrator analysis folder validation.

These are pure filesystem tests — no database connection is required.
The ``test_engine`` and ``_clean_all_tables`` fixtures below override the
session-scoped DB fixtures defined in conftest.py so that this module can
run standalone (inside Docker, in CI without a Postgres sidecar, etc.).
"""

import json
from pathlib import Path

import pytest

from project_analysis.constants import analysis_folder_allowed_filenames
from project_analysis.meta_orchestrator_agent import (
    ProjectAnalysisAgentError,
    _require_valid_analysis_outputs,
)

# ---------------------------------------------------------------------------
# Fixture overrides: disable the DB requirement for pure filesystem tests.
# ---------------------------------------------------------------------------

pytestmark = pytest.mark.no_db


@pytest.fixture(scope="session")
def test_engine():
    """No database needed — yield None so autouse _clean_all_tables is a no-op."""
    yield None


@pytest.fixture(autouse=True)
def _clean_all_tables(test_engine):  # noqa: F811
    """No-op override: these tests are DB-free."""
    yield


def test_analysis_folder_allowed_filenames_includes_auxiliary_artifacts():
    allowed = analysis_folder_allowed_filenames()
    assert "dependencies.json" in allowed
    assert "pr_analysis_threat_model.json" in allowed
    assert "autofix_results.json" in allowed
    assert "unified_findings.json" in allowed


def test_require_valid_analysis_outputs_accepts_baseline_auxiliary_files(monkeypatch, tmp_path):
    root = tmp_path / "organization_workspace"
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(root))

    project_id = 42
    org_id = 7
    analysis_dir = root / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    (analysis_dir / "architecture.mmd").write_text('flowchart TD\n  A["App"]', encoding="utf-8")
    (analysis_dir / "threat_model.json").write_text(
        json.dumps({"schema_version": 1, "findings": [], "metadata": {"total_findings": 0}}),
        encoding="utf-8",
    )
    (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
        json.dumps({"schema_version": 1, "findings": [], "metadata": {"total_findings": 0}}),
        encoding="utf-8",
    )
    (analysis_dir / "dependencies.json").write_text("{}", encoding="utf-8")
    (analysis_dir / "pr_analysis_threat_model.json").write_text("{}", encoding="utf-8")
    (analysis_dir / "pr_analysis_threat_model_123.json").write_text("{}", encoding="utf-8")
    (analysis_dir / "autofix_results.json").write_text("{}", encoding="utf-8")
    (analysis_dir / "unified_findings.json").write_text("{}", encoding="utf-8")

    artifacts = _require_valid_analysis_outputs(project_id, org_id=org_id)
    assert artifacts["architecture_mermaid"].startswith("flowchart TD")
    assert artifacts["threat_model"] is not None
    assert artifacts["validated_deduplicated_threat_model"] is not None


def test_require_valid_analysis_outputs_accepts_runtime_config_cache_dir(monkeypatch, tmp_path):
    root = tmp_path / "organization_workspace"
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(root))

    project_id = 55
    org_id = 4
    analysis_dir = root / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    cache_dir = analysis_dir / "runtime_config_cache"
    cache_dir.mkdir(parents=True)

    (analysis_dir / "architecture.mmd").write_text('flowchart TD\n  A["App"]', encoding="utf-8")
    (analysis_dir / "threat_model.json").write_text(
        json.dumps({"schema_version": 1, "findings": [], "metadata": {"total_findings": 0}}),
        encoding="utf-8",
    )
    (analysis_dir / "validated_deduplicated_threat_model.json").write_text(
        json.dumps({"schema_version": 1, "findings": [], "metadata": {"total_findings": 0}}),
        encoding="utf-8",
    )
    (cache_dir / "abc123.json").write_text("{}", encoding="utf-8")

    artifacts = _require_valid_analysis_outputs(project_id, org_id=org_id)
    assert artifacts["threat_model"] is not None


def test_require_valid_analysis_outputs_rejects_unknown_files(monkeypatch, tmp_path):
    root = tmp_path / "organization_workspace"
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(root))

    project_id = 99
    org_id = 3
    analysis_dir = root / str(org_id) / "project_workspace" / str(project_id) / "analysis"
    analysis_dir.mkdir(parents=True)

    (analysis_dir / "architecture.mmd").write_text('flowchart TD\n  A["App"]', encoding="utf-8")
    (analysis_dir / "threat_model.json").write_text("{}", encoding="utf-8")
    (analysis_dir / "validated_deduplicated_threat_model.json").write_text("{}", encoding="utf-8")
    (analysis_dir / "scratch_notes.txt").write_text("temp", encoding="utf-8")

    with pytest.raises(ProjectAnalysisAgentError, match="Unexpected files"):
        _require_valid_analysis_outputs(project_id, org_id=org_id)
