"""YAML policy loader for AutoFix confidence and tiering policies.

Public API
----------
load_confidence_policy(path=None, *, reload=False) -> dict
load_tiering_policy(path=None, *, reload=False) -> dict
validate_confidence_policy(policy) -> None
validate_tiering_policy(policy) -> None
clear_cache() -> None

Lookup order for each policy
-----------------------------
1. Explicit ``path`` argument.
2. ``AUTOFIX_CONFIDENCE_POLICY_PATH`` / ``AUTOFIX_TIERING_POLICY_PATH`` env var.
3. Package default: ``policy/policies/<name>_policy.yaml``.

Security
--------
Only ``yaml.safe_load`` is used.  Full-loader yaml.load is never called.

Caching
-------
Loaded policies are cached in a module-level dict protected by a threading
lock.  Pass ``reload=True`` in tests to force a fresh read from disk.
Call ``clear_cache()`` to reset between test cases that write custom YAML.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import yaml

from project_analysis.Auto.policy.defaults import confidence_policy_path, tiering_policy_path

_POLICIES_DIR: Path = Path(__file__).parent / "policies"

_REQUIRED_CONFIDENCE_SECTIONS: frozenset[str] = frozenset(["version", "base_scores", "validation", "caps", "clamp"])
_REQUIRED_TIERING_SECTIONS: frozenset[str] = frozenset(["version", "thresholds", "diff", "tier1_hard_gates"])
_VALID_TIER_NAMES: frozenset[str] = frozenset(["TIER_1", "TIER_2", "TIER_3"])

_cache: dict[str, Any] = {}
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _load_yaml(path: Path) -> dict[str, Any]:
    """Read and safe-load a YAML file.  Raises ``ValueError`` on failure."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"AutoFix policy: cannot read policy file {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"AutoFix policy: malformed YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"AutoFix policy: policy file must be a YAML mapping, got {type(data).__name__} in {path}")
    return data  # type: ignore[return-value]


def _resolve_confidence_path(path: Path | None) -> Path:
    return path or confidence_policy_path() or (_POLICIES_DIR / "confidence_policy.yaml")


def _resolve_tiering_path(path: Path | None) -> Path:
    return path or tiering_policy_path() or (_POLICIES_DIR / "tiering_policy.yaml")


# ---------------------------------------------------------------------------
# Public loaders
# ---------------------------------------------------------------------------


def load_confidence_policy(
    path: Path | None = None,
    *,
    reload: bool = False,
) -> dict[str, Any]:
    """Load the confidence policy YAML.

    Parameters
    ----------
    path:
        Explicit path override.  When None, the env var and package default
        are consulted in order.
    reload:
        When True, bypass the cache and re-read from disk.  Use in tests.
    """
    with _lock:
        resolved = _resolve_confidence_path(path)
        cache_key = f"confidence:{resolved}"
        if not reload and cache_key in _cache:
            return _cache[cache_key]
        if path is not None and not path.is_file():
            raise ValueError(f"AutoFix policy: explicitly provided confidence policy path not found: {path}")
        policy = _load_yaml(resolved)
        validate_confidence_policy(policy)
        _cache[cache_key] = policy
        return policy


def load_tiering_policy(
    path: Path | None = None,
    *,
    reload: bool = False,
) -> dict[str, Any]:
    """Load the tiering policy YAML.

    Parameters
    ----------
    path:
        Explicit path override.
    reload:
        When True, bypass the cache and re-read from disk.  Use in tests.
    """
    with _lock:
        resolved = _resolve_tiering_path(path)
        cache_key = f"tiering:{resolved}"
        if not reload and cache_key in _cache:
            return _cache[cache_key]
        if path is not None and not path.is_file():
            raise ValueError(f"AutoFix policy: explicitly provided tiering policy path not found: {path}")
        policy = _load_yaml(resolved)
        validate_tiering_policy(policy)
        _cache[cache_key] = policy
        return policy


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def validate_confidence_policy(policy: dict[str, Any]) -> None:
    """Raise ValueError if the confidence policy is missing required sections."""
    missing = _REQUIRED_CONFIDENCE_SECTIONS - set(policy.keys())
    if missing:
        raise ValueError(f"AutoFix policy: confidence policy missing required sections: {sorted(missing)}")
    clamp = policy.get("clamp", {})
    if not isinstance(clamp, dict):
        raise ValueError("AutoFix policy: confidence policy 'clamp' must be a YAML mapping")
    caps = policy.get("caps", {})
    if not isinstance(caps, dict):
        raise ValueError("AutoFix policy: confidence policy 'caps' must be a YAML mapping")
    validation = policy.get("validation", {})
    if not isinstance(validation, dict):
        raise ValueError("AutoFix policy: confidence policy 'validation' must be a YAML mapping")


def validate_tiering_policy(policy: dict[str, Any]) -> None:
    """Raise ValueError if the tiering policy is invalid."""
    missing = _REQUIRED_TIERING_SECTIONS - set(policy.keys())
    if missing:
        raise ValueError(f"AutoFix policy: tiering policy missing required sections: {sorted(missing)}")
    # Validate source_max_tier entries.
    source_max = policy.get("source_max_tier", {})
    if isinstance(source_max, dict):
        for src, tier_name in source_max.items():
            if str(tier_name).upper() not in _VALID_TIER_NAMES:
                raise ValueError(
                    f"AutoFix policy: tiering policy source_max_tier[{src!r}] = "
                    f"{tier_name!r} is not a valid tier name. "
                    f"Must be one of {sorted(_VALID_TIER_NAMES)}"
                )
    # Validate evidence_gates max-tier entries.
    ev_gates = policy.get("evidence_gates", {})
    if isinstance(ev_gates, dict):
        for gate_name in ("recent_incidents_max_tier", "hot_path_no_tests_max_tier"):
            val = ev_gates.get(gate_name)
            if val is not None and str(val).upper() not in _VALID_TIER_NAMES:
                raise ValueError(
                    f"AutoFix policy: tiering policy evidence_gates.{gate_name} = {val!r} is not a valid tier name"
                )


# ---------------------------------------------------------------------------
# Cache management
# ---------------------------------------------------------------------------


def clear_cache() -> None:
    """Clear the policy cache.  Use in tests that write custom YAML files."""
    with _lock:
        _cache.clear()
