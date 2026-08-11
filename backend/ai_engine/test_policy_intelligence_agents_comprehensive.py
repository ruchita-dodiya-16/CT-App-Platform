# -*- coding: utf-8 -*-
"""
Comprehensive edge-case and E2E tests for Policy + Intelligence agents and services.

- Uses a **folder** as ``ORG_WORKSPACE_ROOT`` (via ``tmp_path``) for realistic layout.
- **Mocks** ``run_policy_intelligence_agent`` in every consumer module (import boundaries).
- Covers distillation, project ingest from disk, intent, guidance, validation, context pack,
  merge/corrupt YAML, truncation, and orchestrator facades.

Run (from ``backend``)::

    $env:PYTHONPATH=".../backend;.../backend/ai_engine"
    python -m pytest ai_engine/test_policy_intelligence_agents_comprehensive.py -v
"""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable
from unittest.mock import MagicMock, patch

import pytest

AI_ENGINE_ROOT = Path(__file__).resolve().parent
if str(AI_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_ENGINE_ROOT))

from policy_intelligence.context_pack_bridge import documents_from_context_pack_json  # noqa: E402
from policy_intelligence.guidance_agent import run_guidance_agent  # noqa: E402
from policy_intelligence.guidance_service import build_guidance_payload_from_prompt  # noqa: E402
from policy_intelligence.intent_analyzer_agent import run_intent_analyzer_agent  # noqa: E402
from policy_intelligence.policy_distillation_service import (  # noqa: E402
    distill_org_rules_from_context_pack,
    distill_org_rules_to_workspace,
)
from policy_intelligence.policy_distiller_agent import run_policy_distiller_agent  # noqa: E402
from policy_intelligence.policy_orchestrator import (  # noqa: E402
    run_org_pipeline,
    run_phase1_workspace,
    run_pre_code_pipeline,
    run_project_pipeline,
    run_validation_pipeline,
)
from policy_intelligence.post_generation_validation_service import (  # noqa: E402
    run_post_generation_validation,
)
from policy_intelligence.project_policy_agent import run_project_policy_agent  # noqa: E402
from policy_intelligence.project_policy_service import distill_project_rules_to_workspace  # noqa: E402
from policy_intelligence.rules_schema import RuleRecord  # noqa: E402
from policy_intelligence.validation_agent import run_validation_agent  # noqa: E402
from policy_intelligence.workspace_manager import (  # noqa: E402
    ensure_project_workspace,
    org_rules_path,
    project_rules_path,
)
from policy_intelligence.yaml_store import load_rules, save_rules  # noqa: E402


def _rule_json(
    rid: str,
    title: str,
    description: str,
    severity: str = "high",
) -> dict[str, Any]:
    return {
        "id": rid,
        "title": title,
        "description": description,
        "severity": severity,
        "applies_to": ["code"],
        "patterns": [],
        "anti_patterns": [],
        "guidance": [f"Do {title}"],
    }


@contextmanager
def patch_all_sdk_responses(handler: Callable[..., str]):
    """Patch SDK entrypoint in all agent modules so mocks win over real imports."""
    mock_fn = MagicMock(side_effect=handler)
    with (
        patch.multiple(
            "policy_intelligence.policy_distiller_agent",
            run_policy_intelligence_agent=mock_fn,
            create=True,
        ),
        patch.multiple(
            "policy_intelligence.project_policy_agent",
            run_policy_intelligence_agent=mock_fn,
            create=True,
        ),
        patch.multiple(
            "policy_intelligence.intent_analyzer_agent",
            run_policy_intelligence_agent=mock_fn,
            create=True,
        ),
        patch.multiple(
            "policy_intelligence.guidance_agent",
            run_policy_intelligence_agent=mock_fn,
            create=True,
        ),
        patch.multiple(
            "policy_intelligence.validation_agent",
            run_policy_intelligence_agent=mock_fn,
            create=True,
        ),
        patch.multiple(
            "policy_intelligence.agent_json",
            run_policy_intelligence_agent=mock_fn,
            create=True,
        ),
    ):
        yield mock_fn


# --------------------------------------------------------------------------- #
# Helpers: default SDK router
# --------------------------------------------------------------------------- #


