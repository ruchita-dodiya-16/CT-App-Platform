"""Tests for validation_engine.py — probe integration, backward compat, serialization.

Covers:
- run_strict_validation backward compatibility (no new params)
- run_strict_validation with injected sandbox/probe context
- exploit_probe_results serialized in ValidationResults and AutoFixResult
- existing validation fields still present
- edge cases: evidence_summary, route/entrypoint hints, Windows/POSIX paths
- future graph compatibility (injected EvidenceSummary-like objects)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults
from project_analysis.Auto.v2_models import (
    ControlPoint,
    ExploitContext,
    ExploitType,
    ExploitValidation,
)
from project_analysis.Auto.validators.probes.base import ExploitProbe, ProbeContext, ProbeResult
from project_analysis.Auto.validators.sandbox import (
    NoopSandboxRunner,
    SandboxRunner,
)
from project_analysis.Auto.validators.validation_engine import run_strict_validation

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _python_finding(**kwargs: Any) -> dict:
    base = {
        "title": "Hardcoded API Key",
        "archetype": "runtime_exposure_mismatch",
        "severity": "high",
        "locations": [{"file": "auth.py", "lines": "1-1"}],
        "evidence": 'API_KEY = "sk-live-xxxx"',
    }
    base.update(kwargs)
    return base


def _secret_original() -> str:
    return 'import os\nAPI_KEY = "sk-live-xxxx"\n'


def _secret_patched() -> str:
    return 'import os\nAPI_KEY = os.getenv("API_KEY", "")\n'


def _secret_diff() -> str:
    return '-API_KEY = "sk-live-xxxx"\n+API_KEY = os.getenv("API_KEY", "")\n'


def _exploit_context() -> ExploitContext:
    return ExploitContext(
        finding_id="test-1",
        entry_point="http",
        attack_path=("route", "handler"),
        sink="response",
        exploit="Read key from source",
        locations=({"file": "auth.py"},),
        evidence='API_KEY = "sk-live-xxxx"',
        control_point=ControlPoint.CONFIG,
        exploit_type=ExploitType.MISCONFIG,
        critical_step="leak",
        title="API Key Leak",
    )


# ---------------------------------------------------------------------------
# Backward compatibility — no new params
# ---------------------------------------------------------------------------


def test_backward_compat_no_new_params() -> None:
    """Original call shape must work without modification."""
    result, ev = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert isinstance(result, ValidationResults)
    assert isinstance(ev, ExploitValidation)


def test_backward_compat_syntax_field_present() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert result.syntax in ("pass", "fail")


def test_backward_compat_static_field_present() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert result.static in ("pass", "fail")


def test_backward_compat_exploit_replay_field_present() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert result.exploit_replay in ("pass", "fail", "not_run", "unknown")


def test_backward_compat_passed_property_works() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert isinstance(result.passed, bool)


# ---------------------------------------------------------------------------
# New optional params — sandbox injection
# ---------------------------------------------------------------------------


def test_injected_noop_sandbox_works() -> None:
    result, ev = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


def test_injected_probe_context_works() -> None:
    ctx = ProbeContext(
        repo_root=Path.cwd(),
        finding=_python_finding(),
        route_hint=None,
    )
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        probe_context=ctx,
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


def test_evidence_summary_injected_does_not_crash() -> None:
    """Passing an arbitrary evidence_summary (future KG object) must not crash."""

    class FakeEvidenceSummary:
        graph_nodes = ["auth.py", "routes.py"]
        attack_surface_score = 0.8

    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        evidence_summary=FakeEvidenceSummary(),
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


def test_none_evidence_summary_does_not_crash() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        evidence_summary=None,
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


# ---------------------------------------------------------------------------
# New fields in ValidationResults
# ---------------------------------------------------------------------------


def test_exploit_probe_results_is_tuple() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert isinstance(result.exploit_probe_results, tuple)


def test_exploit_probe_results_contains_dicts() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    for item in result.exploit_probe_results:
        assert isinstance(item, dict)


def test_sandbox_metadata_is_dict() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert isinstance(result.sandbox_metadata, dict)


def test_validator_warnings_is_tuple() -> None:
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert isinstance(result.validator_warnings, tuple)


# ---------------------------------------------------------------------------
# AutoFixResult.to_dict() serialization of new fields
# ---------------------------------------------------------------------------


def test_to_dict_includes_exploit_probe_results() -> None:
    validation, ev = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    ar = AutoFixResult(
        finding_id="test-1",
        pattern_id="hardcoded_secret",
        tier=Tier.TIER_1,
        patch=_secret_diff(),
        confidence=0.9,
        validation_results=validation,
        strategy="deterministic",
    )
    d = ar.to_dict()
    vr = d["validation_results"]
    assert "exploit_probe_results" in vr
    assert isinstance(vr["exploit_probe_results"], list)


def test_to_dict_includes_sandbox_metadata() -> None:
    validation, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    ar = AutoFixResult(
        finding_id="test-1",
        pattern_id="hardcoded_secret",
        tier=Tier.TIER_1,
        patch=_secret_diff(),
        confidence=0.9,
        validation_results=validation,
        strategy="deterministic",
    )
    d = ar.to_dict()
    assert "sandbox_metadata" in d["validation_results"]


def test_to_dict_includes_validator_warnings() -> None:
    validation, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    ar = AutoFixResult(
        finding_id="test-1",
        pattern_id="hardcoded_secret",
        tier=Tier.TIER_1,
        patch=_secret_diff(),
        confidence=0.9,
        validation_results=validation,
        strategy="deterministic",
    )
    d = ar.to_dict()
    assert "validator_warnings" in d["validation_results"]
    assert isinstance(d["validation_results"]["validator_warnings"], list)


def test_to_dict_existing_fields_unchanged() -> None:
    validation, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    ar = AutoFixResult(
        finding_id="test-1",
        pattern_id="hardcoded_secret",
        tier=Tier.TIER_1,
        patch=_secret_diff(),
        confidence=0.9,
        validation_results=validation,
        strategy="deterministic",
    )
    d = ar.to_dict()
    vr = d["validation_results"]
    for key in (
        "syntax",
        "static",
        "semantic",
        "safe",
        "exploit_replay",
        "invariants",
        "diff_consistency",
        "intent_bounds",
    ):
        assert key in vr, f"Existing key missing: {key}"


# ---------------------------------------------------------------------------
# Probe context — route_hint and entrypoint_hint
# ---------------------------------------------------------------------------


def test_route_hint_in_probe_context_does_not_crash() -> None:
    ctx = ProbeContext(
        repo_root=Path.cwd(),
        finding=_python_finding(archetype="authorization_invariant_violation"),
        route_hint="http://localhost:3000/admin",
    )
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        probe_context=ctx,
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


def test_entrypoint_hint_in_probe_context_does_not_crash() -> None:
    ctx = ProbeContext(
        repo_root=Path.cwd(),
        finding=_python_finding(archetype="authorization_invariant_violation"),
        entrypoint_hint="/api/v1/admin",
    )
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        probe_context=ctx,
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


# ---------------------------------------------------------------------------
# Probe exception safety — exploding probe doesn't crash validation engine
# ---------------------------------------------------------------------------


class ExplodingProbe(ExploitProbe):
    @property
    def name(self) -> str:
        return "exploding"

    def applies(self, context: ProbeContext) -> bool:
        return True

    def run(self, context: ProbeContext, sandbox: SandboxRunner) -> ProbeResult:
        raise RuntimeError("probe blew up catastrophically")


def test_exploding_probe_does_not_crash_validation_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import project_analysis.Auto.validators.validation_engine as ve_module

    monkeypatch.setattr(ve_module, "get_configured_probes", lambda: [ExplodingProbe()])
    # Use identical original/modified with empty diff so diff_consistency passes
    # and we reach the probe pipeline.
    code = "x = 1\n"
    result, _ = run_strict_validation(
        language="python",
        original_code=code,
        modified_code=code,
        diff="",
        finding=_python_finding(),
    )
    assert isinstance(result, ValidationResults)
    # The probe error should be recorded in warnings
    assert any("exploding" in w for w in result.validator_warnings)


# ---------------------------------------------------------------------------
# Early-exit path (diff_consistency fail) — new fields should still be present
# ---------------------------------------------------------------------------


def test_early_exit_validation_results_have_new_fields() -> None:
    """Even when validation short-circuits on diff/intent failure, new fields exist."""
    result, _ = run_strict_validation(
        language="python",
        original_code="a = 1\n",
        modified_code="a = 1\n",
        diff="some diff that does not match",
        finding=_python_finding(),
        intent_bounds="fail",
    )
    assert hasattr(result, "exploit_probe_results")
    assert hasattr(result, "sandbox_metadata")
    assert hasattr(result, "validator_warnings")


# ---------------------------------------------------------------------------
# Path edge cases
# ---------------------------------------------------------------------------


def test_probe_context_with_windows_path() -> None:
    ctx = ProbeContext(
        repo_root=Path(r"C:\Users\user\repo"),
        source_file=Path(r"C:\Users\user\repo\auth.py"),
        finding=_python_finding(),
    )
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        probe_context=ctx,
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


def test_probe_context_with_posix_path() -> None:
    ctx = ProbeContext(
        repo_root=Path("/home/user/repo"),
        source_file=Path("/home/user/repo/auth.py"),
        finding=_python_finding(),
    )
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
        probe_context=ctx,
        sandbox_runner=NoopSandboxRunner(),
    )
    assert isinstance(result, ValidationResults)


# ---------------------------------------------------------------------------
# Exploit replay disabled
# ---------------------------------------------------------------------------


def test_exploit_replay_disabled_skips_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_EXPLOIT_REPLAY_ENABLED", "0")
    # With replay disabled, probe_results should be empty
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert result.exploit_probe_results == ()


# ---------------------------------------------------------------------------
# Staging config (dagger_stub sandbox)
# ---------------------------------------------------------------------------


def test_staging_dagger_stub_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_SANDBOX_RUNNER", "dagger_stub")
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "noop")
    result, _ = run_strict_validation(
        language="python",
        original_code=_secret_original(),
        modified_code=_secret_patched(),
        diff=_secret_diff(),
        finding=_python_finding(),
    )
    assert isinstance(result, ValidationResults)
