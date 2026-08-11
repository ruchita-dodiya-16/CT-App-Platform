from __future__ import annotations

from pathlib import Path

from .codemods import (
    apply_audit_logging_python,
    apply_cors_restriction_go,
    apply_cors_restriction_java,
    apply_cors_restriction_js,
    apply_cors_restriction_nest_ts,
    apply_cors_wildcard_fix,
    apply_csrf_protection_django_python,
    apply_csrf_protection_express_js,
    apply_db_credentials_env_python,
    apply_env_extraction_fix,
    apply_flask_runtime_hardening_python,
    apply_hardcoded_secret_fix,
    apply_hardcoded_secret_go,
    apply_hardcoded_secret_java,
    apply_https_enforcement_go,
    apply_https_enforcement_js,
    apply_https_enforcement_python,
    apply_idor_simple_fix,
    apply_idor_simple_js,
    apply_idor_simple_ts,
    apply_input_type_validation_python,
    apply_input_type_validation_ts,
    apply_input_validation_range_fix,
    apply_insecure_localstorage_token_react,
    apply_insecure_token_storage_js_ts_fix,
    apply_jwt_expiry_check_python,
    apply_logging_injection_fix,
    apply_missing_auth_nest_ts,
    apply_missing_auth_python_fix,
    apply_missing_auth_spring_java,
    apply_rate_limit_decorator_fix,
    apply_rate_limit_express_js,
    apply_rate_limit_go,
    apply_rate_limit_nest_ts,
    apply_rate_limit_spring_java,
    apply_role_based_access_python,
    apply_role_based_access_ts,
    apply_safe_orm_query_java,
    apply_safe_orm_query_python,
    apply_schema_validation_unsafe_ts,
    apply_sql_injection_fix_go,
    apply_sql_injection_fix_java,
    apply_sql_injection_fix_python,
    apply_unsafe_pickle_fix_python,
    apply_xss_prevention_react_tsx,
)
from .codemods.ast_js_ts import (
    ast_hardcoded_secret_js_ts_fix,
    ast_missing_auth_js_ts_fix,
)
from .models import FixPattern, FixType, MatchConditions, PatternFixability, ValidationRules