def default_sdk_router(**kwargs: Any) -> str:
    key = kwargs["agent_key"]
    if key == "policy_distiller":
        org_id = str(kwargs.get("org_id") or "").strip() or "o"
        save_rules(
            org_rules_path(org_id),
            [RuleRecord(**_rule_json("r_org", "Encrypt PII", "Encrypt data at rest"))],
        )
        return "Wrote rules/org_rules.yaml successfully."
    if key == "project_policy":
        return json.dumps({"rules": [_rule_json("r_proj", "No prod keys", "No secrets in repo", "critical")]})
    if key == "intent_analyzer":
        return json.dumps(
            {
                "intent": "Add OAuth login",
                "entities": ["auth-service"],
                "risk_areas": ["authentication"],
            }
        )
    if key == "guidance_agent":
        return json.dumps(
            {
                "relevant_rules": [_rule_json("r1", "Auth", "Use standard OAuth")],
                "guidance": ["Verify redirect URIs", "Store tokens securely"],
            }
        )
    if key == "validation_agent":
        return json.dumps(
            {
                "follows_rules": False,
                "violations": [{"rule_id": "r_org", "detail": "Missing encryption", "severity": "high"}],
                "suggestions": [{"text": "Use TLS", "related_rule_ids": ["r_org"]}],
            }
        )
    raise AssertionError(f"unexpected agent_key: {key}")


# --------------------------------------------------------------------------- #
# Folder fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture
def org_workspace(tmp_path, monkeypatch) -> Path:
    """Simulate organisation_workspace root under tmp."""
    root = tmp_path / "organisation_workspace"
    monkeypatch.setenv("ORG_WORKSPACE_ROOT", str(root))
    return root


# --------------------------------------------------------------------------- #
# E2E: org distillation from folder + workspace
# --------------------------------------------------------------------------- #


def test_e2e_distill_org_writes_org_rules_yaml(org_workspace, tmp_path) -> None:
    """End-to-end: documents → mocked distiller → org_rules.yaml on disk."""
    org_id = "acme"
    with patch_all_sdk_responses(default_sdk_router):
        out = distill_org_rules_to_workspace(
            org_id,
            [{"name": "policy.md", "content": "All PII must be encrypted."}],
            merge_existing=False,
            cwd=str(tmp_path),
        )
    assert out == org_rules_path(org_id)
    assert out.is_file()
    rules = load_rules(out)
    assert len(rules) == 1
    assert rules[0].title == "Encrypt PII"


