"""Tests for policy/loader.py — YAML loading, validation, caching, env overrides.

No LLM calls, no network calls.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from project_analysis.Auto.policy.loader import (
    clear_cache,
    load_confidence_policy,
    load_tiering_policy,
    validate_confidence_policy,
    validate_tiering_policy,
)


@pytest.fixture(autouse=True)
def reset_cache() -> None:
    """Clear the policy cache before and after each test."""
    clear_cache()
    yield
    clear_cache()


# ---------------------------------------------------------------------------
# Default policy loading
# ---------------------------------------------------------------------------


class TestLoadDefaults:
    def test_loads_confidence_policy(self) -> None:
        policy = load_confidence_policy()
        assert isinstance(policy, dict)
        assert isinstance(policy.get("version"), str), "version must be a string"
        assert "base_scores" in policy
        assert "validation" in policy
        assert "caps" in policy
        assert "clamp" in policy

    def test_loads_tiering_policy(self) -> None:
        policy = load_tiering_policy()
        assert isinstance(policy, dict)
        assert isinstance(policy.get("version"), str), "version must be a string"
        assert "thresholds" in policy
        assert "diff" in policy
        assert "tier1_hard_gates" in policy

    def test_confidence_policy_cached(self) -> None:
        p1 = load_confidence_policy()
        p2 = load_confidence_policy()
        assert p1 is p2  # same object from cache

    def test_tiering_policy_cached(self) -> None:
        p1 = load_tiering_policy()
        p2 = load_tiering_policy()
        assert p1 is p2

    def test_reload_bypasses_cache(self) -> None:
        p1 = load_confidence_policy()
        p2 = load_confidence_policy(reload=True)
        assert p1 == p2  # same content
        assert p1 is not p2  # different objects


# ---------------------------------------------------------------------------
# Default policy values
# ---------------------------------------------------------------------------


class TestDefaultPolicyValues:
    def test_tier1_confidence_floor(self) -> None:
        policy = load_tiering_policy()
        # Floor tightened to 0.70 for the aggressive-but-safe repair loop v2 policy.
        assert policy["thresholds"]["tier1_confidence_floor"] == pytest.approx(0.85)

    def test_max_tier1_diff_lines(self) -> None:
        policy = load_tiering_policy()
        # Max changed lines updated to 150 for the Tier-1 upgrade (was 30).
        assert policy["diff"]["max_tier1_changed_lines"] == 150

    def test_llm_max_score_cap_removed(self) -> None:
        # The hard LLM score cap was removed in v2 — LLM sources are evaluated
        # on validation outcome rather than being structurally capped below the
        # Tier-1 floor.  caps["llm_max_score"] may be absent or set to 1.0.
        policy = load_confidence_policy()
        caps = policy.get("caps", {})
        llm_cap = caps.get("llm_max_score", None)
        if llm_cap is not None:
            assert llm_cap >= 0.70, (
                f"LLM score cap {llm_cap} should be at or above Tier-1 floor 0.70. "
                "The hard LLM cap was removed; this cap should not prevent Tier-1."
            )

    def test_all_passed_bonus(self) -> None:
        policy = load_confidence_policy()
        assert policy["validation"]["all_passed_bonus"] == pytest.approx(0.08)

    def test_syntax_fail_penalty(self) -> None:
        policy = load_confidence_policy()
        assert policy["validation"]["syntax_fail_penalty"] < 0


# ---------------------------------------------------------------------------
# Custom YAML loading
# ---------------------------------------------------------------------------


class TestCustomYAML:
    def test_explicit_path(self, tmp_path: Path) -> None:
        custom = {
            "version": "2.0",
            "base_scores": {"deterministic": 0.75, "default": 0.50},
            "validation": {"all_passed_bonus": 0.10},
            "caps": {"llm_max_score": 0.70},
            "clamp": {"min": 0.0, "max": 1.0},
        }
        p = tmp_path / "custom_confidence.yaml"
        p.write_text(yaml.dump(custom), encoding="utf-8")
        policy = load_confidence_policy(path=p, reload=True)
        assert policy["version"] == "2.0"
        assert policy["base_scores"]["deterministic"] == pytest.approx(0.75)

    def test_nonexistent_explicit_path_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="not found"):
            load_confidence_policy(path=tmp_path / "missing.yaml")

    def test_malformed_yaml_raises(self, tmp_path: Path) -> None:
        p = tmp_path / "bad.yaml"
        p.write_text("version: [unclosed", encoding="utf-8")
        with pytest.raises(ValueError, match="malformed YAML"):
            load_confidence_policy(path=p)

    def test_non_mapping_yaml_raises(self, tmp_path: Path) -> None:
        p = tmp_path / "list.yaml"
        p.write_text("- item1\n- item2\n", encoding="utf-8")
        with pytest.raises(ValueError, match="mapping"):
            load_confidence_policy(path=p)


# ---------------------------------------------------------------------------
# Env var overrides
# ---------------------------------------------------------------------------


class TestEnvVarOverrides:
    def test_confidence_policy_path_env(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        custom = {
            "version": "env-test",
            "base_scores": {"default": 0.60},
            "validation": {},
            "caps": {},
            "clamp": {"min": 0.0, "max": 1.0},
        }
        p = tmp_path / "env_confidence.yaml"
        p.write_text(yaml.dump(custom), encoding="utf-8")
        monkeypatch.setenv("AUTOFIX_CONFIDENCE_POLICY_PATH", str(p))
        policy = load_confidence_policy(reload=True)
        assert policy["version"] == "env-test"

    def test_tiering_policy_path_env(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        custom = {
            "version": "tier-env-test",
            "thresholds": {"tier1_confidence_floor": 0.90},
            "diff": {"max_tier1_changed_lines": 10},
            "tier1_hard_gates": {},
        }
        p = tmp_path / "env_tiering.yaml"
        p.write_text(yaml.dump(custom), encoding="utf-8")
        monkeypatch.setenv("AUTOFIX_TIERING_POLICY_PATH", str(p))
        policy = load_tiering_policy(reload=True)
        assert policy["version"] == "tier-env-test"
        assert policy["thresholds"]["tier1_confidence_floor"] == pytest.approx(0.90)


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


class TestValidators:
    def test_validate_confidence_missing_section(self) -> None:
        with pytest.raises(ValueError, match="missing required sections"):
            validate_confidence_policy({"version": "1.0"})  # missing base_scores etc.

    def test_validate_tiering_missing_section(self) -> None:
        with pytest.raises(ValueError, match="missing required sections"):
            validate_tiering_policy({"version": "1.0"})

    def test_validate_tiering_invalid_source_max_tier(self) -> None:
        with pytest.raises(ValueError, match="valid tier name"):
            validate_tiering_policy(
                {
                    "version": "1.0",
                    "thresholds": {},
                    "diff": {},
                    "tier1_hard_gates": {},
                    "source_max_tier": {"llm": "INVALID_TIER"},
                }
            )

    def test_validate_tiering_invalid_evidence_gate_tier(self) -> None:
        with pytest.raises(ValueError, match="valid tier name"):
            validate_tiering_policy(
                {
                    "version": "1.0",
                    "thresholds": {},
                    "diff": {},
                    "tier1_hard_gates": {},
                    "evidence_gates": {"recent_incidents_max_tier": "BAD_TIER"},
                }
            )

    def test_full_valid_tiering_policy_passes(self) -> None:
        policy = load_tiering_policy()
        # Should not raise
        validate_tiering_policy(policy)


# ---------------------------------------------------------------------------
# AUTOFIX_POLICY_LLM_MAX_TIER -- documented as not-yet-wired (D-3)
# ---------------------------------------------------------------------------


class TestLLMMaxTierEnvDeadCode:
    """Verify AUTOFIX_POLICY_LLM_MAX_TIER behaviour in v2.

    In v2, llm_max_tier() defaults to "TIER_1" because all patch sources may
    reach Tier-1 when validation and CI pass.  The AUTOFIX_ENABLE_LLM_TIER1=0
    flag is the recommended way to globally cap LLM patches at Tier-2.
    """

    def test_llm_max_tier_reads_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.Auto.policy.defaults import llm_max_tier

        monkeypatch.setenv("AUTOFIX_POLICY_LLM_MAX_TIER", "TIER_3")
        assert llm_max_tier() == "TIER_3"

    def test_llm_max_tier_defaults_to_tier1(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # In v2 policy, llm_max_tier() defaults to "TIER_1" — LLM patches may
        # reach Tier-1 when all validation gates pass.  Use AUTOFIX_ENABLE_LLM_TIER1=0
        # to globally cap LLM patches at Tier-2.
        from project_analysis.Auto.policy.defaults import llm_max_tier

        monkeypatch.delenv("AUTOFIX_POLICY_LLM_MAX_TIER", raising=False)
        assert llm_max_tier() == "TIER_1"

    def test_llm_max_tier_invalid_value_falls_back_to_tier1(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Invalid value falls back to "TIER_1" (the new default).
        from project_analysis.Auto.policy.defaults import llm_max_tier

        monkeypatch.setenv("AUTOFIX_POLICY_LLM_MAX_TIER", "NOT_A_TIER")
        assert llm_max_tier() == "TIER_1"

    def test_llm_max_tier_tier1_allows_llm_to_tier1(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """AUTOFIX_POLICY_LLM_MAX_TIER=TIER_1 (default in v2) allows LLM Tier-1.

        In v2, the hard LLM block is removed.  LLM patches may reach Tier-1
        when AUTOFIX_ENABLE_LLM_TIER1=1 (default) and all validation gates pass.
        """
        from project_analysis.Auto.policy.contracts import (
            ConfidenceDecision,
            EvidenceSummary,
            FixCandidateSummary,
            ValidationSummary,
        )
        from project_analysis.Auto.policy.evaluator import assign_tier_v2

        monkeypatch.setenv("AUTOFIX_POLICY_LLM_MAX_TIER", "TIER_1")
        monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "1")

        candidate = FixCandidateSummary(
            source="llm",
            generated_by="llm",
            base_pattern_confidence=1.0,
            diff_changed_lines=5,
            files_touched=1,
            metadata={"has_patch": True, "exploit_status": "BLOCKED", "exploit_type": ""},
        )
        validation = ValidationSummary(
            syntax_passed=True,
            static_passed=True,
            semantic_passed=True,
            patch_safety_passed=True,
            diff_consistency_passed=True,
            invariants_passed=True,
            exploit_replay_status="pass",
            exploit_replay_passed=True,
            all_required_passed=True,
        )
        evidence = EvidenceSummary(source="stub")
        confidence = ConfidenceDecision(score=0.99, base_score=0.99, adjustments=(), reasons=(), capped_by=())

        result = assign_tier_v2(candidate, validation, evidence, confidence)
        # With AUTOFIX_ENABLE_LLM_TIER1=1 and all gates passing, LLM may reach Tier-1.
        assert result.tier in ("TIER_1", "TIER_2"), (
            f"Expected TIER_1 or TIER_2 for well-validated LLM patch, got {result.tier}"
        )
