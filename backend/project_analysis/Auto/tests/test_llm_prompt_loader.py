"""Tests for prompt_loader and prompts module."""

from __future__ import annotations

from pathlib import Path

import pytest

from project_analysis.Auto.llm.prompt_loader import (
    MissingVariableError,
    PromptLoadError,
    detect_missing_variables,
    load_prompt,
    prompt_version,
    redact_secret_values,
    render_prompt,
)

_PROMPT_DIR = Path(__file__).parent.parent / "llm" / "prompts"


# ---------------------------------------------------------------------------
# load_prompt
# ---------------------------------------------------------------------------


def test_load_generate_fix_yaml():
    data = load_prompt("generate_fix", _PROMPT_DIR)
    assert isinstance(data, dict)
    assert "version" in data
    assert "role" in data
    assert "objective" in data


def test_load_repair_fix_yaml():
    data = load_prompt("repair_fix", _PROMPT_DIR)
    assert isinstance(data, dict)
    assert "role" in data


def test_load_rank_candidates_yaml():
    data = load_prompt("rank_candidates", _PROMPT_DIR)
    assert isinstance(data, dict)
    assert "ranking_criteria" in data


def test_load_nonexistent_prompt_raises():
    with pytest.raises(PromptLoadError, match="not found"):
        load_prompt("does_not_exist", _PROMPT_DIR)


