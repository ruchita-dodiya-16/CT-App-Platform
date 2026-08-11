"""Unit tests for ai_runtime.config — YAML profile loader."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from ai_runtime.config import load_profile, ProfileConfig, AliasConfig


def test_load_default_profile_returns_profile_config() -> None:
    """load_profile() returns a ProfileConfig for the 'default' profile."""
    profile = load_profile("default")
    assert isinstance(profile, ProfileConfig)
    assert profile.routing_mode in ("litellm_proxy", "litellm_direct", "openai_compatible")


def test_default_profile_has_required_aliases() -> None:
    """Default profile must expose all platform aliases."""
    profile = load_profile("default")
    required = {"agent_reasoner", "agent_fast", "verifier", "patch_generator", "context_vision", "embedding"}
    for alias in required:
        assert alias in profile.aliases, f"Default profile missing alias: {alias!r}"


def test_alias_config_has_model_field() -> None:
    profile = load_profile("default")
    alias_cfg = profile.aliases["agent_fast"]
    assert isinstance(alias_cfg, AliasConfig)
    assert alias_cfg.model is not None and alias_cfg.model != ""


def test_unknown_profile_raises_value_error() -> None:
    with pytest.raises((ValueError, KeyError)):
        load_profile("nonexistent_profile_xyz_abc")


def test_local_dev_profile_has_direct_routing() -> None:
    profile = load_profile("local_dev")
    assert profile.routing_mode == "litellm_direct"


def test_test_profile_exists() -> None:
    profile = load_profile("test")
    assert "agent_reasoner" in profile.aliases
    assert "agent_fast" in profile.aliases


def test_env_var_expansion_in_profile() -> None:
    """Profile loader must expand ${ENV_VAR} references."""
    with patch.dict(os.environ, {"LITELLM_BASE_URL": "http://test-proxy:4000"}):
        profile = load_profile("default")
        # If routing_mode is litellm_proxy, the base_url should be resolved
        if profile.routing_mode == "litellm_proxy" and profile.litellm_base_url:
            assert "${LITELLM_BASE_URL}" not in profile.litellm_base_url


# ---------------------------------------------------------------------------
# Production parity: default profile temperatures
# ---------------------------------------------------------------------------


def test_default_profile_agent_reasoner_temperature() -> None:
    """default: agent_reasoner must use temperature=1.0 (matches Claude Agent SDK default)."""
    profile = load_profile("default")
    alias_cfg = profile.aliases["agent_reasoner"]
    assert alias_cfg.temperature == 1.0, (
        f"agent_reasoner temperature should be 1.0 but got {alias_cfg.temperature}. "
        "The old Claude Agent SDK used temperature=1.0; lowering this reduces accuracy."
    )


def test_default_profile_verifier_temperature() -> None:
    """default: verifier must use temperature=1.0 (temperature=0.0 causes over-rejection)."""
    profile = load_profile("default")
    alias_cfg = profile.aliases["verifier"]
    assert alias_cfg.temperature == 1.0, (
        f"verifier temperature should be 1.0 but got {alias_cfg.temperature}. "
        "temperature=0.0 over-rejects valid findings."
    )


def test_local_dev_profile_agent_reasoner_temperature() -> None:
    """local_dev: agent_reasoner must also use temperature=1.0 for accuracy parity."""
    profile = load_profile("local_dev")
    alias_cfg = profile.aliases["agent_reasoner"]
    assert alias_cfg.temperature == 1.0, (
        f"local_dev agent_reasoner temperature should be 1.0 but got {alias_cfg.temperature}. "
        "local_dev must match production to avoid accuracy regression in dev runs."
    )


def test_local_dev_profile_verifier_temperature() -> None:
    """local_dev: verifier must use temperature=1.0 (was incorrectly 0.0 before fix)."""
    profile = load_profile("local_dev")
    alias_cfg = profile.aliases["verifier"]
    assert alias_cfg.temperature == 1.0, (
        f"local_dev verifier temperature should be 1.0 but got {alias_cfg.temperature}. "
        "temperature=0.0 causes over-rejection of valid threat findings."
    )


def test_default_profile_agent_reasoner_resolves_to_sonnet_class() -> None:
    """default: agent_reasoner model name should reference a Sonnet-class model."""
    profile = load_profile("default")
    model = profile.aliases["agent_reasoner"].model
    # The proxy model name or direct model name should contain 'sonnet' or 'platform-agent-reasoner'
    assert "sonnet" in model.lower() or "platform-agent-reasoner" in model.lower(), (
        f"agent_reasoner model '{model}' does not look like a Sonnet-class model. "
        "For high-accuracy project analysis, agent_reasoner should map to Sonnet."
    )


def test_default_profile_agent_fast_resolves_to_haiku_class() -> None:
    """default: agent_fast model name should reference a Haiku-class model."""
    profile = load_profile("default")
    model = profile.aliases["agent_fast"].model
    assert "haiku" in model.lower() or "platform-agent-fast" in model.lower(), (
        f"agent_fast model '{model}' does not look like a Haiku-class model. "
        "For cost-efficiency, agent_fast should map to Haiku."
    )


def test_verifier_allow_fallback_false() -> None:
    """Verifier must not fall back to a weaker model."""
    profile = load_profile("default")
    verifier_cfg = profile.aliases["verifier"]
    assert verifier_cfg.allow_fallback is False, (
        "verifier.allow_fallback must be False — falling back to a weaker model "
        "during verification would silently reduce verification quality."
    )


def test_local_dev_verifier_allow_fallback_false() -> None:
    """local_dev verifier must also not fall back."""
    profile = load_profile("local_dev")
    verifier_cfg = profile.aliases["verifier"]
    assert verifier_cfg.allow_fallback is False
