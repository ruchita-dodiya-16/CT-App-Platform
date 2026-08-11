"""
YAML-based LLM model profile loader for the AI runtime.

Profiles are loaded from config/llm_profiles.yaml (default) or the path
specified by LLM_PROFILES_PATH. Environment variable references (${VAR_NAME})
are expanded at load time.

Usage::

    from ai_runtime.config import get_profile, get_alias_config

    profile = get_profile("default")
    alias_cfg = get_alias_config("agent_reasoner", profile_id="default")
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from ai_runtime.errors import AliasNotFoundError, ProfileNotFoundError, ProfileValidationError
from ai_runtime.secrets import resolve_nested

logger = logging.getLogger(__name__)

_DEFAULT_PROFILES_PATH = "config/llm_profiles.yaml"
# "default" matches the canonical profile in config/llm_profiles.yaml and the
# header comment in that file.  Override with LLM_PROFILE_ID env var.
_DEFAULT_PROFILE_ID = "default"


# ---------------------------------------------------------------------------
# Profile data classes
# ---------------------------------------------------------------------------


class AliasConfig:
    """Configuration for a single model alias."""

    __slots__ = (
        "alias",
        "model",
        "api_base",
        "api_key_env",
        "temperature",
        "max_tokens",
        "timeout_seconds",
        "retries",
        "supports_tools",
        "supports_json",
        "supports_vision",
        "allow_fallback",
        "fallback_models",
        "extra",
    )

    def __init__(self, alias: str, data: dict[str, Any]) -> None:
        self.alias = alias
        self.model: str = data.get("model", "")
        self.api_base: str | None = data.get("api_base")
        self.api_key_env: str | None = data.get("api_key_env")
        self.temperature: float = float(data.get("temperature", 0.2))
        self.max_tokens: int = int(data.get("max_tokens", 4096))
        self.timeout_seconds: float = float(data.get("timeout_seconds", 120.0))
        self.retries: int = int(data.get("retries", 2))
        self.supports_tools: bool = bool(data.get("supports_tools", True))
        self.supports_json: bool = bool(data.get("supports_json", True))
        self.supports_vision: bool = bool(data.get("supports_vision", False))
        self.allow_fallback: bool = bool(data.get("allow_fallback", True))
        self.fallback_models: list[str] = list(data.get("fallback_models", []))
        self.extra: dict[str, Any] = {
            k: v
            for k, v in data.items()
            if k
            not in {
                "model",
                "api_base",
                "api_key_env",
                "temperature",
                "max_tokens",
                "timeout_seconds",
                "retries",
                "supports_tools",
                "supports_json",
                "supports_vision",
                "allow_fallback",
                "fallback_models",
            }
        }


class ProfileConfig:
    """Configuration for a complete LLM profile."""

    def __init__(self, profile_id: str, data: dict[str, Any]) -> None:
        self.profile_id = profile_id
        self.routing_mode: str = data.get("routing_mode", "litellm_proxy")
        self.litellm_base_url: str = data.get("litellm_base_url", "")
        self.description: str = data.get("description", "")
        self.extra: dict[str, Any] = {}

        raw_aliases: dict[str, Any] = data.get("aliases", {})
        self._aliases: dict[str, AliasConfig] = {
            name: AliasConfig(name, alias_data)
            for name, alias_data in raw_aliases.items()
            if isinstance(alias_data, dict)
        }

    def get_alias(self, alias: str) -> AliasConfig:
        if alias not in self._aliases:
            raise AliasNotFoundError(
                f"Alias '{alias}' not found in profile '{self.profile_id}'. "
                f"Available aliases: {list(self._aliases.keys())}"
            )
        return self._aliases[alias]

    @property
    def aliases(self) -> dict[str, AliasConfig]:
        return dict(self._aliases)


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


class ProfilesConfig:
    """Loaded and resolved set of all LLM profiles."""

    def __init__(self, raw: dict[str, Any]) -> None:
        profiles_data: dict[str, Any] = raw.get("profiles", {})
        self._profiles: dict[str, ProfileConfig] = {
            pid: ProfileConfig(pid, pdata)
            for pid, pdata in profiles_data.items()
            if isinstance(pdata, dict)
        }

    def get_profile(self, profile_id: str) -> ProfileConfig:
        if profile_id not in self._profiles:
            raise ProfileNotFoundError(
                f"Profile '{profile_id}' not found. "
                f"Available profiles: {list(self._profiles.keys())}"
            )
        return self._profiles[profile_id]

    @property
    def profile_ids(self) -> list[str]:
        return list(self._profiles.keys())


def _find_profiles_path() -> Path:
    """Resolve profiles YAML path from env or default.

    Canonical path: config/llm_profiles.yaml at the repo root.
    backend/config/llm_profiles.yaml is a known-removed duplicate — a WARNING is
    emitted if it reappears so drift is caught immediately at startup.
    """
    raw = os.environ.get("LLM_PROFILES_PATH", _DEFAULT_PROFILES_PATH)
    app_root = Path(__file__).resolve().parents[1]
    repo_root = Path(__file__).resolve().parents[2]
    candidates: list[Path] = []
    env_path = Path(raw)
    if env_path.is_absolute():
        candidates.append(env_path)
    else:
        candidates.extend(
            [
                app_root / raw,
                repo_root / raw,
                Path("/app/config/llm_profiles.yaml"),
                app_root / "config" / "llm_profiles.yaml",
            ]
        )

    found: list[Path] = [c for c in candidates if c.is_file()]
    # Drift guard: warn if more than one candidate resolves (e.g. the removed
    # backend/config/llm_profiles.yaml reappears alongside the canonical one).
    if len(found) > 1:
        logger.warning(
            "Multiple llm_profiles.yaml files found — this may cause config drift. "
            "Canonical path is config/llm_profiles.yaml at repo root. "
            "Remove duplicates: %s",
            [str(p) for p in found[1:]],
        )

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0] if candidates else app_root / raw


def _load_profiles_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        logger.warning(
            "LLM profiles YAML not found at %s; using empty profiles.", path
        )
        return {"profiles": {}}
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    return raw


def _validate_profiles(raw: dict[str, Any], path: Path) -> None:
    """Basic structure validation."""
    if not isinstance(raw, dict):
        raise ProfileValidationError(f"Profiles YAML at {path} must be a dict.")
    profiles = raw.get("profiles")
    if profiles is not None and not isinstance(profiles, dict):
        raise ProfileValidationError(
            f"'profiles' key in {path} must be a dict, got {type(profiles).__name__}."
        )


@lru_cache(maxsize=1)
def _load_profiles() -> ProfilesConfig:
    """Load and cache profiles from YAML. Called once at startup."""
    path = _find_profiles_path()
    raw = _load_profiles_yaml(path)
    _validate_profiles(raw, path)
    try:
        resolved = resolve_nested(raw)
    except ValueError as e:
        logger.warning("Could not resolve all env vars in LLM profiles: %s", e)
        resolved = raw  # Use unresolved; individual calls will fail later if needed
    config = ProfilesConfig(resolved)
    logger.info(
        "Loaded LLM profiles from %s: %s", path, config.profile_ids
    )
    return config


def reload_profiles() -> ProfilesConfig:
    """Force reload (clears lru_cache). Useful in tests."""
    _load_profiles.cache_clear()
    return _load_profiles()


def get_profiles_config() -> ProfilesConfig:
    return _load_profiles()


def get_profile(profile_id: str | None = None) -> ProfileConfig:
    """Get a profile by ID, defaulting to LLM_PROFILE_ID env or 'default'."""
    pid = profile_id or os.environ.get("LLM_PROFILE_ID", _DEFAULT_PROFILE_ID)
    return get_profiles_config().get_profile(pid)


def get_alias_config(alias: str, *, profile_id: str | None = None) -> AliasConfig:
    """Convenience: resolve a model alias in the active profile."""
    return get_profile(profile_id).get_alias(alias)


def get_litellm_base_url(profile_id: str | None = None) -> str:
    """Get the LiteLLM proxy base URL for a profile."""
    profile = get_profile(profile_id)
    url = profile.litellm_base_url or os.environ.get(
        "LITELLM_BASE_URL", "http://litellm-proxy:4000"
    )
    return url.rstrip("/")


def validate_at_startup() -> list[str]:
    """Validate profiles at app startup. Returns list of warning messages."""
    warnings: list[str] = []
    try:
        config = get_profiles_config()
        if not config.profile_ids:
            warnings.append(
                "No LLM profiles loaded. Check LLM_PROFILES_PATH and config/llm_profiles.yaml."
            )
        default_id = os.environ.get("LLM_PROFILE_ID", _DEFAULT_PROFILE_ID)
        if default_id not in config.profile_ids:
            warnings.append(
                f"Default profile '{default_id}' not found in loaded profiles: {config.profile_ids}"
            )
    except Exception as exc:
        warnings.append(f"Profile validation failed: {exc}")
    return warnings
