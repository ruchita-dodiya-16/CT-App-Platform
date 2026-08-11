import json

import pytest

from services.mcp_security.context_store import get
from services.mcp_security.errors import MCPSecurityError
from services.mcp_security.intent_service import run_secure_intent


def test_happy_path_with_stubbed_llm(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["user→backend"],
            "object_id_in_path": True,
        },
    )
    res = run_secure_intent(
        user_id=1,
        org_id=1,
        project_id=2,
        task="Add an endpoint that lets a user cancel one of their appointments.",
        files_touched=["appt.py"],
        repo_signals={},
    )
    assert "ownership_filter" in res["brief_text"]
    assert "context_id" in res


def test_llm_failure_falls_back_deterministic(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response("secure_intent_classifier", Exception("LLM Error"))
    res = run_secure_intent(
        user_id=1,
        org_id=1,
        project_id=2,
        task="Add an endpoint that lets a user cancel one of their appointments.",
        files_touched=["appt.py"],
        repo_signals={},
    )
    assert "context_id" in res
    assert "brief_text" in res
    assert "ownership_filter" in res["brief_text"]


def test_redaction_applied_to_task_text(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["none"],
            "object_id_in_path": False,
        },
    )
    run_secure_intent(
        user_id=1,
        org_id=1,
        project_id=2,
        task="My email is sensitive@example.com",
        files_touched=["appt.py"],
        repo_signals={},
    )
    call = stub_run_json_agent.calls[0]
    msg = json.loads(call["user_message"])
    assert "sensitive@example.com" not in msg["task"]


def test_files_touched_basenames_only_rejected_invalid(tmp_workspace):
    with pytest.raises(MCPSecurityError) as exc:
        run_secure_intent(
            user_id=1, org_id=1, project_id=2, task="task", files_touched=["../etc/passwd"], repo_signals={}
        )
    assert exc.value.status_code == 400


def test_persists_context_record(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["none"],
            "object_id_in_path": False,
        },
    )
    res = run_secure_intent(user_id=1, org_id=1, project_id=2, task="task", files_touched=["appt.py"], repo_signals={})
    rec = get(res["context_id"], org_id=1, zero_config=False)
    assert rec["context_id"] == res["context_id"]


def test_zero_config_no_org(stub_run_json_agent, cwd_isolated):
    stub_run_json_agent.set_response(
        "secure_intent_classifier",
        {
            "task_types": ["crud"],
            "stride_ai_letters": ["S"],
            "trust_boundaries_crossed": ["none"],
            "object_id_in_path": False,
        },
    )
    res = run_secure_intent(
        user_id=1, org_id=None, project_id=None, task="task", files_touched=["appt.py"], repo_signals={}
    )
    rec = get(res["context_id"], org_id=0, zero_config=True)
    assert rec["context_id"] == res["context_id"]


def test_no_vendor_sdk_imports():
    import glob
    import re
    from pathlib import Path

    base_dir = Path(__file__).parent.parent.parent.parent / "services" / "mcp_security"
    for py_file in base_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert not re.search(r"import claude_agent_sdk", content), f"Found claude_agent_sdk import in {py_file}"
        assert not re.search(r"from claude_agent_sdk", content), f"Found claude_agent_sdk import in {py_file}"
        assert not re.search(r"import anthropic", content), f"Found anthropic import in {py_file}"
        assert not re.search(r"from anthropic", content), f"Found anthropic import in {py_file}"
        assert not re.search(r"import openai", content), f"Found openai import in {py_file}"
        assert not re.search(r"from openai", content), f"Found openai import in {py_file}"
