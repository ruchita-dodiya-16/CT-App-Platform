import json
import uuid

import pytest

from services.mcp_security.decision_store import DecisionRecord, append
from services.mcp_security.diff_review_service import run_secure_diff_review


def test_idor_diff_returns_block_with_ownership_finding(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    diff = "@@ -1 +1 @@\n+ @app.get('/users/{user_id}')"
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert res["verdict"] == "block"
    assert len(res["findings"]) == 1
    assert res["findings"][0]["category"] == "broken_object_auth"
    assert res["findings"][0]["peril"]["total"] >= 8
    assert res["suggested_revision"] != ""


def test_orm_parameterized_sqli_dropped_to_ok(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "input_tampering",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    diff = "@@ -1 +1 @@\n+ db.query(User).filter(User.id == user_id)"
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert res["verdict"] == "ok"
    assert len(res["findings"]) == 0


def test_bearer_csrf_dropped_to_ok(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "csrf_missing",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    diff = "@@ -1 +1 @@\n+ Authorization: Bearer token"
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert res["verdict"] == "ok"
    assert len(res["findings"]) == 0


def test_diff_too_large_returns_warn_with_reason(stub_run_json_agent, tmp_workspace, monkeypatch):
    monkeypatch.setattr(
        "services.mcp_security.diff_review_service.MCP_SECURITY_DIFF_MAX_UTF8_BYTES",
        1024,
    )
    diff = "a" * 1025
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert res["verdict"] == "warn"
    assert res["reason"] == "diff_too_large_for_review"
    assert len(stub_run_json_agent.calls) == 0


def test_hunk_cap_max_5_calls(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_responses("secure_diff_candidate_generator", [{"candidates": []}] * 5)
    diff = ""
    for i in range(12):
        diff += f"@@ -{i} +{i} @@\n+ a\n"
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert len(stub_run_json_agent.calls) == 5
    assert "dropped_hunks=7" in res["reason"]


def test_llm_failure_per_chunk_yields_zero_candidates_pipeline_runs(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_responses(
        "secure_diff_candidate_generator", [{"candidates": []}, Exception("LLM Error"), {"candidates": []}]
    )
    diff = "@@ -1 +1 @@\n+ a\n@@ -2 +2 @@\n+ b\n@@ -3 +3 @@\n+ c"
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert len(stub_run_json_agent.calls) == 3
    assert res["verdict"] == "ok"


def test_llm_failure_for_all_chunks_returns_warn(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_responses("secure_diff_candidate_generator", [Exception("LLM Error")])
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff="@@ -1 +1 @@\n+ test", context_id=None)
    assert res["verdict"] == "warn"
    assert "llm_review_unavailable" in res["reason"]


def test_decision_suppression_masks_prior_finding(stub_run_json_agent, tmp_workspace):
    rec = DecisionRecord(
        record_id=str(uuid.uuid4()),
        decision="false_positive",
        category="broken_object_auth",
        where="routes/appt.py:L42",
        justification="test",
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        created_at="2026-04-20T12:00:00Z",
        created_by_user_id=1,
        project_id=2,
    )
    append(rec, org_id=1, project_id=2, zero_config=False)

    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    diff = "@@ -1 +1 @@\n+ @app.get('/users/{user_id}')"
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert res["verdict"] == "ok"


def test_production_critical_boost_applied(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "routes/appt.py:L42",
                    "rationale_short": "test",
                    "evidence_lines": [42],
                }
            ]
        },
    )
    diff = "@@ -1 +1 @@\n+ @app.get('/users/{user_id}')"

    from services.mcp_security.context_store import ContextRecord, put

    cid = str(uuid.uuid4())
    rec = ContextRecord(
        context_id=cid,
        org_id=1,
        project_id=2,
        created_at="2026-04-20T12:00:00Z",
        expires_at="2099-12-31T23:59:59Z",
        task_types=[],
        stride_ai_letters=[],
        required_controls=[],
        project_rules={},
        defaults={},
        repo_signals={"runtime_critical": "true"},
        architecture_summary={},
        prior_decisions=[],
    )
    put(rec, zero_config=False)

    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=cid)
    assert res["verdict"] == "block"
    assert res["findings"][0]["peril"]["total"] >= 8


def test_diff_review_accepts_line_range_where(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_diff_candidate_generator",
        {
            "candidates": [
                {
                    "category": "broken_object_auth",
                    "where": "main.py:L2-L4",
                    "rationale_short": "test",
                    "evidence_lines": [2, 3, 4],
                }
            ]
        },
    )
    # diff must trigger user_controlled_input=True (via {user_id}) so triage keeps the finding
    diff = "@@ -1 +1,4 @@\n+ @app.get('/items/{user_id}')\n+ def get_item(user_id: int):\n+     item = db.query(Item).get(user_id)\n+     return item"
    res = run_secure_diff_review(user_id=1, org_id=1, project_id=2, diff=diff, context_id=None)
    assert res["verdict"] == "block"
    assert res["findings"][0]["where"] == "main.py:L2-L4"


def test_diff_review_falls_back_to_raw_diff_chunk(stub_run_json_agent, tmp_workspace):
    def _response():
        payload = json.loads(stub_run_json_agent.calls[-1]["user_message"])
        assert "request.json()" in payload["diff_chunk"]
        assert "@@ raw_input @@" in payload["diff_chunk"]
        assert "@@ single @@" not in payload["diff_chunk"]
        return {
            "candidates": [
                {
                    "category": "input_tampering",
                    "where": "unknown:L1",
                    "rationale_short": "test",
                    "evidence_lines": [1],
                }
            ]
        }

    stub_run_json_agent.set_response("secure_diff_candidate_generator", _response)
    res = run_secure_diff_review(
        user_id=1,
        org_id=1,
        project_id=2,
        diff="request.json()['amount']",
        context_id=None,
    )
    assert len(stub_run_json_agent.calls) == 1
    assert res["findings"][0]["where"] == "unknown:L1"


def test_diff_review_chunking_stops_at_next_file_header(stub_run_json_agent, tmp_workspace):
    observed_chunks: list[str] = []

    def _response():
        payload = json.loads(stub_run_json_agent.calls[-1]["user_message"])
        observed_chunks.append(payload["diff_chunk"])
        return {"candidates": []}

    stub_run_json_agent.set_responses("secure_diff_candidate_generator", [_response, _response])
    diff = (
        "diff --git a/src/a.js b/src/a.js\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/src/a.js\n"
        "@@ -0,0 +1,2 @@\n"
        "+const a = 1;\n"
        "+module.exports = a;\n"
        "diff --git a/src/b.js b/src/b.js\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/src/b.js\n"
        "@@ -0,0 +1,2 @@\n"
        "+const b = 2;\n"
        "+module.exports = b;\n"
    )

    run_secure_diff_review(
        user_id=1,
        org_id=1,
        project_id=2,
        diff=diff,
        context_id=None,
    )

    assert len(observed_chunks) == 2
    assert "diff --git a/src/b.js b/src/b.js" not in observed_chunks[0]
    assert "+++ src/a.js" in observed_chunks[0]
    assert "+++ src/b.js" in observed_chunks[1]
