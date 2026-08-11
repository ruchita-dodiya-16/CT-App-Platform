# -*- coding: utf-8 -*-
"""
Automated tests mapped to ``POLICY_INTELLIGENCE_EDGE_CASES.md``.

- Default run: **no Claude SDK calls** (use ``pytest -m "not sdk_live"`` explicitly if you add live tests).
- IDs in docstrings like ``EC-2.1`` refer to rows in the edge-case doc.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

AI_ENGINE_ROOT = Path(__file__).resolve().parent
if str(AI_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_ENGINE_ROOT))

from policy_intelligence.context_pack_bridge import documents_from_context_pack_json  # noqa: E402
from policy_intelligence.hook_input_processor import process_hook_input  # noqa: E402
from policy_intelligence.json_extract import parse_json_object  # noqa: E402
from policy_intelligence.policy_distiller_agent import run_policy_distiller_agent  # noqa: E402
from policy_intelligence.rule_merge_service import (  # noqa: E402
    merge_and_deduplicate_rules,
    merge_with_existing,
)
from policy_intelligence.rule_selector import select_relevant_rules  # noqa: E402
from policy_intelligence.rules_schema import (  # noqa: E402
    IntentOutput,
    RuleRecord,
    rules_records_to_yaml_dict,
    validate_rule_dict,
    validate_rules_document,
)
from policy_intelligence.validation_output_builder import build_validation_output  # noqa: E402
from policy_intelligence.workspace_manager import (  # noqa: E402
    ensure_org_workspace,
    ensure_project_workspace,
    org_rules_path,
    organisation_workspace_root,
)
from policy_intelligence.yaml_store import load_rules, load_yaml, save_rules, save_yaml  # noqa: E402

# --------------------------------------------------------------------------- #
# §1 Workspace
# --------------------------------------------------------------------------- #


def test_ec_1_1_fresh_org_project_all_subdirs_exist(tmp_path, monkeypatch) -> None:
    """EC-1.1: required tree exists."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "ow"))
    org_id, pid = "org_a", "proj_b"
    root = ensure_project_workspace(org_id, pid)
    assert (root / ".claude").is_dir()
    assert (root / "analysis").is_dir()
    assert (root / "repos").is_dir()
    assert (root / "runtime_configs").is_dir()
    assert (root / "uploaded_project_docs").is_dir()
    assert (root / "rules").is_dir()
    assert (organisation_workspace_root() / org_id / "uploaded_docs").is_dir()
    assert (organisation_workspace_root() / org_id / "rules").is_dir()


def test_ec_1_2_deep_org_workspace_root_created(tmp_path, monkeypatch) -> None:
    """EC-1.2: nested ORG_WORKSPACE_ROOT parent created."""
    deep = tmp_path / "a" / "b" / "c"
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(deep))
    ensure_org_workspace("o1")
    assert (deep / "o1" / "rules").is_dir()


def test_ec_1_3_idempotent_second_call(tmp_path, monkeypatch) -> None:
    """EC-1.3: second ensure is safe."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "ow"))
    ensure_project_workspace("o", "p")
    ensure_project_workspace("o", "p")
    assert (organisation_workspace_root() / "o" / "project_workspace" / "p" / "rules").is_dir()


# --------------------------------------------------------------------------- #
# §2 Schema / YAML
# --------------------------------------------------------------------------- #


def test_ec_2_1_empty_rules_list_roundtrip(tmp_path, monkeypatch) -> None:
    """EC-2.1."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "ow"))
    ensure_org_workspace("o")
    p = org_rules_path("o")
    save_rules(p, [])
    assert load_rules(p) == []


def test_ec_2_2_missing_optional_tags_source_refs_normalized() -> None:
    """EC-2.2: validate adds defaults via rule processing."""
    raw = {
        "id": "r1",
        "title": "T",
        "description": "D",
        "severity": "low",
        "applies_to": [],
        "patterns": [],
        "anti_patterns": [],
        "guidance": [],
    }
    r = validate_rule_dict(raw)
    assert r.tags == []
    assert r.source_refs == []


