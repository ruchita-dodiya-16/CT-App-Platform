from __future__ import annotations

# Auto-apply defaults: real apply path enabled unless explicitly overridden.
DRY_RUN = False

ALLOWED_AUTO_FIX_PATTERNS = [
    "hardcoded_secret",
    "flask_runtime_hardening",
    "hardcoded_secret_js",
    "hardcoded_secret_ts",
    "cors_wildcard",
    "missing_auth_check",
    "missing_auth_check_js",
    "missing_auth_check_ts",
    "env_config",
]
