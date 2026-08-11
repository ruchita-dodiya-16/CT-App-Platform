from pathlib import Path

from project_analysis import workspace


def test_project_root_uses_org_workspace(monkeypatch, tmp_path):
    root = tmp_path / "organization_workspace"
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(root))

    expected = (root / "42" / "project_workspace" / "7").resolve()

    assert workspace.project_root(7, org_id=42) == expected
    assert workspace.analysis_root(7, org_id=42) == expected / "analysis"
    assert workspace.repos_root(7, org_id=42) == expected / "repos"


def test_ensure_workspace_dirs_creates_persisted_org_layout(monkeypatch, tmp_path):
    root = tmp_path / "organization_workspace"
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(root))
    monkeypatch.setattr(workspace, "_seed_project_claude_dir", lambda _root: None)

    paths = workspace.ensure_workspace_dirs(9, job_id=11, org_id=5)
    project_root = (root / "5" / "project_workspace" / "9").resolve()

    assert paths["project_root"] == project_root
    # repos_root is no longer created by ensure_workspace_dirs (zero-clone arch)
    assert "repos_root" not in paths
    assert (project_root / "repos").exists() is False
    assert paths["runtime_root"] == project_root / "runtime_configs"
    assert paths["inputs_root"] == project_root / "inputs"
    assert paths["analysis_root"] == project_root / "analysis"
    assert paths["artifacts_root"] == project_root / "analysis_runs" / "11"

    for path in paths.values():
        assert Path(path).is_dir()


def test_project_root_falls_back_to_legacy_workspace(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(workspace, "_lookup_project_org_id", lambda _project_id: None)

    assert workspace.project_root(13) == tmp_path / "project_workspace" / "13"