def test_ec_2_3_invalid_severity_coerced_to_medium() -> None:
    """EC-2.3."""
    r = validate_rule_dict(
        {
            "id": "x",
            "title": "T",
            "description": "D",
            "severity": "SEVERE",
            "applies_to": [],
            "patterns": [],
            "anti_patterns": [],
            "guidance": [],
        }
    )
    assert r.severity == "medium"


def test_ec_2_6_save_yaml_non_rules_dict(tmp_path) -> None:
    """EC-2.6: arbitrary mapping saves without rules validation."""
    p = tmp_path / "meta.yaml"
    save_yaml(p, {"kind": "config", "version": 1})
    assert load_yaml(p) == {"kind": "config", "version": 1}


def test_ec_2_7_corrupt_yaml_raises(tmp_path) -> None:
    """EC-2.7."""
    p = tmp_path / "bad.yaml"
    p.write_text("{ not yaml: [[", encoding="utf-8")
    with pytest.raises(yaml.YAMLError):
        load_yaml(p)


# --------------------------------------------------------------------------- #
# §3 Merge
# --------------------------------------------------------------------------- #


def test_ec_3_2_invalid_rule_dict_skipped() -> None:
    """EC-3.2: no title skipped."""
    raw = [
        {
            "id": "a",
            "title": "",
            "description": "D",
            "severity": "low",
            "applies_to": [],
            "patterns": [],
            "anti_patterns": [],
            "guidance": [],
        },
        {
            "id": "b",
            "title": "OK",
            "description": "D",
            "severity": "low",
            "applies_to": [],
            "patterns": [],
            "anti_patterns": [],
            "guidance": [],
        },
    ]
    m = merge_and_deduplicate_rules(raw)
    assert len(m) == 1
    assert m[0].id == "b"


def test_ec_3_3_merge_with_existing_empty_new() -> None:
    """EC-3.3."""
    existing = [
        RuleRecord("1", "A", "D", "low", [], [], [], [], [], []),
    ]
    out = merge_with_existing([], existing)
    assert len(out) == 1
    assert out[0].title == "A"


def test_ec_3_4_guidance_merge_capped_at_50() -> None:
    """EC-3.4."""
    g1 = [f"line-{i}" for i in range(40)]
    g2 = [f"other-{i}" for i in range(40)]
    raw = [
        {
            "id": "a",
            "title": "S",
            "description": "D",
            "severity": "low",
            "applies_to": [],
            "patterns": [],
            "anti_patterns": [],
            "guidance": g1,
        },
        {
            "id": "b",
            "title": "S",
            "description": "D",
            "severity": "high",
            "applies_to": [],
            "patterns": [],
            "anti_patterns": [],
            "guidance": g2,
        },
    ]
    m = merge_and_deduplicate_rules(raw)
    assert len(m) == 1
    assert len(m[0].guidance) <= 50


# --------------------------------------------------------------------------- #
# §4 Context pack bridge
# --------------------------------------------------------------------------- #


def test_ec_4_1_context_pack_missing_file(tmp_path) -> None:
    """EC-4.1."""
    with pytest.raises(FileNotFoundError):
        documents_from_context_pack_json(tmp_path / "nope.json")


def test_ec_4_2_empty_pack_minimal_docs(tmp_path) -> None:
    """EC-4.2."""
    p = tmp_path / "pack.json"
    p.write_text(json.dumps({"documents": [], "rules": [], "definitions": []}), encoding="utf-8")
    docs = documents_from_context_pack_json(p)
    assert docs == []


def test_ec_4_3_large_rules_truncated(tmp_path) -> None:
    """EC-4.3: rules JSON capped at 80k in bridge."""
    huge = [{"policy": "x" * 100} for _ in range(2000)]
    p = tmp_path / "pack.json"
    p.write_text(json.dumps({"documents": [], "rules": huge, "definitions": []}), encoding="utf-8")
    docs = documents_from_context_pack_json(p)
    rules_doc = next(d for d in docs if d.get("name") == "context_pack.rules")
    assert len(rules_doc["content"]) <= 80_000 + 100


