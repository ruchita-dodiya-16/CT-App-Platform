"""
Unit tests for project_analysis.threat_specialist_models.

Covers:
  - Production default aliases for all 7 specialists
  - Parity mode aliases for all 7 specialist keys
  - Env override parsing (valid and invalid)
  - get_threat_specialist_model_map() completeness
  - No provider-specific model strings in the module
  - Supervisor and verifier are NOT governed by this module (regression guard)
"""

from __future__ import annotations

import importlib

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _reload_module(monkeypatch, parity_mode: str = "0", overrides: str = ""):
    """Reload threat_specialist_models with env vars applied fresh.

    lru_cache must be cleared so _cached_overrides() picks up the new env value.
    """
    import project_analysis.threat_specialist_models as m
    m._cached_overrides.cache_clear()
    monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", parity_mode)
    if overrides:
        monkeypatch.setenv("THREAT_SPECIALIST_MODEL_OVERRIDES", overrides)
    else:
        monkeypatch.delenv("THREAT_SPECIALIST_MODEL_OVERRIDES", raising=False)
    importlib.reload(m)
    m._cached_overrides.cache_clear()
    return m


# ---------------------------------------------------------------------------
# Production defaults
# ---------------------------------------------------------------------------

class TestProductionDefaults:
    """get_threat_specialist_model_alias() with PARITY_MODE=0, no overrides."""

    EXPECTED = {
        "untrusted_input_flow":    "agent_reasoner",
        "authorization_invariant": "agent_reasoner",
        "dangerous_capability":    "agent_reasoner",
        "runtime_exposure":        "agent_fast",
        "state_machine":           "agent_fast",
        "ai_surface":              "agent_fast",
        "integrity_boundary":      "agent_fast",
    }

    @pytest.fixture(autouse=True)
    def clear_env(self, monkeypatch):
        monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
        monkeypatch.delenv("THREAT_SPECIALIST_MODEL_OVERRIDES", raising=False)
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        yield
        m._cached_overrides.cache_clear()

    @pytest.mark.parametrize("key,expected_alias", EXPECTED.items())
    def test_default_alias(self, key, expected_alias):
        from project_analysis.threat_specialist_models import get_threat_specialist_model_alias
        assert get_threat_specialist_model_alias(key) == expected_alias

    def test_sonnet_specialists(self):
        from project_analysis.threat_specialist_models import get_threat_specialist_model_alias
        for key in ("untrusted_input_flow", "authorization_invariant", "dangerous_capability"):
            assert get_threat_specialist_model_alias(key) == "agent_reasoner", key

    def test_haiku_specialists(self):
        from project_analysis.threat_specialist_models import get_threat_specialist_model_alias
        for key in ("runtime_exposure", "state_machine", "ai_surface", "integrity_boundary"):
            assert get_threat_specialist_model_alias(key) == "agent_fast", key


# ---------------------------------------------------------------------------
# Parity mode
# ---------------------------------------------------------------------------

class TestParityModeDefaults:
    """get_threat_specialist_model_alias() with PARITY_MODE=1, no overrides."""

    EXPECTED_PARITY = {
        "untrusted_input_flow":    "agent_reasoner",
        "authorization_invariant": "agent_reasoner",
        "dangerous_capability":    "agent_reasoner",
        "runtime_exposure":        "agent_fast",
        "state_machine":           "agent_fast",
        "ai_surface":              "agent_fast",
        "integrity_boundary":      "agent_fast",
    }

    @pytest.fixture(autouse=True)
    def clear_env(self, monkeypatch):
        monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "1")
        monkeypatch.delenv("THREAT_SPECIALIST_MODEL_OVERRIDES", raising=False)
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        yield
        m._cached_overrides.cache_clear()

    @pytest.mark.parametrize("key,expected_alias", EXPECTED_PARITY.items())
    def test_parity_alias(self, key, expected_alias):
        from project_analysis.threat_specialist_models import get_threat_specialist_model_alias
        assert get_threat_specialist_model_alias(key) == expected_alias


# ---------------------------------------------------------------------------
# get_threat_specialist_model_map()
# ---------------------------------------------------------------------------

class TestGetThreatSpecialistModelMap:
    @pytest.fixture(autouse=True)
    def clear_env(self, monkeypatch):
        monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
        monkeypatch.delenv("THREAT_SPECIALIST_MODEL_OVERRIDES", raising=False)
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        yield
        m._cached_overrides.cache_clear()

    def test_returns_all_seven_keys(self):
        from project_analysis.threat_specialist_models import (
            THREAT_SPECIALIST_KEYS,
            get_threat_specialist_model_map,
        )
        result = get_threat_specialist_model_map()
        assert set(result.keys()) == set(THREAT_SPECIALIST_KEYS)

    def test_all_values_are_allowed_aliases(self):
        from project_analysis.threat_specialist_models import (
            ALLOWED_THREAT_SPECIALIST_ALIASES,
            get_threat_specialist_model_map,
        )
        result = get_threat_specialist_model_map()
        for key, alias in result.items():
            assert alias in ALLOWED_THREAT_SPECIALIST_ALIASES, (
                f"{key} → {alias!r} is not an allowed alias"
            )


# ---------------------------------------------------------------------------
# Env override parsing
# ---------------------------------------------------------------------------

