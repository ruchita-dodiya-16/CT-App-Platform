"""Deterministic no-op codemods: safe fallback when automation would be unsafe or unknown."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import PatchResult, read_source


def _noop(file_path: str, reason: str) -> PatchResult:
    p = Path(file_path)
    original = read_source(p)
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={"reason": reason, "noop": True},
    )


def apply_sql_injection_fix_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del finding, context
    return _noop(file_path, "sql_parameterization_requires_manual_query_review")


def apply_safe_orm_query_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del finding, context
    return _noop(file_path, "orm_scope_requires_manual_review")


def apply_https_enforcement_python(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del finding, context
    return _noop(file_path, "tls_termination_config_context_dependent")


def apply_csrf_protection_django_python(
    file_path: str, finding: dict[str, Any], context: dict[str, Any]
) -> PatchResult:
    del finding, context
    return _noop(file_path, "django_csrf_requires_settings_and_middleware_review")


def apply_schema_validation_unsafe_ts(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del finding, context
    return _noop(file_path, "zod_joi_schema_requires_domain_model")


def apply_sql_injection_fix_java(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del finding, context
    return _noop(file_path, "jdbc_parameterization_manual")


def apply_safe_orm_query_java(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del finding, context
    return _noop(file_path, "jpa_scope_manual")


def apply_sql_injection_fix_go(file_path: str, finding: dict[str, Any], context: dict[str, Any]) -> PatchResult:
    del finding, context
    return _noop(file_path, "sql_parameterization_manual_go")
