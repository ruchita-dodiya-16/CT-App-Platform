"""
Schema validation helpers for Project Analysis artifacts.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Tuple

from jsonschema import Draft202012Validator

from project_analysis.canonical_schemas import THREAT_MODEL_FILE_PATH_PATTERN
from project_analysis.json_schemas import SCHEMA_REGISTRY


class ProjectAnalysisSchemaError(ValueError):
    """Raised when a stage artifact fails schema validation."""


def _word_count(text: Any) -> int:
    return len(str(text or "").strip().split())


def _validate_threat_model_contract(payload: Dict[str, Any]) -> None:
    findings = payload.get("findings") or []
    metadata = payload.get("metadata") or {}
    if metadata.get("total_findings") != len(findings):
        raise ProjectAnalysisSchemaError(
            "Schema 'threat_model_file' validation failed at 'metadata.total_findings': must equal findings length"
        )

    file_path_regex = re.compile(THREAT_MODEL_FILE_PATH_PATTERN)
    for index, finding in enumerate(findings):
        if _word_count(finding.get("threat_description")) > 40:
            raise ProjectAnalysisSchemaError(
                f"Schema 'threat_model_file' validation failed at 'findings.{index}.threat_description': "
                "must be 40 words or fewer"
            )
        for loc_index, location in enumerate(finding.get("locations") or []):
            if _word_count(location.get("role")) > 8:
                raise ProjectAnalysisSchemaError(
                    f"Schema 'threat_model_file' validation failed at 'findings.{index}.locations.{loc_index}.role': "
                    "must be 8 words or fewer"
                )
            file_path = str(location.get("file") or "")
            if not file_path_regex.match(file_path):
                raise ProjectAnalysisSchemaError(
                    f"Schema 'threat_model_file' validation failed at 'findings.{index}.locations.{loc_index}.file': "
                    "must match <repo_name>/codebase/<path>"
                )


def validate_schema_or_raise(schema_name: str, payload: Dict[str, Any]) -> None:
    """Validate payload against a registered schema and raise on error."""
    schema = SCHEMA_REGISTRY.get(schema_name)
    if schema is None:
        raise ProjectAnalysisSchemaError(f"Unknown schema '{schema_name}'")

    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if not errors:
        if schema_name == "threat_model_file":
            _validate_threat_model_contract(payload)
        return

    first = errors[0]
    path = ".".join(str(p) for p in first.path) if first.path else "$"
    raise ProjectAnalysisSchemaError(f"Schema '{schema_name}' validation failed at '{path}': {first.message}")


def validate_schema(schema_name: str, payload: Dict[str, Any]) -> Tuple[bool, str | None]:
    """Validate payload and return (ok, error_message)."""
    try:
        validate_schema_or_raise(schema_name, payload)
        return True, None
    except ProjectAnalysisSchemaError as exc:
        return False, str(exc)
