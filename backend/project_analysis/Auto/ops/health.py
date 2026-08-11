"""Health and status functions for AutoFix operations.

All outputs are serializable dicts with NO secrets or credentials.
"""

from __future__ import annotations

from typing import Any

from project_analysis.Auto.ops.config import load_autofix_ops_config, validate_autofix_config
from project_analysis.Auto.ops.feature_flags import get_feature_flag_docs
from project_analysis.Auto.ops.metrics import get_metrics_snapshot


def get_autofix_health() -> dict[str, Any]:
    """Aggregate health from all AutoFix subsystems."""
    return {
        "ingest": get_ingest_health(),
        "orchestration": get_orchestration_health(),
        "github_apply": get_github_apply_health(),
        "watchdog": get_watchdog_health(),
        "config_status": get_config_status(),
        "metrics": get_metrics_snapshot(),
    }


def get_ingest_health() -> dict[str, Any]:
    """Health of the ingest layer (T1)."""
    supported_formats = ["sarif", "osv", "threat_model"]
    try:
        from project_analysis.Auto.ingest.parsers import PARSER_CLASSES

        parser_count = len(PARSER_CLASSES)
    except Exception:
        parser_count = len(supported_formats)

    return {
        "status": "ok",
        "supported_formats": supported_formats,
        "parser_count": parser_count,
    }


def get_orchestration_health() -> dict[str, Any]:
    """Health of the orchestration layer (T2)."""
    cfg = load_autofix_ops_config()
    return {
        "status": "ok",
        "max_concurrent": cfg.max_concurrent,
        "max_prs_per_minute": cfg.max_prs_per_minute,
        "max_llm_cost_usd": cfg.max_llm_cost_usd,
        "enable_evidence": cfg.enable_evidence,
        "fail_fast": cfg.fail_fast,
    }


def get_github_apply_health() -> dict[str, Any]:
    """Health of the GitHub apply path (T3).

    Reports whether platform auth is configured -- never exposes tokens.
    """
    auth_configured = False
    try:
        import importlib.util

        auth_configured = importlib.util.find_spec("services.vcs_integration") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        pass

    cfg = load_autofix_ops_config()
    return {
        "status": "ok",
        "platform_auth_available": auth_configured,
        "api_base": cfg.github_api_base,
        "timeout_seconds": cfg.github_timeout_seconds,
        "max_retries": cfg.github_max_retries,
    }


def get_watchdog_health() -> dict[str, Any]:
    """Health of the watchdog subsystem (T4)."""
    cfg = load_autofix_ops_config()
    return {
        "status": "ok",
        "enabled": cfg.enable_watchdog,
        "dry_run": cfg.watchdog_dry_run,
        "window_seconds": cfg.watchdog_window_seconds,
        "poll_interval": cfg.watchdog_poll_interval,
        "revert_on_red": cfg.watchdog_revert_on_red,
        "required_monitors": list(cfg.watchdog_required_monitors),
        "optional_monitors": list(cfg.watchdog_optional_monitors),
    }


def get_config_status() -> dict[str, Any]:
    """Full configuration validation and flag status (no secrets)."""
    cfg = load_autofix_ops_config()
    warnings = validate_autofix_config(cfg)
    return {
        "config": cfg.to_dict(),
        "warnings": warnings,
        "feature_flags": get_feature_flag_docs(),
        "valid": len(warnings) == 0,
    }
