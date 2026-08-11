"""Tests for validators/probes/registry.py and validators/config.py probe config."""

from __future__ import annotations

import pytest

from project_analysis.Auto.validators.config import (
    VALID_PROBE_NAMES,
    VALID_SANDBOX_RUNNERS,
    get_probe_names,
    get_sandbox_runner_name,
)
from project_analysis.Auto.validators.probes.noop_probe import NoopProbe
from project_analysis.Auto.validators.probes.registry import get_configured_probes

# ---------------------------------------------------------------------------
# config.get_probe_names
# ---------------------------------------------------------------------------


def test_default_env_returns_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOFIX_VALIDATOR_PROBES", raising=False)
    names = get_probe_names()
    assert names == ["noop"]


def test_explicit_noop_returns_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "noop")
    assert get_probe_names() == ["noop"]


def test_explicit_trufflehog_zap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "trufflehog,zap")
    names = get_probe_names()
    assert "trufflehog" in names
    assert "zap" in names
    assert len(names) == 2


def test_noop_trufflehog_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "noop,trufflehog")
    names = get_probe_names()
    assert names[0] == "noop"
    assert names[1] == "trufflehog"


def test_unknown_probe_name_raises_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "noop,totally_unknown_probe")
    with pytest.raises(ValueError, match="Unknown probe name"):
        get_probe_names()


def test_entirely_unknown_probe_name_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "fuzzer")
    with pytest.raises(ValueError, match="Unknown probe name"):
        get_probe_names()


def test_empty_env_falls_back_to_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "")
    names = get_probe_names()
    assert names == ["noop"]


def test_whitespace_only_env_falls_back_to_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "   ")
    names = get_probe_names()
    assert names == ["noop"]


def test_whitespace_around_probe_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "  noop  ,  trufflehog  ")
    names = get_probe_names()
    assert names == ["noop", "trufflehog"]


def test_uppercase_probe_names_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "NOOP,TRUFFLEHOG")
    names = get_probe_names()
    assert names == ["noop", "trufflehog"]


def test_mixed_case_probe_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "NoOp")
    names = get_probe_names()
    assert names == ["noop"]


def test_all_valid_probe_names_are_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", ",".join(sorted(VALID_PROBE_NAMES)))
    names = get_probe_names()
    assert set(names) == VALID_PROBE_NAMES


# ---------------------------------------------------------------------------
# config.get_sandbox_runner_name
# ---------------------------------------------------------------------------


def test_default_sandbox_runner_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOFIX_SANDBOX_RUNNER", raising=False)
    assert get_sandbox_runner_name() == "noop"


def test_sandbox_runner_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_SANDBOX_RUNNER", "local")
    assert get_sandbox_runner_name() == "local"


def test_sandbox_runner_unknown_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_SANDBOX_RUNNER", "docker")
    with pytest.raises(ValueError, match="Unknown AUTOFIX_SANDBOX_RUNNER"):
        get_sandbox_runner_name()


def test_all_valid_sandbox_runners_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    for runner_name in VALID_SANDBOX_RUNNERS:
        monkeypatch.setenv("AUTOFIX_SANDBOX_RUNNER", runner_name)
        assert get_sandbox_runner_name() == runner_name


# ---------------------------------------------------------------------------
# get_configured_probes
# ---------------------------------------------------------------------------


def test_default_get_configured_probes_returns_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTOFIX_VALIDATOR_PROBES", raising=False)
    probes = get_configured_probes()
    assert len(probes) == 1
    assert isinstance(probes[0], NoopProbe)


def test_get_configured_probes_noop_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "noop")
    probes = get_configured_probes()
    assert all(isinstance(p, NoopProbe) for p in probes)


def test_get_configured_probes_trufflehog_zap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "trufflehog,zap")
    probes = get_configured_probes()
    assert len(probes) == 2
    probe_types = {type(p).__name__ for p in probes}
    assert "TruffleHogProbe" in probe_types
    assert "ZAPProbe" in probe_types


def test_get_configured_probes_all_three(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "noop,trufflehog,zap")
    probes = get_configured_probes()
    assert len(probes) == 3


def test_get_configured_probes_unknown_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "scanme")
    with pytest.raises(ValueError):
        get_configured_probes()


def test_get_configured_probes_returns_fresh_instances() -> None:
    probes_a = get_configured_probes()
    probes_b = get_configured_probes()
    assert probes_a is not probes_b