PATTERN_REGISTRY: dict[str, FixPattern] = {
    "hardcoded_secret": FixPattern(
        id="hardcoded_secret",
        match_conditions=MatchConditions(
            title_keywords=("hardcoded", "secret", "jwt", "token"),
            archetypes=("runtime_exposure_mismatch", "dangerous_capability_reachable"),
            categories=("misconfiguration", "data_exposure"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_hardcoded_secret_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.94,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "flask_runtime_hardening": FixPattern(
        id="flask_runtime_hardening",
        match_conditions=MatchConditions(
            title_keywords=(
                "debug mode",
                "session cookie",
                "0.0.0.0",  # nosec B104 — keyword used for threat detection, not a bind address
                "security headers",
                "username enumeration",
                "idempotency",
                "decision note",
                "input validation",
                "loan amount",
            ),
            archetypes=("runtime_exposure_mismatch", "integrity_boundary_cross", "untrusted_input_to_sink"),
            categories=("information disclosure", "tampering", "cwe-215", "cwe-614", "cwe-209"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_flask_runtime_hardening_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.87,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "cors_wildcard": FixPattern(
        id="cors_wildcard",
        match_conditions=MatchConditions(
            title_keywords=("cors", "wildcard", "origin"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_cors_wildcard_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.91,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "missing_auth_check": FixPattern(
        id="missing_auth_check",
        match_conditions=MatchConditions(
            title_keywords=("missing", "auth", "authorization", "middleware"),
            archetypes=("authorization_invariant_violation",),
            categories=("broken-access-control", "auth_access_control"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_missing_auth_python_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.82,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "missing_auth_check_js": FixPattern(
        id="missing_auth_check_js",
        match_conditions=MatchConditions(
            title_keywords=("missing", "auth", "authorization", "middleware"),
            archetypes=("authorization_invariant_violation",),
            categories=("broken-access-control", "auth_access_control"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="javascript",
        codemod_function=ast_missing_auth_js_ts_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "missing_auth_check_ts": FixPattern(
        id="missing_auth_check_ts",
        match_conditions=MatchConditions(
            title_keywords=("missing", "auth", "authorization", "middleware"),
            archetypes=("authorization_invariant_violation",),
            categories=("broken-access-control", "auth_access_control"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=ast_missing_auth_js_ts_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "hardcoded_secret_js": FixPattern(
        id="hardcoded_secret_js",
        match_conditions=MatchConditions(
            title_keywords=("hardcoded", "secret", "jwt", "token"),
            archetypes=("runtime_exposure_mismatch", "integrity_boundary_cross", "dangerous_capability_reachable"),
            categories=("hardcoded-credentials", "authentication-bypass", "credential-exposure"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="javascript",
        codemod_function=ast_hardcoded_secret_js_ts_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.9,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "hardcoded_secret_ts": FixPattern(
        id="hardcoded_secret_ts",
        match_conditions=MatchConditions(
            title_keywords=("hardcoded", "secret", "jwt", "token"),
            archetypes=("runtime_exposure_mismatch", "integrity_boundary_cross", "dangerous_capability_reachable"),
            categories=("hardcoded-credentials", "authentication-bypass", "credential-exposure"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=ast_hardcoded_secret_js_ts_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.9,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "insecure_token_storage_js": FixPattern(
        id="insecure_token_storage_js",
        match_conditions=MatchConditions(
            title_keywords=("localstorage", "token", "insecure", "storage"),
            archetypes=("state_machine_violation", "runtime_exposure_mismatch"),
            categories=("insecure-storage", "session-management", "xss-exposure"),
        ),
        fix_type=FixType.HYBRID,
        language="javascript",
        codemod_function=apply_insecure_token_storage_js_ts_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.72,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=True),
    ),
    "insecure_token_storage_ts": FixPattern(
        id="insecure_token_storage_ts",
        match_conditions=MatchConditions(
            title_keywords=("localstorage", "token", "insecure", "storage"),
            archetypes=("state_machine_violation", "runtime_exposure_mismatch"),
            categories=("insecure-storage", "session-management", "xss-exposure"),
        ),
        fix_type=FixType.HYBRID,
        language="typescript",
        codemod_function=apply_insecure_token_storage_js_ts_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.72,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=True),
    ),
    "idor_simple": FixPattern(
        id="idor_simple",
        match_conditions=MatchConditions(
            title_keywords=("idor", "ownership", "direct object", "object reference"),
            archetypes=("authorization_invariant_violation",),
            categories=("auth_access_control",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_idor_simple_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.82,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "idor_complex": FixPattern(
        id="idor_complex",
        match_conditions=MatchConditions(
            title_keywords=("idor", "insecure direct object reference", "authorization bypass", "horizontal"),
            archetypes=("authorization_invariant_violation",),
            categories=("auth_access_control",),
        ),
        fix_type=FixType.AI_ONLY,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(syntax=False, static=False, semantic=True),
        confidence_base=0.4,
        fixability=PatternFixability(deterministic_possible=False, safe_auto_apply=False, requires_ai_refinement=True),
    ),
    "input_validation_range": FixPattern(
        id="input_validation_range",
        match_conditions=MatchConditions(
            title_keywords=("validation", "integer", "range", "boundary", "overflow", "numeric"),
            archetypes=("authorization_invariant_violation", "runtime_exposure_mismatch"),
            categories=("auth_access_control", "misconfiguration"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_input_validation_range_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.8,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "logging_injection": FixPattern(
        id="logging_injection",
        match_conditions=MatchConditions(
            title_keywords=("logging", "log injection", "sensitive data", "audit", "log forging"),
            archetypes=("integrity_boundary_cross", "runtime_exposure_mismatch"),
            categories=("data_exposure", "injection"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_logging_injection_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.78,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "rate_limit_decorator": FixPattern(
        id="rate_limit_decorator",
        match_conditions=MatchConditions(
            title_keywords=("rate limit", "throttle", "brute force", "flooding", "dos"),
            archetypes=("availability_abuse", "authorization_invariant_violation"),
            categories=("availability", "auth_access_control"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_rate_limit_decorator_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.79,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "csrf_missing": FixPattern(
        id="csrf_missing",
        match_conditions=MatchConditions(
            title_keywords=("csrf", "cross-site request forgery"),
            archetypes=("integrity_boundary_cross",),
            categories=("auth_access_control", "misconfiguration"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_csrf_protection_django_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.72,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "env_config": FixPattern(
        id="env_config",
        match_conditions=MatchConditions(
            title_keywords=("environment", "configuration", "config", "secret", "dsn", "connection"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration", "data_exposure"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_env_extraction_fix,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.88,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "db_credentials_env": FixPattern(
        id="db_credentials_env",
        match_conditions=MatchConditions(
            title_keywords=("database", "credential", "password", "connection string", "dsn", "redis", "mongo"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration", "hardcoded-credentials"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_db_credentials_env_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.9,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "audit_logging": FixPattern(
        id="audit_logging",
        match_conditions=MatchConditions(
            title_keywords=("audit", "logging", "security event", "traceability"),
            archetypes=("integrity_boundary_cross", "runtime_exposure_mismatch"),
            categories=("data_exposure", "monitoring"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_audit_logging_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "unsafe_pickle_fix": FixPattern(
        id="unsafe_pickle_fix",
        match_conditions=MatchConditions(
            title_keywords=("pickle", "deserialization", "unsafe"),
            archetypes=("dangerous_capability_reachable",),
            categories=("injection", "misconfiguration"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_unsafe_pickle_fix_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.89,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "jwt_expiry_check": FixPattern(
        id="jwt_expiry_check",
        match_conditions=MatchConditions(
            title_keywords=("jwt", "token", "expiry", "expiration", "verify"),
            archetypes=("authorization_invariant_violation", "runtime_exposure_mismatch"),
            categories=("authentication-bypass", "session-management"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_jwt_expiry_check_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.87,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "input_type_validation": FixPattern(
        id="input_type_validation",
        match_conditions=MatchConditions(
            title_keywords=("type", "validation", "schema", "json", "input"),
            archetypes=("authorization_invariant_violation", "runtime_exposure_mismatch"),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_input_type_validation_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=True),
        confidence_base=0.84,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "role_based_access": FixPattern(
        id="role_based_access",
        match_conditions=MatchConditions(
            title_keywords=("role", "rbac", "permission", "authorization"),
            archetypes=("authorization_invariant_violation",),
            categories=("broken-access-control", "auth_access_control"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_role_based_access_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.83,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "sql_injection_fix_python": FixPattern(
        id="sql_injection_fix_python",
        match_conditions=MatchConditions(
            title_keywords=("sql", "injection", "query", "database"),
            archetypes=("dangerous_capability_reachable",),
            categories=("injection",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_sql_injection_fix_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "safe_orm_query_python": FixPattern(
        id="safe_orm_query_python",
        match_conditions=MatchConditions(
            title_keywords=("orm", "query", "scope", "sql"),
            archetypes=("authorization_invariant_violation",),
            categories=("data_exposure", "injection"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_safe_orm_query_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "https_enforcement_python": FixPattern(
        id="https_enforcement_python",
        match_conditions=MatchConditions(
            title_keywords=("https", "tls", "ssl", "http", "transport"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=apply_https_enforcement_python,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.88,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "cors_restriction_js": FixPattern(
        id="cors_restriction_js",
        match_conditions=MatchConditions(
            title_keywords=("cors", "origin", "express", "wildcard"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="javascript",
        codemod_function=apply_cors_restriction_js,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.9,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "idor_simple_js": FixPattern(
        id="idor_simple_js",
        match_conditions=MatchConditions(
            title_keywords=("idor", "ownership", "direct object", "object reference"),
            archetypes=("authorization_invariant_violation",),
            categories=("auth_access_control",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="javascript",
        codemod_function=apply_idor_simple_js,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.8,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "rate_limit_network_js": FixPattern(
        id="rate_limit_network_js",
        match_conditions=MatchConditions(
            title_keywords=("rate limit", "throttle", "express", "api"),
            archetypes=("availability_abuse",),
            categories=("availability",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="javascript",
        codemod_function=apply_rate_limit_express_js,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.82,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "https_enforcement_js": FixPattern(
        id="https_enforcement_js",
        match_conditions=MatchConditions(
            title_keywords=("https", "tls", "express", "server"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="javascript",
        codemod_function=apply_https_enforcement_js,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.85,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "csrf_protection_js": FixPattern(
        id="csrf_protection_js",
        match_conditions=MatchConditions(
            title_keywords=("csrf", "express", "session", "cookie"),
            archetypes=("integrity_boundary_cross",),
            categories=("auth_access_control",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="javascript",
        codemod_function=apply_csrf_protection_express_js,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.84,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "cors_restriction_ts": FixPattern(
        id="cors_restriction_ts",
        match_conditions=MatchConditions(
            title_keywords=("cors", "nestjs", "origin", "wildcard"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_cors_restriction_nest_ts,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.9,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "missing_auth_nest_ts": FixPattern(
        id="missing_auth_nest_ts",
        match_conditions=MatchConditions(
            title_keywords=("nestjs", "missing", "auth", "guard", "decorator"),
            archetypes=("authorization_invariant_violation",),
            categories=("broken-access-control", "auth_access_control"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_missing_auth_nest_ts,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.85,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "rate_limit_ts": FixPattern(
        id="rate_limit_ts",
        match_conditions=MatchConditions(
            title_keywords=("rate limit", "nestjs", "throttle", "controller"),
            archetypes=("availability_abuse",),
            categories=("availability",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_rate_limit_nest_ts,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.82,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "input_type_validation_ts": FixPattern(
        id="input_type_validation_ts",
        match_conditions=MatchConditions(
            title_keywords=("validation", "dto", "class-validator", "typescript"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_input_type_validation_ts,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.84,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "schema_validation_ts": FixPattern(
        id="schema_validation_ts",
        match_conditions=MatchConditions(
            title_keywords=("zod", "joi", "schema", "validation"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_schema_validation_unsafe_ts,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.88,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "idor_simple_ts": FixPattern(
        id="idor_simple_ts",
        match_conditions=MatchConditions(
            title_keywords=("idor", "ownership", "nestjs", "service"),
            archetypes=("authorization_invariant_violation",),
            categories=("auth_access_control",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_idor_simple_ts,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.8,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "role_based_access_ts": FixPattern(
        id="role_based_access_ts",
        match_conditions=MatchConditions(
            title_keywords=("role", "rbac", "nestjs", "permission"),
            archetypes=("authorization_invariant_violation",),
            categories=("auth_access_control",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_role_based_access_ts,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.83,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "xss_prevention_react": FixPattern(
        id="xss_prevention_react",
        match_conditions=MatchConditions(
            title_keywords=("xss", "react", "innerhtml", "dangerously"),
            archetypes=("integrity_boundary_cross", "runtime_exposure_mismatch"),
            categories=("injection", "xss-exposure"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_xss_prevention_react_tsx,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.87,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "insecure_localstorage_react": FixPattern(
        id="insecure_localstorage_react",
        match_conditions=MatchConditions(
            title_keywords=("localstorage", "token", "react", "insecure"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("insecure-storage", "xss-exposure"),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="typescript",
        codemod_function=apply_insecure_localstorage_token_react,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.88,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "hardcoded_secret_java": FixPattern(
        id="hardcoded_secret_java",
        match_conditions=MatchConditions(
            title_keywords=("hardcoded", "secret", "spring", "java", "jdbc"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("hardcoded-credentials",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="java",
        codemod_function=apply_hardcoded_secret_java,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.91,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "cors_restriction_java": FixPattern(
        id="cors_restriction_java",
        match_conditions=MatchConditions(
            title_keywords=("cors", "cross-origin", "spring", "wildcard"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="java",
        codemod_function=apply_cors_restriction_java,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.89,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "missing_auth_java": FixPattern(
        id="missing_auth_java",
        match_conditions=MatchConditions(
            title_keywords=("missing", "auth", "spring", "mapping", "endpoint"),
            archetypes=("authorization_invariant_violation",),
            categories=("broken-access-control",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="java",
        codemod_function=apply_missing_auth_spring_java,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.84,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "rate_limit_java": FixPattern(
        id="rate_limit_java",
        match_conditions=MatchConditions(
            title_keywords=("rate limit", "spring", "bucket", "throttle"),
            archetypes=("availability_abuse",),
            categories=("availability",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="java",
        codemod_function=apply_rate_limit_spring_java,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.82,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "sql_injection_fix_java": FixPattern(
        id="sql_injection_fix_java",
        match_conditions=MatchConditions(
            title_keywords=("sql", "injection", "jdbc", "query"),
            archetypes=("dangerous_capability_reachable",),
            categories=("injection",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="java",
        codemod_function=apply_sql_injection_fix_java,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "safe_orm_java": FixPattern(
        id="safe_orm_java",
        match_conditions=MatchConditions(
            title_keywords=("jpa", "orm", "hibernate", "scope"),
            archetypes=("authorization_invariant_violation",),
            categories=("data_exposure",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="java",
        codemod_function=apply_safe_orm_query_java,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "hardcoded_secret_go": FixPattern(
        id="hardcoded_secret_go",
        match_conditions=MatchConditions(
            title_keywords=("hardcoded", "secret", "go", "gin", "token"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("hardcoded-credentials",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="go",
        codemod_function=apply_hardcoded_secret_go,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.91,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "cors_restriction_go": FixPattern(
        id="cors_restriction_go",
        match_conditions=MatchConditions(
            title_keywords=("cors", "gin", "alloworigins", "wildcard"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="go",
        codemod_function=apply_cors_restriction_go,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.88,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "rate_limit_go": FixPattern(
        id="rate_limit_go",
        match_conditions=MatchConditions(
            title_keywords=("rate limit", "gin", "handler", "throttle"),
            archetypes=("availability_abuse",),
            categories=("availability",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="go",
        codemod_function=apply_rate_limit_go,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.82,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
    "https_enforcement_go": FixPattern(
        id="https_enforcement_go",
        match_conditions=MatchConditions(
            title_keywords=("https", "tls", "listen", "server", "go"),
            archetypes=("runtime_exposure_mismatch",),
            categories=("misconfiguration",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="go",
        codemod_function=apply_https_enforcement_go,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.85,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=True, requires_ai_refinement=False),
    ),
    "sql_injection_fix_go": FixPattern(
        id="sql_injection_fix_go",
        match_conditions=MatchConditions(
            title_keywords=("sql", "injection", "database", "query", "go"),
            archetypes=("dangerous_capability_reachable",),
            categories=("injection",),
        ),
        fix_type=FixType.DETERMINISTIC,
        language="go",
        codemod_function=apply_sql_injection_fix_go,
        validation_rules=ValidationRules(syntax=True, static=True, semantic=False),
        confidence_base=0.86,
        fixability=PatternFixability(deterministic_possible=True, safe_auto_apply=False, requires_ai_refinement=False),
    ),
}


def list_patterns() -> list[FixPattern]:
    return list(PATTERN_REGISTRY.values())


def _finding_signals_ambiguous_multi_issue(title: str, evidence: str) -> bool:
    """
    Reject classifier selection when a single title/evidence bundles unrelated primary issues
    (e.g. hardcoded secret + missing auth). Deterministic codemods assume one fix archetype.
    """
    blob = f"{title} {evidence}".lower()
    has_secret_or_config = any(
        k in blob
        for k in (
            "hardcoded",
            "secret key",
            "api key",
            "credential",
            "token in code",
            "jwt secret",
        )
    )
    has_auth_gap = any(
        k in blob
        for k in (
            "missing auth",
            "auth check",
            "no authentication",
            "unauthenticated route",
            "without authentication",
            "anonymous access",
            "broken access",
            "idor",
            "authorization",
        )
    )
    return has_secret_or_config and has_auth_gap


def get_pattern_for_finding(finding: dict) -> FixPattern | None:
    title = str(finding.get("title", "")).lower()
    evidence = str(finding.get("evidence", "") or "")
    if _finding_signals_ambiguous_multi_issue(title, evidence):
        return None
    archetype = str(finding.get("archetype", "")).lower()
    categories = tuple(str(item).lower() for item in finding.get("categories", []))
    finding_language = _infer_language_from_finding(finding)

    _prefer_id = {"idor_simple": 2, "idor_complex": 1}

    best: tuple[float, FixPattern] | None = None
    for pattern in PATTERN_REGISTRY.values():
        if finding_language and pattern.language not in {finding_language, "unknown"}:
            continue
        score = 0.0
        if archetype in pattern.match_conditions.archetypes:
            score += 0.5
        keyword_hits = sum(1 for kw in pattern.match_conditions.title_keywords if kw in title)
        if pattern.match_conditions.title_keywords:
            score += 0.3 * (keyword_hits / len(pattern.match_conditions.title_keywords))
        category_hits = sum(1 for cat in pattern.match_conditions.categories if cat in categories)
        if pattern.match_conditions.categories:
            score += 0.2 * (category_hits / len(pattern.match_conditions.categories))

        if score <= 0:
            continue
        if best is None or score > best[0]:
            best = (score, pattern)
        elif abs(score - best[0]) < 1e-12:
            if _prefer_id.get(pattern.id, 0) > _prefer_id.get(best[1].id, 0):
                best = (score, pattern)
    return best[1] if best else None


def _infer_language_from_finding(finding: dict) -> str | None:
    locations = finding.get("locations") or []
    if not locations:
        return None
    file_path = str(locations[0].get("file", "")).strip()
    if not file_path:
        return None
    suffix = Path(file_path).suffix.lower()
    if suffix in {".js", ".jsx"}:
        return "javascript"
    if suffix in {".ts", ".tsx"}:
        return "typescript"
    if suffix == ".py":
        return "python"
    if suffix == ".java":
        return "java"
    if suffix == ".go":
        return "go"
    return None
