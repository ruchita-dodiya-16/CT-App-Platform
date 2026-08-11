"""Map FixIntent.action to registered FixPattern (deterministic codemod)."""

from __future__ import annotations

from project_analysis.Auto.models import FixPattern
from project_analysis.Auto.registry import PATTERN_REGISTRY
from project_analysis.Auto.v2_models import FixIntent, FixIntentAction

# Order = preference when multiple share a language
INTENT_TO_PATTERN_IDS: dict[FixIntentAction, tuple[str, ...]] = {
    FixIntentAction.MOVE_TO_ENV: (
        "hardcoded_secret",
        "hardcoded_secret_js",
        "hardcoded_secret_ts",
    ),
    FixIntentAction.RESTRICT_CORS: ("cors_wildcard",),
    FixIntentAction.ADD_AUTH_CHECK: (
        "missing_auth_check_js",
        "missing_auth_check_ts",
        "missing_auth_check",
    ),
    FixIntentAction.HARDEN_SESSION_STORAGE: (
        "insecure_token_storage_js",
        "insecure_token_storage_ts",
    ),
    FixIntentAction.ADD_OWNERSHIP_CHECK: ("idor_simple",),
    FixIntentAction.VALIDATE_RANGE: ("input_validation_range",),
    FixIntentAction.ADD_AUDIT_LOG: ("logging_injection",),
    FixIntentAction.ADD_RATE_LIMIT: ("rate_limit_decorator",),
    FixIntentAction.ADD_VALIDATION: ("csrf_missing",),
    FixIntentAction.GENERIC_MINIMAL_FIX: (),
}


def resolve_pattern_from_intent(intent: FixIntent, language: str) -> FixPattern | None:
    """
    Map FixIntent.action → first matching registry pattern with a codemod for `language`.
    No registry/classifier fallback — use engine fallback chain for that.
    """
    candidates = INTENT_TO_PATTERN_IDS.get(intent.action)
    if not candidates:
        return None
    for pid in candidates:
        pattern = PATTERN_REGISTRY.get(pid)
        if pattern is None:
            continue
        if pattern.language not in {language, "unknown"}:
            continue
        if pattern.codemod_function is None:
            continue
        return pattern
    return None
