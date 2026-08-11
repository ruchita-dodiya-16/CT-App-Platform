"""
Rule Loader — Task B1.

Loads ``org_rules.yaml`` and ``project_rules.yaml`` from the workspace layout
managed by Phase 1A's ``workspace_manager``. Never mutates underlying YAML files.

All functions handle missing or unreadable files gracefully, returning empty
lists instead of raising exceptions.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from policy_intelligence.rules_schema import RuleRecord
from policy_intelligence.workspace_manager import org_rules_path, project_rules_path

from rules_engine.utils import file_exists_safely

logger = logging.getLogger(__name__)


def _safe_load_yaml(path: Path) -> Any | None:
    """Load YAML from *path*; returns ``None`` on missing file or parse error."""
    if not file_exists_safely(path):
        logger.info("Rules file not found: %s", path)
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        logger.warning("Failed to parse rules file %s: %s", path, exc)
        return None


def load_org_rules_raw(org_id: str) -> dict[str, Any] | None:
    """Load raw (unvalidated) YAML data for org rules.

    Returns ``None`` when the file is missing, empty, or unreadable.
    """
    return _safe_load_yaml(org_rules_path(org_id))


def load_project_rules_raw(org_id: str, project_id: str) -> dict[str, Any] | None:
    """Load raw (unvalidated) YAML data for project rules.

    Returns ``None`` when the file is missing, empty, or unreadable.
    """
    return _safe_load_yaml(project_rules_path(org_id, project_id))


def load_org_rules(org_id: str) -> list[RuleRecord]:
    """Load and validate org-level rules.

    Returns an empty list if the file is missing, empty, or malformed.
    """
    path = org_rules_path(org_id)
    return _load_rules_safe(path, label=f"org rules (org_id={org_id})")


def load_project_rules(org_id: str, project_id: str) -> list[RuleRecord]:
    """Load and validate project-level rules.

    Returns an empty list if the file is missing, empty, or malformed.
    """
    path = project_rules_path(org_id, project_id)
    return _load_rules_safe(path, label=f"project rules (org_id={org_id}, project_id={project_id})")


def _load_rules_safe(path: Path, *, label: str) -> list[RuleRecord]:
    """Shared loader that wraps ``yaml_store.load_rules`` with graceful fallback."""
    if not file_exists_safely(path):
        logger.info("No %s at %s", label, path)
        return []
    try:
        from policy_intelligence.yaml_store import load_rules

        return load_rules(path)
    except FileNotFoundError:
        logger.info("No %s at %s (race condition)", label, path)
        return []
    except (ValueError, yaml.YAMLError) as exc:
        logger.warning("Invalid %s at %s: %s", label, path, exc)
        return []
    except OSError as exc:
        logger.warning("Cannot read %s at %s: %s", label, path, exc)
        return []
