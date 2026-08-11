"""
Workspace helpers for Project Analysis.

Includes ``AnalysisScope`` — the canonical typed container for (project_id, org_id)
that replaces loose positional-int callsites. All workspace path helpers accept
an ``AnalysisScope`` OR the legacy ``project_id`` + optional ``org_id`` args
for backward compatibility during the migration.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from database.db import SessionLocal
from database.models.project_models import Project
from project_analysis.constants import PROJECT_WORKSPACE_DIRNAME

# ---------------------------------------------------------------------------
# AnalysisScope — typed project + org identity
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AnalysisScope:
    """Typed, immutable container for (project_id, org_id).

    Use this instead of passing raw ``project_id: int`` + optional ``org_id`` pairs.
    Eliminates path-drift bugs where org_id is accidentally omitted.

    Create from a project dict::

        scope = AnalysisScope.from_project(project_id=37, org_id=1)

    Or from a database Project row::

        scope = AnalysisScope.from_db(project)
    """

    project_id: int
    org_id: int | None = None

    @classmethod
    def from_project(cls, project_id: int, org_id: int | None = None) -> "AnalysisScope":
        return cls(project_id=project_id, org_id=org_id)

    @classmethod
    def from_db(cls, project: Any) -> "AnalysisScope":
        """Create an AnalysisScope from a database Project ORM object."""
        return cls(
            project_id=int(project.id),
            org_id=int(project.org_id) if hasattr(project, "org_id") and project.org_id is not None else None,
        )


def _organisation_workspace_root() -> Path:
    return Path(os.getenv("ORG_WORKSPACE_ROOT", "organization_workspace")).resolve()


def _legacy_project_root(project_id: int) -> Path:
    return Path.cwd() / PROJECT_WORKSPACE_DIRNAME / str(project_id)


def _lookup_project_org_id(project_id: int) -> int | None:
    session = SessionLocal()
    try:
        return session.query(Project.org_id).filter(Project.id == project_id).scalar()
    except Exception:
        return None
    finally:
        session.close()


def get_project_org_id(project_id: int) -> int | None:
    """Return the owning organization id for a project, or None if unknown."""
    return _lookup_project_org_id(project_id)


def project_root(project_id: int, org_id: int | None = None) -> Path:
    resolved_org_id = org_id if org_id is not None else _lookup_project_org_id(project_id)
    if resolved_org_id is None:
        return _legacy_project_root(project_id)
    return _organisation_workspace_root() / str(resolved_org_id) / PROJECT_WORKSPACE_DIRNAME / str(project_id)


def _seed_project_claude_dir(root: Path) -> None:
    """Copy the repo-level .claude directory into a new project workspace once,
    then rewrite settings.json with an absolute hook path so the SDK always
    finds the hook regardless of what cwd the process was launched from.

    # Path(__file__).parents[1] = /app (backend/ in container)
    # .claude/ is inside backend/ so it is included in the Docker build context
    """
    source = Path(__file__).parents[1] / ".claude"
    destination = root / ".claude"
    if not source.is_dir() or destination.exists():
        return
    shutil.copytree(source, destination)

    hook_path = str(destination / "hooks" / "confine-bash.sh")
    config = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": hook_path}]}]}}
    (destination / "settings.json").write_text(json.dumps(config, indent=2))
    (destination / "hooks" / "confine-bash.sh").chmod(0o755)


def repos_root(project_id: int, org_id: int | None = None) -> Path:
    return project_root(project_id, org_id=org_id) / "repos"


def runtime_config_root(project_id: int, org_id: int | None = None) -> Path:
    return project_root(project_id, org_id=org_id) / "runtime_configs"


def inputs_root(project_id: int, org_id: int | None = None) -> Path:
    return project_root(project_id, org_id=org_id) / "inputs"


def analysis_root(project_id: int, org_id: int | None = None) -> Path:
    """Project-level analysis output: threat model JSON, architecture diagram, etc."""
    return project_root(project_id, org_id=org_id) / "analysis"


def scanner_findings_root(project_id: int, org_id: int | None = None) -> Path:
    """Per-scanner raw output files: ``analysis/scanner_findings/<scanner>/``."""
    return analysis_root(project_id, org_id=org_id) / "scanner_findings"


def unified_findings_path(project_id: int, org_id: int | None = None) -> Path:
    """Canonical normalised findings: ``analysis/unified_findings.json``."""
    return analysis_root(project_id, org_id=org_id) / "unified_findings.json"


def analysis_artifacts_root(project_id: int, job_id: int, org_id: int | None = None) -> Path:
    return project_root(project_id, org_id=org_id) / "analysis_runs" / str(job_id)


def ensure_workspace_dirs(
    project_id: int,
    job_id: int | None = None,
    org_id: int | None = None,
) -> Dict[str, Path]:
    root = project_root(project_id, org_id=org_id)
    runtime = runtime_config_root(project_id, org_id=org_id)
    inputs = inputs_root(project_id, org_id=org_id)
    analysis = analysis_root(project_id, org_id=org_id)
    root.mkdir(parents=True, exist_ok=True)
    _seed_project_claude_dir(root)
    # repos dir is NOT created here; the zero-clone architecture fetches code
    # via VCS API.  The deprecated clone helpers create repos_root themselves
    # when the legacy path is exercised.
    runtime.mkdir(parents=True, exist_ok=True)
    inputs.mkdir(parents=True, exist_ok=True)
    analysis.mkdir(parents=True, exist_ok=True)
    scanner_findings = scanner_findings_root(project_id, org_id=org_id)
    scanner_findings.mkdir(parents=True, exist_ok=True)

    result = {
        "project_root": root,
        "runtime_root": runtime,
        "inputs_root": inputs,
        "analysis_root": analysis,
        "scanner_findings_root": scanner_findings,
    }
    if job_id is not None:
        artifacts = analysis_artifacts_root(project_id, job_id, org_id=org_id)
        artifacts.mkdir(parents=True, exist_ok=True)
        result["artifacts_root"] = artifacts
    return result


def stable_payload_hash(payload: Dict[str, Any]) -> str:
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


REPO_CONNECTIONS_FILENAME = "repo_connections.json"


def write_repo_connections_file(
    project_id: int,
    cloned_repos: list,
    edges: list,
    org_id: int | None = None,
) -> Path:
    """
    Write user-defined repo connections (from React Flow canvas) to the project analysis
    inputs folder for agent reference. Creates inputs_root(project_id)/repo_connections.json
    with repos (full_name, codebase_path) and connections (from, to, edge_type, label).
    """
    root = inputs_root(project_id, org_id=org_id)
    root.mkdir(parents=True, exist_ok=True)
    path = root / REPO_CONNECTIONS_FILENAME
    payload = {
        "repos": [
            {
                "full_name": r.get("full_name", ""),
                "codebase_path": r.get("codebase_path", ""),
                "repository_id": r.get("repository_id"),
            }
            for r in (cloned_repos or [])
        ],
        "connections": [
            {
                "from": e.get("from", ""),
                "to": e.get("to", ""),
                "edge_type": e.get("edge_type", "dependency"),
                "label": e.get("label"),
            }
            for e in (edges or [])
        ],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return path


def input_fingerprint_for_analysis(
    project_id: int,
    cloned_repos: list,
    runtime_config_hashes: list,
) -> str:
    """
    Deterministic fingerprint for resume invalidation: if inputs change,
    completed stages may be invalid. Uses project_id, repo identities + commit SHAs,
    and runtime config content hashes.
    """
    repo_part = [
        {
            "full_name": r.get("full_name"),
            "branch": r.get("branch"),
            "commit_sha": r.get("commit_sha") or "",
        }
        for r in (cloned_repos or [])
    ]
    payload = {
        "project_id": project_id,
        "repos": sorted(repo_part, key=lambda x: (x.get("full_name") or "", x.get("branch") or "")),
        "runtime_config_hashes": sorted(runtime_config_hashes or []),
    }
    return stable_payload_hash(payload)