def test_ec_4_4_invalid_json_raises(tmp_path) -> None:
    """EC-4.4."""
    p = tmp_path / "bad.json"
    p.write_text("{", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        documents_from_context_pack_json(p)


# --------------------------------------------------------------------------- #
# §5 SDK wiring (no live API)
# --------------------------------------------------------------------------- #


def test_ec_5_2_invalid_agent_key_keyerror() -> None:
    """EC-5.2: unknown key before network."""
    from policy_intelligence.sdk_runner import run_policy_intelligence_agent

    with pytest.raises(KeyError):
        run_policy_intelligence_agent(  # type: ignore[arg-type]
            agent_key="not_registered",
            user_message="hi",
        )


def test_ec_5_3_create_policy_intelligence_agents_five_keys() -> None:
    """EC-5.3."""
    from policy_intelligence.agent_definitions import create_policy_intelligence_agents

    agents = create_policy_intelligence_agents()
    assert set(agents.keys()) == {
        "policy_distiller",
        "project_policy",
        "intent_analyzer",
        "guidance_agent",
        "validation_agent",
    }


def test_ec_5_4_prompt_matches_agent_helpers_no_drift() -> None:
    """EC-5.4: AgentDefinition.prompt == agent_helpers module prompt."""
    from policy_intelligence.agent_definitions import create_policy_intelligence_agents
    from policy_intelligence.agent_helpers import intent_analyzer as ia_h
    from policy_intelligence.agent_helpers import policy_distiller as pd_h

    m = create_policy_intelligence_agents()
    assert m["policy_distiller"].prompt == pd_h.policy_distiller_prompt
    assert m["intent_analyzer"].prompt == ia_h.intent_analyzer_prompt


def test_ec_5_5_default_model_aliases_are_provider_agnostic() -> None:
    """EC-5.5: agents use model_alias (provider-agnostic) not hardcoded model strings."""
    from policy_intelligence.agent_definitions import create_policy_intelligence_agents

    m = create_policy_intelligence_agents()
    # Reasoner-class agents use agent_reasoner alias (unless overridden by env var)
    for key in ("policy_distiller", "project_policy", "intent_analyzer", "guidance_agent"):
        alias = m[key].model_alias
        # Must be a profile alias, never a raw provider model name
        assert "/" not in alias, (
            f"{key}.model_alias should be a profile alias, not a provider model string: {alias!r}"
        )
        assert alias  # must be non-empty
    # Fast agents use agent_fast alias
    fast_alias = m["validation_agent"].model_alias
    assert "/" not in fast_alias, (
        f"validation_agent.model_alias should be a profile alias: {fast_alias!r}"
    )
    # Field name is model_alias, not model
    assert hasattr(m["policy_distiller"], "model_alias")
    assert not hasattr(m["policy_distiller"], "model") or m["policy_distiller"].model_alias


def test_ec_5_8_parse_json_object_strips_markdown_fence() -> None:
    """EC-5.8."""
    text = '```json\n{"rules": [{"id": "a"}]}\n```'
    d = parse_json_object(text)
    assert d["rules"][0]["id"] == "a"


def test_ec_5_8b_parse_json_object_accepts_repeated_fenced_json() -> None:
    """EC-5.8b."""
    text = (
        '```json\n{"follows_rules": true, "violations": []}\n```\n'
        '```json\n{"follows_rules": true, "violations": []}\n```'
    )
    d = parse_json_object(text)
    assert d == {"follows_rules": True, "violations": []}


def test_ec_5_9_parse_json_object_non_json_raises() -> None:
    """EC-5.9."""
    with pytest.raises((ValueError, json.JSONDecodeError)):
        parse_json_object("hello no braces")


def test_ec_5_10_sdk_runner_uses_agent_runtime() -> None:
    """EC-5.10: sdk_runner routes through ai_runtime.agent_runtime, not Claude SDK."""
    import inspect

    from policy_intelligence import sdk_runner

    src = inspect.getsource(sdk_runner)
    # Must use ai_runtime, never direct Claude SDK
    assert "ai_runtime" in src
    assert "agent_runtime" in src
    # Must not import anthropic directly
    assert "import anthropic" not in src
    assert "claude_agent_sdk" not in src


def test_ec_5_11_policy_distiller_empty_docs_no_sdk() -> None:
    """EC-5.11."""
    assert run_policy_distiller_agent("org", []) == []


def test_ec_5_12_policy_distiller_fallback_persists_yaml(tmp_path, monkeypatch) -> None:
    """Fallback: if the agent returns YAML and skips tools, caller persists it."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "ow"))
    yaml_output = """
rules:
  - id: enc_pii
    title: Encrypt PII
    description: Encrypt personal data at rest.
    severity: high
    applies_to: [code]
    patterns: []
    anti_patterns: []
    guidance:
      - Use encryption at rest
"""

    with patch(
        "policy_intelligence.policy_distiller_agent.run_policy_intelligence_agent",
        return_value=yaml_output,
    ):
        out = run_policy_distiller_agent(
            "org_yaml",
            [{"name": "policy.md", "content": "Encrypt personal data."}],
            cwd=str(tmp_path),
        )

    assert len(out) == 1
    assert load_rules(org_rules_path("org_yaml"))[0].title == "Encrypt PII"


# --------------------------------------------------------------------------- #
# §7 Hook / guidance (SDK mocked)
# --------------------------------------------------------------------------- #


def test_ec_7_4_use_llm_guidance_false_no_second_llm(tmp_path, monkeypatch) -> None:
    """EC-7.4: with intent mocked, guidance list empty and no run_guidance_agent."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "ow"))
    from policy_intelligence.guidance_service import build_guidance_payload

    ensure_org_workspace("hook_o")
    save_rules(
        org_rules_path("hook_o"),
        [
            RuleRecord(
                "r1",
                "Secrets",
                "Never commit api keys",
                "high",
                ["code"],
                [],
                [],
                ["rotate keys"],
            )
        ],
    )
    fake_intent = IntentOutput(intent="add login form", entities=[], risk_areas=["auth"])

    with patch(
        "policy_intelligence.guidance_service.run_intent_analyzer_agent",
        return_value=fake_intent,
    ) as mock_i:
        with patch("policy_intelligence.guidance_service.run_guidance_agent") as mock_g:
            out = build_guidance_payload(
                {"user_prompt": "x", "org_id": "hook_o", "project_id": "p1"},
                use_llm_guidance=False,
            )
    mock_i.assert_called_once()
    mock_g.assert_not_called()
    assert out.guidance == []
    assert out.intent == "add login form"
    assert len(out.relevant_rules) >= 1


def test_ec_7_5_selector_fallback_when_no_token_overlap() -> None:
    """EC-7.5: fallback to severity ordering."""
    intent = IntentOutput(intent="zzz unrelated tokens qqq", entities=[], risk_areas=[])
    rules = [
        RuleRecord("a", "Low", "L", "low", [], [], [], []),
        RuleRecord("b", "High", "H", "high", [], [], [], []),
    ]
    sel = select_relevant_rules(intent, rules, [], max_rules=5, min_score=0.99)
    assert len(sel) >= 1
    assert sel[0].severity == "high"


# --------------------------------------------------------------------------- #
# §8 Validation output builder
# --------------------------------------------------------------------------- #


def test_ec_8_2_violations_force_follows_false() -> None:
    """EC-8.2."""
    out = build_validation_output(
        {
            "follows_rules": True,
            "violations": [{"rule_id": "r1", "detail": "bad", "severity": "high"}],
            "suggestions": [],
        }
    )
    assert out.follows_rules is False
    assert len(out.violations) == 1


def test_ec_8_3_suggestions_string_and_object() -> None:
    """EC-8.3."""
    out = build_validation_output(
        {
            "follows_rules": True,
            "violations": [],
            "suggestions": ["plain", {"text": "obj", "related_rule_ids": ["r1"]}],
        }
    )
    assert len(out.suggestions) == 2
    assert out.suggestions[0].text == "plain"
    assert out.suggestions[1].related_rule_ids == ["r1"]


# --------------------------------------------------------------------------- #
# §10 Orchestrator facades
# --------------------------------------------------------------------------- #


def test_ec_10_4_policy_orchestrator_entrypoints(tmp_path, monkeypatch) -> None:
    """EC-10.4: imports and workspace facade."""
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "ow"))
    from policy_intelligence.policy_orchestrator import run_phase1_workspace

    paths = run_phase1_workspace("orch_o", "orch_p")
    assert Path(paths["org_rules"]).name == "org_rules.yaml"
    assert Path(paths["project_rules"]).name == "project_rules.yaml"
    assert Path(paths["org_rules"]).parent.is_dir()


