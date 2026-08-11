from __future__ import annotations

import os
from typing import Mapping


def parse_enabled_unless_explicitly_false(value: object, *, default: bool = True) -> bool:
    """Return default-on flag semantics for env-backed feature flags.

    Rules:
    - missing / None -> default
    - empty / whitespace -> default
    - explicit "false" (case-insensitive) -> False
    - every other value -> True
    """

    if value is None:
        return default
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if not normalized:
        return default
    return normalized != "false"


def env_flag_enabled(name: str, *, default: bool = True, env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    return parse_enabled_unless_explicitly_false(source.get(name), default=default)
