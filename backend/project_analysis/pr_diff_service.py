"""
PR diff and artifact loading for Pull Request Analysis.

Fetches PR diff from GitHub and loads baseline analysis artifacts from
project_workspace/<project_id>/analysis/ for use by the PR analysis agents.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional, Tuple

from project_analysis.workspace import analysis_root

logger = logging.getLogger(__name__)


async def fetch_pr_diff_async(
    owner: str,
    repo: str,
    pull_number: int,
    token: Optional[str] = None,
) -> str:
    """Fetch raw git diff for a pull request. Uses PR-specific GitHub service."""
    from project_analysis.github_pr_service import fetch_pr_diff as _fetch_pr_diff

    return await _fetch_pr_diff(owner, repo, pull_number, token)


def fetch_pr_diff(
    owner: str,
    repo: str,
    pull_number: int,
    token: Optional[str] = None,
) -> str:
    """Synchronous wrapper to fetch PR diff (for use in Celery tasks)."""
    return asyncio.run(fetch_pr_diff_async(owner, repo, pull_number, token))


def load_pr_analysis_artifacts(project_id: int) -> Dict[str, Any]:
    """
    Load baseline analysis artifacts from project_workspace/<project_id>/analysis/.

    Returns dict with:
        - architecture_mermaid: str or None
        - threat_model: dict or None
        - validated_deduplicated_threat_model: dict or None
    """
    root = analysis_root(project_id)
    out: Dict[str, Any] = {
        "architecture_mermaid": None,
        "threat_model": None,
        "validated_deduplicated_threat_model": None,
    }

    mmd_path = root / "architecture.mmd"
    if mmd_path.is_file():
        try:
            out["architecture_mermaid"] = mmd_path.read_text(encoding="utf-8").strip()
        except (OSError, Exception) as e:
            logger.warning("Failed to read architecture.mmd for project %s: %s", project_id, e)

    for key, filename in (
        ("threat_model", "threat_model.json"),
        ("validated_deduplicated_threat_model", "validated_deduplicated_threat_model.json"),
    ):
        path = root / filename
        if not path.is_file():
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                out[key] = data
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("Failed to load %s for project %s: %s", filename, project_id, e)

    return out


def require_pr_analysis_artifacts(project_id: int) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    """
    Load and require architecture + both threat model files. Raises ValueError if any missing.

    Returns:
        (architecture_mermaid, threat_model, validated_deduplicated_threat_model)
    """
    artifacts = load_pr_analysis_artifacts(project_id)
    if not artifacts.get("architecture_mermaid"):
        raise ValueError("architecture.mmd not found or empty. Run project analysis first.")
    if not artifacts.get("threat_model"):
        raise ValueError("threat_model.json not found. Run project analysis first.")
    if not artifacts.get("validated_deduplicated_threat_model"):
        raise ValueError("validated_deduplicated_threat_model.json not found. Run project analysis first.")
    return (
        artifacts["architecture_mermaid"],
        artifacts["threat_model"],
        artifacts["validated_deduplicated_threat_model"],
    )
