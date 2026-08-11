"""Built-in deterministic fix patterns."""

from .cors_wildcard_pattern import WildcardCorsPattern
from .hardcoded_config_pattern import HardcodedConfigPattern
from .hardcoded_secret_pattern import HardcodedSecretPattern
from .insecure_token_storage_pattern import InsecureTokenStoragePattern
from .missing_auth_check_pattern import MissingAuthCheckPattern

__all__ = [
    # Original patterns
    "HardcodedSecretPattern",
    "WildcardCorsPattern",
    "MissingAuthCheckPattern",
    "HardcodedConfigPattern",
    "InsecureTokenStoragePattern",
]