def test_e2e_distill_merge_existing_preserves_and_merges(org_workspace, tmp_path) -> None:
    """Edge: agent can preserve existing rules while adding newly distilled ones."""
    org_id = "mergeco"
    path = org_rules_path(org_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    save_rules(
        path,
        [RuleRecord("old", "Old rule", "Legacy", "low", [], [], [], [], [], [])],
    )

    def router(**kw: Any) -> str:
        if kw["agent_key"] == "policy_distiller":
            save_rules(
                org_rules_path(org_id),
                [
                    RuleRecord("old", "Old rule", "Legacy", "low", [], [], [], [], [], []),
                    RuleRecord(**_rule_json("new", "New rule", "Fresh text", "high")),
                ],
            )
            return "Merged existing and new rules."
        return default_sdk_router(**kw)

    with patch_all_sdk_responses(router):
        distill_org_rules_to_workspace(
            org_id,
            [{"content": "doc"}],
            merge_existing=True,
            cwd=str(tmp_path),
        )
    loaded = load_rules(path)
    titles = {r.title for r in loaded}
    assert "Old rule" in titles
    assert "New rule" in titles


def test_e2e_distill_corrupt_existing_yaml_still_saves_new(org_workspace, tmp_path, caplog) -> None:
    """Edge: corrupt existing org_rules.yaml → merge fails → new rules still saved."""
    import logging

    caplog.set_level(logging.WARNING)
    org_id = "broken"
    path = org_rules_path(org_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not: valid: [[yaml", encoding="utf-8")

    with patch_all_sdk_responses(default_sdk_router):
        distill_org_rules_to_workspace(
            org_id,
            [{"content": "x"}],
            merge_existing=True,
            cwd=str(tmp_path),
        )
    rules = load_rules(path)
    assert len(rules) == 1
    assert rules[0].id == "r_org"


def test_e2e_distill_merge_existing_false_overwrites(org_workspace, tmp_path) -> None:
    org_id = "overwrite"
    path = org_rules_path(org_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    save_rules(path, [RuleRecord("x", "Gone", "D", "low", [], [], [], [], [], [])])

    with patch_all_sdk_responses(default_sdk_router):
        distill_org_rules_to_workspace(
            org_id,
            [{"content": "c"}],
            merge_existing=False,
            cwd=str(tmp_path),
        )
    rules = load_rules(path)
    assert len(rules) == 1
    assert rules[0].title == "Encrypt PII"


def test_e2e_context_pack_json_in_folder_to_org_yaml(org_workspace, tmp_path) -> None:
    """Bridge: context pack file on disk → distill_org_rules_from_context_pack."""
    org_id = "frompack"
    pack = tmp_path / "org_context_pack.json"
    pack.write_text(
        json.dumps(
            {
                "documents": [{"title": "Sec policy", "category": "policy", "confidence": 0.9}],
                "rules": [{"policy": "Use MFA", "rule_type": "requirement"}],
                "definitions": [{"term": "PII", "meaning": "Personal data"}],
            }
        ),
        encoding="utf-8",
    )
    with patch_all_sdk_responses(default_sdk_router):
        distill_org_rules_from_context_pack(org_id, pack, cwd=str(tmp_path), merge_existing=False)
    docs = documents_from_context_pack_json(pack)
    assert any("Sec policy" in d.get("content", "") for d in docs)
    assert org_rules_path(org_id).is_file()


# --------------------------------------------------------------------------- #
# E2E: project distillation from uploaded_project_docs folder
# --------------------------------------------------------------------------- #


def test_e2e_project_reads_uploaded_docs_and_writes_project_yaml(org_workspace, tmp_path) -> None:
    org_id, proj_id = "corp", "svc1"
    root = ensure_project_workspace(org_id, proj_id)
    (root / "uploaded_project_docs").mkdir(parents=True, exist_ok=True)
    (root / "uploaded_project_docs" / "notes.txt").write_text("Service must not log secrets.", encoding="utf-8")
    (root / "runtime_configs").mkdir(parents=True, exist_ok=True)
    (root / "runtime_configs" / "app.yml").write_text("env: prod", encoding="utf-8")

    with patch_all_sdk_responses(default_sdk_router):
        out = distill_project_rules_to_workspace(org_id, proj_id, cwd=str(tmp_path))

    assert out == project_rules_path(org_id, proj_id)
    rules = load_rules(out)
    assert len(rules) >= 1
    assert rules[0].title == "No prod keys"


# --------------------------------------------------------------------------- #
# Per-agent edge cases (mocked SDK)
# --------------------------------------------------------------------------- #


def test_policy_distiller_empty_documents_no_sdk_call(org_workspace, tmp_path) -> None:
    with patch_all_sdk_responses(default_sdk_router) as m:
        out = run_policy_distiller_agent("o", [], cwd=str(tmp_path))
    assert out == []
    m.assert_not_called()


def test_policy_distiller_uses_text_key_not_content(org_workspace, tmp_path) -> None:
    with patch_all_sdk_responses(default_sdk_router) as m:
        run_policy_distiller_agent("o", [{"text": "hello", "path": "a.txt"}], cwd=str(tmp_path))
    assert m.called
    call_kw = m.call_args.kwargs
    assert call_kw["org_id"] == "o"
    assert "uploaded_docs" in call_kw["user_message"]
    assert "a.txt" in call_kw["user_message"]


def test_policy_distiller_raises_when_rules_missing(org_workspace, tmp_path) -> None:
    org_id = "missing-rules"

    def bad(**kw: Any) -> str:
        return "I did not write the file."

    with patch_all_sdk_responses(bad):
        with pytest.raises(ValueError, match="did not create"):
            run_policy_distiller_agent(org_id, [{"content": "x"}], cwd=str(tmp_path))


def test_policy_distiller_fallback_persists_yaml_response(org_workspace, tmp_path) -> None:
    org_id = "yaml-fallback"

    def yaml_only(**kw: Any) -> str:
        return """
rules:
  - id: encrypt_pii
    title: Encrypt PII
    description: Encrypt personal data at rest.
    severity: high
    applies_to: [code]
    patterns: []
    anti_patterns: []
    guidance:
      - Use managed encryption
"""

    with patch_all_sdk_responses(yaml_only):
        out = run_policy_distiller_agent(
            org_id,
            [{"name": "policy.md", "content": "Encrypt all personal data."}],
            cwd=str(tmp_path),
        )

    assert out[0]["id"] == "encrypt_pii"
    assert org_rules_path(org_id).is_file()


def test_policy_distiller_raises_when_rules_not_list(org_workspace, tmp_path) -> None:
    org_id = "invalid-rules"

    def bad(**kw: Any) -> str:
        p = org_rules_path(org_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("rules: nope\n", encoding="utf-8")
        return "Wrote invalid rules file."

    with patch_all_sdk_responses(bad):
        with pytest.raises(ValueError, match="rules"):
            run_policy_distiller_agent(org_id, [{"content": "x"}], cwd=str(tmp_path))


def test_project_policy_raises_when_rules_not_list(tmp_path) -> None:
    def bad(**kw: Any) -> str:
        return json.dumps({"rules": {}})

    with patch_all_sdk_responses(bad):
        with pytest.raises(ValueError, match="rules"):
            run_project_policy_agent(project_docs_text="x", cwd=str(tmp_path))


def test_intent_analyzer_parses_fenced_json(tmp_path) -> None:
    def fenced(**kw: Any) -> str:
        return '```json\n{"intent": "fix bug", "entities": ["e1"], "risk_areas": []}\n```'

    with patch_all_sdk_responses(fenced):
        out = run_intent_analyzer_agent("anything", cwd=str(tmp_path))
    assert out.intent == "fix bug"
    assert out.entities == ["e1"]


def test_intent_analyzer_retries_once_on_non_json(tmp_path) -> None:
    calls = {"count": 0}

    def flaky(**kw: Any) -> str:
        calls["count"] += 1
        if calls["count"] == 1:
            return "not valid json"
        return json.dumps({"intent": "retry works", "entities": ["svc"], "risk_areas": ["auth"]})

    with patch_all_sdk_responses(flaky):
        out = run_intent_analyzer_agent("anything", cwd=str(tmp_path))

    assert calls["count"] == 2
    assert out.intent == "retry works"


def test_guidance_agent_truncates_org_rules_to_200_in_payload(tmp_path) -> None:
    captured: dict[str, Any] = {}

    def capture(**kw: Any) -> str:
        payload = json.loads(kw["user_message"])
        captured["org_len"] = len(payload.get("org_rules", []))
        captured["proj_len"] = len(payload.get("project_rules", []))
        return json.dumps({"relevant_rules": [], "guidance": ["ok"]})

    org = [_rule_json(f"id{i}", f"T{i}", "D") for i in range(250)]
    proj = [_rule_json(f"p{i}", f"P{i}", "D") for i in range(220)]

    with patch_all_sdk_responses(capture):
        run_guidance_agent(intent="i", risk_areas=[], org_rules=org, project_rules=proj, cwd=str(tmp_path))

    assert captured["org_len"] == 200
    assert captured["proj_len"] == 200


def test_validation_agent_truncates_code_to_200k(tmp_path) -> None:
    captured: dict[str, Any] = {}

    def capture(**kw: Any) -> str:
        payload = json.loads(kw["user_message"])
        captured["diff_len"] = len(payload.get("code_or_diff", ""))
        return json.dumps({"follows_rules": True, "violations": [], "suggestions": []})

    huge = "x" * 250_000
    with patch_all_sdk_responses(capture):
        run_validation_agent(rules_context=[], code_or_diff=huge, cwd=str(tmp_path))

    assert captured["diff_len"] == 200_000


def test_validation_agent_caps_rules_context_300(tmp_path) -> None:
    captured: dict[str, Any] = {}

    def capture(**kw: Any) -> str:
        payload = json.loads(kw["user_message"])
        captured["ctx"] = len(payload.get("rules_context", []))
        return json.dumps({"follows_rules": True, "violations": [], "suggestions": []})

    ctx = [{"id": str(i)} for i in range(400)]
    with patch_all_sdk_responses(capture):
        run_validation_agent(rules_context=ctx, code_or_diff="diff", cwd=str(tmp_path))

    assert captured["ctx"] == 300


# --------------------------------------------------------------------------- #
# Full service chains (folder + YAML + mocks)
# --------------------------------------------------------------------------- #


def test_e2e_guidance_from_prompt_with_yaml_on_disk(org_workspace, tmp_path) -> None:
    org_id, pid = "gco", "gp1"
    ensure_project_workspace(org_id, pid)
    save_rules(
        org_rules_path(org_id),
        [RuleRecord("r1", "Secrets", "No keys in code", "high", ["code"], [], [], ["scan"])],
    )
    save_rules(
        project_rules_path(org_id, pid),
        [RuleRecord("p1", "Deploy", "Use CI gates", "medium", ["infra"], [], [], [])],
    )

    with patch_all_sdk_responses(default_sdk_router):
        gp = build_guidance_payload_from_prompt("implement login", org_id, pid, cwd=str(tmp_path))

    assert gp.intent == "Add OAuth login"
    assert len(gp.guidance) == 2
    assert any("redirect" in g.lower() for g in gp.guidance)


def test_e2e_validation_against_loaded_rules(org_workspace, tmp_path) -> None:
    org_id, pid = "vco", "vp1"
    ensure_project_workspace(org_id, pid)
    save_rules(
        org_rules_path(org_id),
        [RuleRecord("r_org", "Enc", "Encrypt", "high", ["code"], [], [], [], [], [])],
    )

    with patch_all_sdk_responses(default_sdk_router):
        vo = run_post_generation_validation(
            code_or_diff="+ password = '123'",
            org_id=org_id,
            project_id=pid,
            cwd=str(tmp_path),
        )

    assert vo.follows_rules is False
    assert len(vo.violations) == 1
    assert vo.violations[0].rule_id == "r_org"


def test_validate_code_intent_hint_none_uses_general(org_workspace, tmp_path) -> None:
    """EC-8.4 style: intent_hint None still runs."""
    org_id, pid = "hint", "p"
    ensure_project_workspace(org_id, pid)
    save_rules(
        org_rules_path(org_id),
        [RuleRecord("a", "A", "B", "low", [], [], [], [], [], [])],
    )

    with patch_all_sdk_responses(default_sdk_router):
        vo = run_post_generation_validation(
            code_or_diff="noop",
            org_id=org_id,
            project_id=pid,
            intent_hint=None,
            cwd=str(tmp_path),
        )
    assert isinstance(vo.follows_rules, bool)


# --------------------------------------------------------------------------- #
# Orchestrator facades (full stack mocked)
# --------------------------------------------------------------------------- #


def test_orchestrator_phase1_then_org_then_project_then_guidance_validation(org_workspace, tmp_path) -> None:
    oid, pid = "orch", "p99"
    with patch_all_sdk_responses(default_sdk_router):
        paths = run_phase1_workspace(oid, pid)
        assert Path(paths["org_rules"]).parent.is_dir()
        run_org_pipeline(oid, [{"content": "policies"}], cwd=str(tmp_path))
        run_project_pipeline(oid, pid, cwd=str(tmp_path))
        gp = run_pre_code_pipeline("hi", oid, pid, cwd=str(tmp_path))
        vo = run_validation_pipeline("diff", oid, pid, cwd=str(tmp_path))
    assert gp.intent
    assert vo.violations or not vo.follows_rules


# --------------------------------------------------------------------------- #
# Project policy payload size caps (unit on JSON path)
# --------------------------------------------------------------------------- #


def test_project_policy_truncates_docs_200k_and_runtime_80k(tmp_path) -> None:
    captured: dict[str, Any] = {}

    def capture(**kw: Any) -> str:
        payload = json.loads(kw["user_message"])
        captured["pd"] = len(payload["project_docs"])
        captured["rt"] = len(payload["runtime_configs"])
        return json.dumps({"rules": [_rule_json("x", "Y", "Z")]})

    big_doc = "d" * 250_000
    big_rt = "r" * 100_000
    with patch_all_sdk_responses(capture):
        run_project_policy_agent(
            project_docs_text=big_doc,
            runtime_configs_text=big_rt,
            cwd=str(tmp_path),
        )
    assert captured["pd"] == 200_000
    assert captured["rt"] == 80_000


# --------------------------------------------------------------------------- #
# documents_from_context_pack edge (folder)
# --------------------------------------------------------------------------- #


def test_context_pack_empty_documents_rules_returns_empty_or_rules_only(tmp_path) -> None:
    p = tmp_path / "empty_pack.json"
    p.write_text(json.dumps({"documents": [], "rules": [], "definitions": []}), encoding="utf-8")
    assert documents_from_context_pack_json(p) == []


def test_context_pack_rules_truncation_length(tmp_path) -> None:
    huge_rules = [{"policy": "x" * 500} for _ in range(500)]
    p = tmp_path / "big.json"
    p.write_text(json.dumps({"documents": [], "rules": huge_rules}), encoding="utf-8")
    docs = documents_from_context_pack_json(p)
    rules_doc = next(d for d in docs if d.get("name") == "context_pack.rules")
    assert len(rules_doc["content"]) <= 80_000 + 200
