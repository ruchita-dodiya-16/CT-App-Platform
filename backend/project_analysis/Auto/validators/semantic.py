from __future__ import annotations

from typing import Iterable


def run_semantic_validation(
    language: str,
    original_code: str,
    modified_code: str,
    required_symbols: Iterable[str] | None = None,
) -> bool:
    del language
    required_symbols = tuple(required_symbols or ())
    for symbol in required_symbols:
        if symbol and symbol not in modified_code:
            return False

    # If auth guard/dependency is introduced, require user context symbol.
    auth_markers = ("require_auth", "requireAuth", "auth_required", "@login_required")
    added_auth = any(marker in modified_code and marker not in original_code for marker in auth_markers)
    if added_auth and "current_user" not in modified_code:
        return False

    # If env usage introduced, ensure os import exists.
    if "os.getenv(" in modified_code and "os.getenv(" not in original_code:
        if "import os" not in modified_code and "from os import" not in modified_code:
            return False

    blocked_markers = ("TODO_FIXME", "__UNRESOLVED__", "undefined_variable_placeholder")
    return not any(marker in modified_code for marker in blocked_markers)
