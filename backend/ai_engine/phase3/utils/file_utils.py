"""
File loading utilities for Phase 3 analysis artifacts.

Reads JSON and text artifacts from the project analysis workspace
without importing the project_analysis package directly.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from project_analysis.workspace import analysis_root as project_analysis_root

logger = logging.getLogger(__name__)

BASELINE_THREAT_MODEL_FILENAME = "validated_deduplicated_threat_model.json"
ARCHITECTURE_FILENAME = "architecture.mmd"
PR_ANALYSIS_FILENAME = "pr_analysis_threat_model.json"
PR_ANALYSIS_FILENAME_TEMPLATE = "pr_analysis_threat_model_{pr_number}.json"


def analysis_dir(project_id: int) -> Path:
    """Resolve the analysis artifact directory for a project.

    Reuse the project-analysis workspace resolver so Phase 3 reads from the
    org-persisted workspace path as well.
    """
    return project_analysis_root(project_id)


def baseline_threat_model_path(project_id: int) -> Path:
    return analysis_dir(project_id) / BASELINE_THREAT_MODEL_FILENAME


def architecture_path(project_id: int) -> Path:
    return analysis_dir(project_id) / ARCHITECTURE_FILENAME


def pr_analysis_path(project_id: int, pr_number: int = 0) -> Path:
    """Return the on-disk path for a PR analysis artifact.

    When ``pr_number`` is provided (non-zero), the path is PR-specific
    (``pr_analysis_threat_model_{pr_number}.json``) to prevent concurrent
    or sequential PRs in the same project from overwriting each other.
    Falls back to the legacy generic filename when ``pr_number`` is 0.
    """
    if pr_number:
        return analysis_dir(project_id) / PR_ANALYSIS_FILENAME_TEMPLATE.format(pr_number=pr_number)
    return analysis_dir(project_id) / PR_ANALYSIS_FILENAME


def load_json_artifact(path: Path) -> dict | None:
    """Load a JSON artifact from disk. Returns ``None`` on missing or malformed files."""
    if not _file_exists(path):
        logger.info("Artifact not found: %s", path)
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
        logger.warning("Artifact at %s is not a JSON object", path)
        return None
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to load artifact %s: %s", path, exc)
        return None


def load_text_artifact(path: Path) -> str:
    """Load a text artifact from disk. Returns empty string on failure."""
    if not _file_exists(path):
        logger.info("Text artifact not found: %s", path)
        return ""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError as exc:
        logger.warning("Failed to read %s: %s", path, exc)
        return ""


def _file_exists(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False