# --------------------------------------------------------------------------- #
# create_agents registration (backend on path)
# --------------------------------------------------------------------------- #


def test_create_agents_policy_intelligence_registration() -> None:
    try:
        from project_analysis.helpers.create_agents import create_policy_intelligence_agents
    except ImportError:
        pytest.skip("project_analysis not on PYTHONPATH")
    agents = create_policy_intelligence_agents()
    assert "policy_distiller" in agents
    assert "validation_agent" in agents


# --------------------------------------------------------------------------- #
# Legacy smoke (kept names for stability)
# --------------------------------------------------------------------------- #


def test_phase0_schema_roundtrip() -> None:
    r = RuleRecord(
        id="r1",
        title="T",
        description="D",
        severity="high",
        applies_to=["code"],
        patterns=[],
        anti_patterns=[],
        guidance=["g"],
        tags=["t"],
        source_refs=["s"],
    )
    doc = rules_records_to_yaml_dict([r])
    out = validate_rules_document(doc)
    assert len(out) == 1
    assert out[0].id == "r1"


def test_phase1_workspace_and_yaml(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(tmp_path / "ow"))
    org_id, pid = "o1", "p1"
    ensure_project_workspace(org_id, pid)
    p = org_rules_path(org_id)
    rec = [
        RuleRecord(
            id="a",
            title="A",
            description="desc",
            severity="medium",
            applies_to=["api"],
            patterns=[],
            anti_patterns=[],
            guidance=[],
        )
    ]
    save_rules(p, rec)
    loaded = load_rules(p)
    assert loaded[0].title == "A"


def test_hook_processor() -> None:
    h = process_hook_input("  fix auth  ", "org", "proj", {"k": 1})
    assert h.user_prompt == "fix auth"
    assert h.metadata["k"] == 1


def test_merge_dedupe() -> None:
    raw = [
        {
            "id": "x",
            "title": "Same",
            "description": "D",
            "severity": "low",
            "applies_to": [],
            "patterns": [],
            "anti_patterns": [],
            "guidance": [],
        },
        {
            "id": "y",
            "title": "Same",
            "description": "D",
            "severity": "high",
            "applies_to": [],
            "patterns": [],
            "anti_patterns": [],
            "guidance": [],
        },
    ]
    m = merge_and_deduplicate_rules(raw)
    assert len(m) == 1
    assert m[0].severity == "high"


def test_rule_selector() -> None:
    intent = IntentOutput(intent="rotate api keys for authentication service", entities=[], risk_areas=["secrets"])
    rules = [
        RuleRecord("1", "Auth", "Use OAuth for api authentication flows", "high", ["api"], [], [], ["use tls"]),
    ]
    sel = select_relevant_rules(intent, rules, [], max_rules=5, min_score=0.0)
    assert len(sel) >= 1
