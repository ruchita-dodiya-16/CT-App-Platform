"""AutoFix Enterprise Ops Pack (D1-T5).

Typed config, feature flags, redaction, structured logging, metrics,
health/status, and RBAC approval hook.
"""

from project_analysis.Auto.ops.config import (
    AutoFixOpsConfig,
    AutoFixOpsConfigError,
    load_autofix_ops_config,
    validate_autofix_config,
)
from project_analysis.Auto.ops.feature_flags import (
    FeatureFlag,
    FeatureFlagMatrix,
    get_feature_flag_docs,
    get_feature_flags,
)
from project_analysis.Auto.ops.health import (
    get_autofix_health,
    get_config_status,
    get_github_apply_health,
    get_ingest_health,
    get_orchestration_health,
    get_watchdog_health,
)
from project_analysis.Auto.ops.logging import (
    get_autofix_logger,
    log_error,
    log_event,
    redact_before_log,
)
from project_analysis.Auto.ops.metrics import (
    AutoFixMetrics,
    get_metrics,
    get_metrics_snapshot,
    increment_counter,
    observe_duration,
    record_metric,
)
from project_analysis.Auto.ops.rbac import (
    ApprovalResult,
    AutoFixApprovalPolicy,
    can_approve_tier2_apply,
    set_policy,
)
from project_analysis.Auto.ops.redaction import (
    redact_mapping,
    redact_secrets,
    safe_error_message,
)

__all__ = [
    "AutoFixMetrics",
    "AutoFixOpsConfig",
    "AutoFixOpsConfigError",
    "ApprovalResult",
    "AutoFixApprovalPolicy",
    "FeatureFlag",
    "FeatureFlagMatrix",
    "can_approve_tier2_apply",
    "get_autofix_health",
    "get_autofix_logger",
    "get_config_status",
    "get_feature_flag_docs",
    "get_feature_flags",
    "get_github_apply_health",
    "get_ingest_health",
    "get_metrics",
    "get_metrics_snapshot",
    "get_orchestration_health",
    "get_watchdog_health",
    "increment_counter",
    "load_autofix_ops_config",
    "log_error",
    "log_event",
    "observe_duration",
    "record_metric",
    "redact_before_log",
    "redact_mapping",
    "redact_secrets",
    "safe_error_message",
    "set_policy",
    "validate_autofix_config",
]
