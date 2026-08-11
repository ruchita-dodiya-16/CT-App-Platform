"""
CLI runner for Project Analysis meta orchestrator (personal/testing).

Configure everything in this file, then run from backend directory:

  python -m project_analysis.run_cli

Or:

  cd backend && python -m project_analysis.run_cli

No CLI arguments: repos, runtime configs, and edges are set below.

Mode selection (set VFS_MODE=1 or GITHUB_TOKEN):
  VFS_MODE=1 (default when ORG_ID is set): fetch code via VCS API using
    the org's stored GitHub App token — no local clone, no disk storage.
  GITHUB_TOKEN=<pat>: fall back to legacy git-clone mode (deprecated).

Optional env:
  PROJECT_ANALYSIS_USE_FALLBACK=1  — allow minimal artifacts on agent failure.
  PROJECT_ANALYSIS_SAVE_RESPONSE_TO=<path>  — save raw SDK response for debugging.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

# Ensure backend root is on path when run as __main__
_BACKEND = Path(__file__).resolve().parent.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from project_analysis.meta_orchestrator_agent import MetaOrchestratorAgent
from project_analysis.workspace import ensure_workspace_dirs, repos_root, write_repo_connections_file

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# CONFIGURATION (edit for your run)
# -----------------------------------------------------------------------------

# Project id used for workspace path: project_workspace/{PROJECT_ID}/
PROJECT_ID = 6
# Organisation id — used for VFS mode (fetches token from DB). Set to None to use legacy clone.
ORG_ID: int | None = None  # e.g. 1
# Repo full names to analyse (e.g. "owner/repo"). Branch defaults to "main".
REPO_FULL_NAMES: list[str] = [
    "jash-CT/CTTEST4",
    # "Ruchita-Dodiya/learnflow-api",
    # "jash-CT/auto",
    # "yashshah-ct/user-service",
    # "yashshah-ct/notification-service",
    # "yashshah-ct/deployment",
    # "another-org/another-repo",
]

# Optional: runtime configs to pass to the agent (list of dicts with config_name, content, etc.).
# Leave empty or None to skip.
RUNTIME_CONFIGS: list[dict] | None = [
    # {"config_name": "docker-compose", "content": "...", "id": "cfg1"},
]

# Optional: initial edges (repo/service connections) as hints for the system graph.
# Each dict can have: "from", "to", "edge_type", "confidence", "evidence".
EDGES: list[dict] | None = [
    # {"from": "repo-a", "to": "repo-b", "edge_type": "api_call", "confidence": 0.9, "evidence": []},
    # {"from": "order-service", "to": "user-service", "edge_type": "api_call", "confidence": 0.9, "evidence": []},
    # {"from": "order-service", "to": "notification-service", "edge_type": "api_call", "confidence": 0.9, "evidence": []},
    # {"from": "order-service", "to": "deployment", "edge_type": "api_call", "confidence": 0.9, "evidence": []},
    # {"from": "user-service", "to": "notification-service", "edge_type": "api_call", "confidence": 0.9, "evidence": []},
    # {"from": "user-service", "to": "deployment", "edge_type": "api_call", "confidence": 0.9, "evidence": []},
    # {"from": "notification-service", "to": "deployment", "edge_type": "api_call", "confidence": 0.9, "evidence": []},
]

# Optional: path to a JSON file containing runtime configs (overrides RUNTIME_CONFIGS if set).
# File should be a JSON array of config objects or a single object (wrapped into a list).
RUNTIME_CONFIG_JSON_PATH: str | None = None  # e.g. "runtime_configs.json"

# Where to write the result JSON (default: project_workspace/{PROJECT_ID}/last_cli_output.json).
OUTPUT_JSON_PATH: str | None = None  # None = auto path

# Set to True to allow minimal artifacts when SDK fails (debug).
USE_FALLBACK = os.getenv("PROJECT_ANALYSIS_USE_FALLBACK", "0").strip().lower() in ("1", "true", "yes")


# -----------------------------------------------------------------------------
# HELPERS
# -----------------------------------------------------------------------------


def _load_runtime_configs() -> list[dict]:
    if RUNTIME_CONFIG_JSON_PATH and Path(RUNTIME_CONFIG_JSON_PATH).exists():
        with open(RUNTIME_CONFIG_JSON_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else [data]
    return RUNTIME_CONFIGS or []


def _repo_dir_name(full_name: str) -> str:
    """Safe directory name from repo full_name (e.g. owner/repo -> owner_repo)."""
    if not full_name or not isinstance(full_name, str):
        return "repo"
    return full_name.strip().replace("/", "_") or "repo"


def _ensure_repos_exist_legacy(project_id: int, repo_full_names: list[str]) -> list[dict]:
    """DEPRECATED: Build cloned_repos list via git clone. Use VFS mode instead (set ORG_ID)."""
    import warnings

    warnings.warn(
        "_ensure_repos_exist_legacy uses git clone which is deprecated. Set ORG_ID to use VFS mode.",
        DeprecationWarning,
        stacklevel=2,
    )
    from project_analysis.helpers.github_cloning import clone_one_repository

    root = repos_root(project_id)
    root.mkdir(parents=True, exist_ok=True)
    token = os.getenv("GITHUB_TOKEN")
    cloned: list[dict] = []
    for idx, full_name in enumerate(repo_full_names, start=1):
        repo_dir_name = _repo_dir_name(full_name)
        codebase_dir = root / repo_dir_name / "codebase"
        if codebase_dir.exists() and any(codebase_dir.iterdir()):
            cloned.append(
                {
                    "full_name": full_name,
                    "provider": "github",
                    "branch": "main",
                    "codebase_path": str(codebase_dir),
                    "repository_id": idx,
                    "repo_dir_name": repo_dir_name,
                }
            )
            logger.info("Using existing %s -> %s", full_name, codebase_dir)
        else:
            repo = {
                "full_name": full_name,
                "provider": "github",
                "selected_branch": "main",
                "default_branch": "main",
            }
            try:
                result = clone_one_repository(project_id, idx, repo, token)
                cloned.append(result)
                logger.info("Cloned %s -> %s", full_name, result.get("codebase_path"))
            except Exception as e:
                logger.error("Clone failed for %s: %s", full_name, e)
                raise
    return cloned


async def _ensure_vfs_context(
    project_id: int,
    org_id: int,
    repo_full_names: list[str],
    branch: str = "main",
) -> tuple[list[dict], object]:
    """Initialise a VFSAnalysisContext for the given repos using the org's VCS token.

    Returns (cloned_repos_payload, vfs_manager) so the caller can clean up the
    context after the analysis run.
    """
    from project_analysis.vfs_session import get_vfs_session_manager

    analysis_id = f"cli-{project_id}-{org_id}"
    vcs_repos = [
        {
            "owner": full_name.split("/")[0],
            "repo": full_name.split("/")[1] if "/" in full_name else full_name,
            "ref": branch,
        }
        for full_name in repo_full_names
    ]
    manager = get_vfs_session_manager()
    ctx = await manager.create_analysis_context(
        analysis_id=analysis_id,
        repos=vcs_repos,
        org_id=org_id,
        provider="github",
    )
    logger.info(
        "VFS context created (analysis_id=%s): %d repos, sessions=%s",
        analysis_id,
        len(ctx.sessions),
        ctx.list_repos(),
    )
    return ctx.to_repo_context_list(), manager, analysis_id


def run() -> dict:
    """Run the meta orchestrator with the configured repos, runtime configs, and edges.

    If ORG_ID is set: uses zero-clone VFS mode (fetches code via GitHub API).
    Otherwise: falls back to deprecated git-clone mode (requires GITHUB_TOKEN).
    """
    runtime_configs = _load_runtime_configs()
    initial_edges = EDGES or []

    ensure_workspace_dirs(PROJECT_ID, job_id=None)

    if ORG_ID is not None:
        # Zero-clone VFS mode
        cloned_repos, vfs_manager, analysis_id = asyncio.run(_ensure_vfs_context(PROJECT_ID, ORG_ID, REPO_FULL_NAMES))
        if not cloned_repos:
            raise ValueError("No repos initialised in VFS context. Check ORG_ID and REPO_FULL_NAMES.")
        logger.info("VFS mode: %d repo sessions ready (no disk clone)", len(cloned_repos))
    else:
        # Legacy clone mode (deprecated)
        cloned_repos = _ensure_repos_exist_legacy(PROJECT_ID, REPO_FULL_NAMES)
        vfs_manager = None
        analysis_id = None
        if not cloned_repos:
            raise ValueError("No repos to analyze. Set REPO_FULL_NAMES or ORG_ID.")

    # Populate inputs/repo_connections.json so agents see the same "map" as frontend runs
    write_repo_connections_file(PROJECT_ID, cloned_repos, initial_edges)

    orchestrator = MetaOrchestratorAgent()
    try:
        result = asyncio.run(
            orchestrator.run(
                project_id=PROJECT_ID,
                cloned_repos=cloned_repos,
                runtime_configs=runtime_configs,
                initial_edges=initial_edges,
                use_fallback=USE_FALLBACK,
            )
        )
    finally:
        if vfs_manager and analysis_id:
            try:
                asyncio.run(vfs_manager.remove_context(analysis_id))
            except Exception as _e:
                logger.debug("VFS cleanup error (non-fatal): %s", _e)

    return result


def main() -> None:
    out_path = OUTPUT_JSON_PATH
    if not out_path:
        out_path = str(repos_root(PROJECT_ID).parent / "last_cli_output.json")

    logger.info("Starting project analysis (project_id=%s, repos=%s)", PROJECT_ID, REPO_FULL_NAMES)
    result = run()

    # Serialize for JSON (e.g. datetime or non-serializable values)
    def _serialize(obj):
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        if isinstance(obj, dict):
            return {k: _serialize(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [_serialize(x) for x in obj]
        return obj

    payload = _serialize(result)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    logger.info("Done. Output written to %s", out_path)
    finding_count = (result.get("deterministic_findings") or {}).get("count", 0)
    logger.info("Findings count: %s", finding_count)


if __name__ == "__main__":
    main()