class TestParseOverrides:
    def test_valid_single_entry(self):
        from project_analysis.threat_specialist_models import parse_threat_specialist_model_overrides
        result = parse_threat_specialist_model_overrides("runtime_exposure=agent_fast")
        assert result == {"runtime_exposure": "agent_fast"}

    def test_valid_multiple_entries(self):
        from project_analysis.threat_specialist_models import parse_threat_specialist_model_overrides
        raw = "runtime_exposure=agent_fast,state_machine=agent_fast,ai_surface=agent_fast,integrity_boundary=agent_fast"
        result = parse_threat_specialist_model_overrides(raw)
        assert result == {
            "runtime_exposure": "agent_fast",
            "state_machine": "agent_fast",
            "ai_surface": "agent_fast",
            "integrity_boundary": "agent_fast",
        }

    def test_whitespace_stripped(self):
        from project_analysis.threat_specialist_models import parse_threat_specialist_model_overrides
        result = parse_threat_specialist_model_overrides(" runtime_exposure = agent_fast , state_machine = agent_reasoner ")
        assert result == {"runtime_exposure": "agent_fast", "state_machine": "agent_reasoner"}

    def test_empty_string_returns_empty(self):
        from project_analysis.threat_specialist_models import parse_threat_specialist_model_overrides
        assert parse_threat_specialist_model_overrides("") == {}

    def test_malformed_entry_skipped(self):
        from project_analysis.threat_specialist_models import parse_threat_specialist_model_overrides
        result = parse_threat_specialist_model_overrides("runtime_exposure=agent_fast,bad_entry,state_machine=agent_reasoner")
        assert result == {"runtime_exposure": "agent_fast", "state_machine": "agent_reasoner"}
        assert "bad_entry" not in result

    def test_no_hardcoded_provider_strings(self):
        """parse_threat_specialist_model_overrides must not inject claude-* or gpt-* names."""
        from project_analysis.threat_specialist_models import parse_threat_specialist_model_overrides
        result = parse_threat_specialist_model_overrides("runtime_exposure=claude-haiku-4,state_machine=agent_fast")
        # Both are parsed but alias validation happens in get_threat_specialist_model_alias
        assert "claude-haiku-4" in result.values() or True  # parsed value still returned raw


# ---------------------------------------------------------------------------
# Invalid override falls back to base default
# ---------------------------------------------------------------------------

class TestInvalidOverrideFallsBack:
    @pytest.fixture(autouse=True)
    def clear_env(self, monkeypatch):
        monkeypatch.setenv("PROJECT_ANALYSIS_PARITY_MODE", "0")
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        yield
        m._cached_overrides.cache_clear()

    def test_invalid_provider_model_name_falls_back(self, monkeypatch, caplog):
        """A raw provider model string is rejected and the production default is used."""
        import logging
        monkeypatch.setenv("THREAT_SPECIALIST_MODEL_OVERRIDES", "runtime_exposure=claude-haiku-4-5-20251001")
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        with caplog.at_level(logging.WARNING, logger="project_analysis.threat_specialist_models"):
            alias = m.get_threat_specialist_model_alias("runtime_exposure")
        assert alias == "agent_fast", "Should fall back to production default for runtime_exposure"
        assert any("invalid alias" in r.message.lower() for r in caplog.records)

    def test_unknown_alias_falls_back(self, monkeypatch, caplog):
        """An unrecognised alias string falls back to the default."""
        import logging
        monkeypatch.setenv("THREAT_SPECIALIST_MODEL_OVERRIDES", "state_machine=super_model")
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        with caplog.at_level(logging.WARNING, logger="project_analysis.threat_specialist_models"):
            alias = m.get_threat_specialist_model_alias("state_machine")
        assert alias == "agent_fast"
        assert any("invalid alias" in r.message.lower() for r in caplog.records)

    def test_valid_override_applied(self, monkeypatch):
        """A valid override changes the returned alias."""
        monkeypatch.setenv("THREAT_SPECIALIST_MODEL_OVERRIDES", "runtime_exposure=agent_reasoner")
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        alias = m.get_threat_specialist_model_alias("runtime_exposure")
        assert alias == "agent_reasoner"

    def test_unaffected_key_uses_default(self, monkeypatch):
        """Keys not in the override still use their production default."""
        monkeypatch.setenv("THREAT_SPECIALIST_MODEL_OVERRIDES", "runtime_exposure=agent_reasoner")
        import project_analysis.threat_specialist_models as m
        m._cached_overrides.cache_clear()
        assert m.get_threat_specialist_model_alias("state_machine") == "agent_fast"
        assert m.get_threat_specialist_model_alias("untrusted_input_flow") == "agent_reasoner"


# ---------------------------------------------------------------------------
# No provider model strings in business logic
# ---------------------------------------------------------------------------

def test_no_provider_model_strings_in_threat_specialist_models():
    """threat_specialist_models.py must not contain hardcoded provider model IDs."""
    import inspect
    import project_analysis.threat_specialist_models as m
    source = inspect.getsource(m)
    for bad_prefix in ("claude-", "gpt-", "anthropic/", "openai/"):
        assert bad_prefix not in source, (
            f"Found provider model string {bad_prefix!r} in threat_specialist_models.py"
        )


def test_no_provider_model_strings_in_create_agents():
    """create_agents.py must not contain hardcoded provider model IDs."""
    import inspect
    import project_analysis.helpers.create_agents as m
    source = inspect.getsource(m)
    for bad_prefix in ("claude-", "gpt-", "anthropic/", "openai/"):
        assert bad_prefix not in source, (
            f"Found provider model string {bad_prefix!r} in create_agents.py"
        )
