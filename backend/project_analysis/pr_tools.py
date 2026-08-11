"""
PR Analysis–specific MCP tools. Only allow saving/reading pr_analysis_threat_model.json
with validation against the PR threat model schema (findings may include pr_status).
Does not modify the shared project_analysis tools.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, List

from project_analysis.constants import PR_ANALYSIS_ARTIFACT_FILENAME
from project_analysis.pr_canonical_schemas import PR_THREAT_MODEL_FILE_SCHEMA
from project_analysis.workspace import analysis_root

try:
    from jsonschema import Draft202012Validator
except ImportError:
    Draft202012Validator = None  # type: ignore[misc, assignment]


def _get_pr_analysis_path(project_id: int) -> Path:
    root = analysis_root(project_id)
    root.mkdir(parents=True, exist_ok=True)
    return root / PR_ANALYSIS_ARTIFACT_FILENAME


def _validate_pr_threat_model(payload: dict) -> None:
    """Validate payload against PR threat model schema. Raises ValueError on failure."""
    if Draft202012Validator is None:
        return
    validator = Draft202012Validator(PR_THREAT_MODEL_FILE_SCHEMA)
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        first = errors[0]
        path = ".".join(str(p) for p in first.path) if first.path else "$"
        raise ValueError(f"PR threat model validation failed at '{path}': {first.message}")


async def save_pr_analysis_artifact(args: dict[str, Any]) -> dict[str, Any]:
    """Save the PR analysis threat model to the project analysis folder."""
    try:
        project_id = int(args.get("project_id", 0))
    except (TypeError, ValueError):
        return {"content": [{"type": "text", "text": "ERROR: project_id must be an integer."}]}
    content = args.get("content") or ""
    if not content.strip():
        return {"content": [{"type": "text", "text": "ERROR: content is required."}]}
    try:
        payload = json.loads(content)
        if not isinstance(payload, dict):
            raise ValueError("JSON payload must be an object.")
        _validate_pr_threat_model(payload)
    except (json.JSONDecodeError, ValueError) as e:
        return {"content": [{"type": "text", "text": f"ERROR: pr_analysis_threat_model must match PR schema: {e}"}]}
    path = _get_pr_analysis_path(project_id)
    try:
        path.write_text(content, encoding="utf-8")
        return {"content": [{"type": "text", "text": f"Saved PR analysis threat model to {path}"}]}
    except Exception as e:
        return {"content": [{"type": "text", "text": f"ERROR: Failed to save file: {e}"}]}


async def read_pr_analysis_artifact(args: dict[str, Any]) -> dict[str, Any]:
    """Read the PR analysis threat model file from the project analysis folder."""
    try:
        project_id = int(args.get("project_id", 0))
    except (TypeError, ValueError):
        return {"content": [{"type": "text", "text": "ERROR: project_id must be an integer."}]}
    path = _get_pr_analysis_path(project_id)
    if not path.is_file():
        return {"content": [{"type": "text", "text": f"File not found: {path}"}]}
    try:
        text = path.read_text(encoding="utf-8")
        return {"content": [{"type": "text", "text": text}]}
    except Exception as e:
        return {"content": [{"type": "text", "text": f"ERROR: Failed to read file: {e}"}]}


def get_pr_analysis_tools() -> List[Any]:
    """Return PR analysis tool functions."""
    return [save_pr_analysis_artifact, read_pr_analysis_artifact]