def test_load_invalid_yaml_raises(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("key: [invalid yaml{{", encoding="utf-8")
    with pytest.raises(PromptLoadError):
        load_prompt("bad", tmp_path)


def test_load_non_mapping_yaml_raises(tmp_path):
    lst = tmp_path / "list_prompt.yaml"
    lst.write_text("- item1\n- item2\n", encoding="utf-8")
    with pytest.raises(PromptLoadError, match="mapping"):
        load_prompt("list_prompt", tmp_path)


# ---------------------------------------------------------------------------
# prompt_version
# ---------------------------------------------------------------------------


def test_prompt_version_is_12_chars():
    v = prompt_version("generate_fix", _PROMPT_DIR)
    assert len(v) == 12
    assert v.isalnum()


def test_prompt_version_stable():
    v1 = prompt_version("generate_fix", _PROMPT_DIR)
    v2 = prompt_version("generate_fix", _PROMPT_DIR)
    assert v1 == v2


def test_prompt_version_nonexistent_returns_unknown():
    v = prompt_version("nosuchprompt", _PROMPT_DIR)
    assert v == "unknown"


def test_prompt_version_changes_with_content(tmp_path):
    p = tmp_path / "test_p.yaml"
    p.write_text("version: '1.0'\nrole: original\n", encoding="utf-8")
    v1 = prompt_version("test_p", tmp_path)
    p.write_text("version: '1.0'\nrole: changed\n", encoding="utf-8")
    v2 = prompt_version("test_p", tmp_path)
    assert v1 != v2


# ---------------------------------------------------------------------------
# detect_missing_variables
# ---------------------------------------------------------------------------


def test_detect_missing_variables_finds_gaps(tmp_path):
    p = tmp_path / "tmpl.yaml"
    p.write_text("role: '{name}'\nobjective: '{goal}'\n", encoding="utf-8")
    missing = detect_missing_variables("tmpl", {}, tmp_path)
    assert "name" in missing
    assert "goal" in missing


def test_detect_missing_variables_all_provided(tmp_path):
    p = tmp_path / "tmpl2.yaml"
    p.write_text("role: '{name}'\n", encoding="utf-8")
    missing = detect_missing_variables("tmpl2", {"name": "test"}, tmp_path)
    assert missing == []


# ---------------------------------------------------------------------------
# redact_secret_values
# ---------------------------------------------------------------------------


def test_redact_password():
    text = 'password = "supersecret123"'
    result = redact_secret_values(text)
    assert "supersecret123" not in result


def test_redact_api_key():
    text = 'api_key = "sk-1234567890abcdef"'
    result = redact_secret_values(text)
    assert "sk-1234567890abcdef" not in result


def test_redact_private_key():
    # Split header so repo pre-commit detect-private-key does not match the PEM marker.
    pem_header = "-----BEGIN RSA" + " PRIVATE KEY-----"
    text = f"{pem_header}\nMIIEpAIBAAKCAQEA..."
    result = redact_secret_values(text)
    assert pem_header not in result


def test_no_redact_safe_text():
    text = "x = 1 + 2\nprint(x)"
    result = redact_secret_values(text)
    assert result == text


def test_source_code_with_secret_is_redacted_in_prompt(tmp_path):
    """Ensure secrets in source code are redacted before entering prompts."""
    p = tmp_path / "tmpl.yaml"
    p.write_text("role: test\ncode: '{source_code}'\n", encoding="utf-8")
    # Use a pattern that matches: api_key = "longvalue" — matches api[_-]?key pattern
    code_with_secret = 'api_key = "mysecret_longvalue123"\nx = 1'
    # render_prompt with redact_secrets=True should redact
    rendered = render_prompt("tmpl", {"source_code": code_with_secret}, tmp_path, redact_secrets=True)
    assert "mysecret_longvalue123" not in rendered


# ---------------------------------------------------------------------------
# render_prompt
# ---------------------------------------------------------------------------


def test_render_prompt_substitutes_variables(tmp_path):
    p = tmp_path / "hello.yaml"
    p.write_text("greeting: 'Hello {name}!'\n", encoding="utf-8")
    rendered = render_prompt("hello", {"name": "World"}, tmp_path)
    assert "World" in rendered


def test_render_prompt_missing_var_raises(tmp_path):
    p = tmp_path / "needsvar.yaml"
    p.write_text("greeting: 'Hello {missing_var}!'\n", encoding="utf-8")
    with pytest.raises(MissingVariableError, match="missing_var"):
        render_prompt("needsvar", {}, tmp_path)


def test_render_prompt_does_not_use_eval(tmp_path):
    """Template rendering must not execute code."""
    p = tmp_path / "safe.yaml"
    p.write_text("content: '{value}'\n", encoding="utf-8")
    rendered = render_prompt("safe", {"value": "__import__('os').getcwd()"}, tmp_path)
    # The value should appear verbatim, not be executed
    assert "__import__" in rendered


# ---------------------------------------------------------------------------
# EvidenceSummary serialization in prompt
# ---------------------------------------------------------------------------


def test_evidence_summary_serializes_in_prompt(tmp_path):
    from project_analysis.Auto.llm.contracts import EvidenceSummary

    ev = EvidenceSummary(has_tests=True, route_hint="/api", source="test")
    p = tmp_path / "ev.yaml"
    p.write_text("evidence: '{evidence_summary}'\n", encoding="utf-8")
    import json

    rendered = render_prompt("ev", {"evidence_summary": json.dumps(ev.to_dict())}, tmp_path)
    assert "has_tests" in rendered
    assert "/api" in rendered


# ---------------------------------------------------------------------------
# rank_candidates.yaml loads cleanly (D-7: prompt exists, unused by runtime)
# ---------------------------------------------------------------------------


def test_rank_candidates_yaml_loads_cleanly():
    """rank_candidates.yaml is future-ready but currently unused by the runtime.

    The ranking module uses deterministic scoring (ranking.rank_candidates),
    not LLM-based ranking.  This test verifies the YAML template is valid and
    loadable so that when it is wired in future, no format issues arise.
    """
    data = load_prompt("rank_candidates", _PROMPT_DIR)
    assert isinstance(data, dict)
    assert "version" in data
    # Must have structural content that describes the ranking task
    assert any(k in data for k in ("system", "user", "prompt", "messages", "role", "objective", "ranking_criteria"))


def test_prompt_yaml_missing_required_var_fails_clearly(tmp_path):
    """A prompt template with an unfilled required variable must raise clearly."""
    p = tmp_path / "bad.yaml"
    p.write_text("system: 'Hello {missing_var}'\n", encoding="utf-8")
    # rendering without providing 'missing_var' should raise MissingVariableError
    with pytest.raises((MissingVariableError, KeyError, ValueError)):
        render_prompt("bad", {}, tmp_path)
