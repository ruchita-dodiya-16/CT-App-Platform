"""Deterministic codemods used by AutoFix engine."""

from .ast_js_ts import (
    ast_hardcoded_secret_js_ts_fix,
    ast_missing_auth_js_ts_fix,
)
from .base import PatchResult
from .go_codemods import (
    apply_cors_restriction_go,
    apply_hardcoded_secret_go,
    apply_https_enforcement_go,
    apply_rate_limit_go,
)
from .java_codemods import (
    apply_cors_restriction_java,
    apply_hardcoded_secret_java,
    apply_missing_auth_spring_java,
    apply_rate_limit_spring_java,
)
from .js_codemods import (
    apply_cors_restriction_js,
    apply_csrf_protection_express_js,
    apply_https_enforcement_js,
    apply_idor_simple_js,
    apply_rate_limit_express_js,
)
from .js_ts_codemods import (
    apply_hardcoded_secret_js_ts_fix,
    apply_insecure_token_storage_js_ts_fix,
    apply_missing_auth_js_ts_fix,
)
from .noop_codemods import (
    apply_csrf_protection_django_python,
    apply_https_enforcement_python,
    apply_safe_orm_query_java,
    apply_safe_orm_query_python,
    apply_schema_validation_unsafe_ts,
    apply_sql_injection_fix_go,
    apply_sql_injection_fix_java,
    apply_sql_injection_fix_python,
)
from .python_codemods import (
    apply_audit_logging_python,
    apply_cors_wildcard_fix,
    apply_db_credentials_env_python,
    apply_env_extraction_fix,
    apply_flask_runtime_hardening_python,
    apply_hardcoded_secret_fix,
    apply_idor_simple_fix,
    apply_input_type_validation_python,
    apply_input_validation_range_fix,
    apply_jwt_expiry_check_python,
    apply_logging_injection_fix,
    apply_missing_auth_python_fix,
    apply_rate_limit_decorator_fix,
    apply_role_based_access_python,
    apply_unsafe_pickle_fix_python,
)
from .react_codemods import (
    apply_insecure_localstorage_token_react,
    apply_xss_prevention_react_tsx,
)
from .ts_codemods import (
    apply_cors_restriction_nest_ts,
    apply_idor_simple_ts,
    apply_input_type_validation_ts,
    apply_missing_auth_nest_ts,
    apply_rate_limit_nest_ts,
    apply_role_based_access_ts,
)

__all__ = [
    "PatchResult",
    "ast_hardcoded_secret_js_ts_fix",
    "ast_missing_auth_js_ts_fix",
    "apply_audit_logging_python",
    "apply_cors_restriction_go",
    "apply_cors_restriction_java",
    "apply_cors_restriction_js",
    "apply_cors_restriction_nest_ts",
    "apply_cors_wildcard_fix",
    "apply_csrf_protection_django_python",
    "apply_csrf_protection_express_js",
    "apply_db_credentials_env_python",
    "apply_env_extraction_fix",
    "apply_flask_runtime_hardening_python",
    "apply_hardcoded_secret_fix",
    "apply_hardcoded_secret_go",
    "apply_hardcoded_secret_java",
    "apply_hardcoded_secret_js_ts_fix",
    "apply_https_enforcement_go",
    "apply_https_enforcement_js",
    "apply_https_enforcement_python",
    "apply_idor_simple_fix",
    "apply_idor_simple_js",
    "apply_idor_simple_ts",
    "apply_insecure_localstorage_token_react",
    "apply_insecure_token_storage_js_ts_fix",
    "apply_input_type_validation_python",
    "apply_input_type_validation_ts",
    "apply_input_validation_range_fix",
    "apply_jwt_expiry_check_python",
    "apply_logging_injection_fix",
    "apply_missing_auth_js_ts_fix",
    "apply_missing_auth_nest_ts",
    "apply_missing_auth_python_fix",
    "apply_missing_auth_spring_java",
    "apply_rate_limit_decorator_fix",
    "apply_rate_limit_express_js",
    "apply_rate_limit_go",
    "apply_rate_limit_nest_ts",
    "apply_rate_limit_spring_java",
    "apply_role_based_access_python",
    "apply_role_based_access_ts",
    "apply_safe_orm_query_java",
    "apply_safe_orm_query_python",
    "apply_schema_validation_unsafe_ts",
    "apply_sql_injection_fix_go",
    "apply_sql_injection_fix_java",
    "apply_sql_injection_fix_python",
    "apply_unsafe_pickle_fix_python",
    "apply_xss_prevention_react_tsx",
]
