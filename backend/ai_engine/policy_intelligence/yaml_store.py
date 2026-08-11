"""
YAML load/save with schema validation (Phase 1).
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any

import yaml

from policy_intelligence.rules_schema import RuleRecord, validate_rules_document

logger = logging.getLogger(__name__)


def load_yaml(path: str | Path) -> Any:
    """Load YAML file; returns Python objects (mapping, list, scalars)."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(p)
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f)


def save_yaml(path: str | Path, data: Any) -> None:
    """Write YAML. When data looks like a rules document, validate before write."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, dict) and "rules" in data:
        try:
            validate_rules_document(data)
        except ValueError as e:
            raise ValueError(f"rules YAML validation failed: {e}") from e
    fd, tmp_path = tempfile.mkstemp(dir=str(p.parent), suffix=p.suffix or ".tmp")
    try:
        with open(fd, "w", encoding="utf-8", closefd=True) as f:
            yaml.safe_dump(
                data,
                f,
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )
        Path(tmp_path).replace(p)
    except Exception:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove temporary YAML file %s", tmp_path)
        raise


def load_rules(path: str | Path) -> list[RuleRecord]:
    """Load and validate rules file; returns normalized records."""
    raw = load_yaml(path)
    if raw is None:
        return []
    return validate_rules_document(raw)


def save_rules(path: str | Path, records: list[RuleRecord]) -> None:
    from policy_intelligence.rules_schema import rules_records_to_yaml_dict

    save_yaml(path, rules_records_to_yaml_dict(records))
