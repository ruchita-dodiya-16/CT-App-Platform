"""Tests for :func:`services.mcp_security.graph_review_service.run_secure_graph_review`.

The LLM is stubbed via the ``stub_run_json_agent`` fixture; the deterministic
stages (indexing, detection, triage, suppression, PERIL scoring, dedup,
ordering) are exercised end-to-end.
"""

from __future__ import annotations

import uuid

import pytest

from services.mcp_security.decision_store import DecisionRecord, append
from services.mcp_security.errors import GraphReviewInputTooLargeError
from services.mcp_security.graph_review_service import run_secure_graph_review


@pytest.fixture(autouse=True)
def _clean_users_table():
    """Override the root DB-dependent autouse fixture.

    These tests exercise pure service logic with filesystem isolation via
    ``tmp_workspace``; they do not need the shared Postgres schema that the
    root-level ``_clean_users_table`` autouse fixture relies on.
    """
    yield


# ──────────────────────────────────────────────────────────────────────
# fixture content shared by multiple tests
# ──────────────────────────────────────────────────────────────────────

_SQLI_MAIN_PY = """\
from fastapi import FastAPI
from .db import query_user_unsafe
app = FastAPI()


@app.get("/users/{user_id}")
def read_user(user_id: str):
    return query_user_unsafe(user_id)
"""

_SQLI_DB_PY = """\
import sqlite3
conn = sqlite3.connect(":memory:")


def query_user_unsafe(user_id: str):
    return conn.execute(f"SELECT * FROM u WHERE id={user_id}").fetchall()
"""

_SQLI_FILES = [
    {"path": "app/__init__.py", "content": ""},
    {"path": "app/main.py", "content": _SQLI_MAIN_PY},
    {"path": "app/db.py", "content": _SQLI_DB_PY},
]


def _run(**overrides) -> dict:
    """Run the service with sensible defaults for unit-test scope."""
    kwargs = dict(
        user_id=1,
        org_id=1,
        project_id=2,
        files=_SQLI_FILES,
        context_id=None,
        llm_enabled=False,
    )
    kwargs.update(overrides)
    return run_secure_graph_review(**kwargs)


# ──────────────────────────────────────────────────────────────────────
# happy path
# ──────────────────────────────────────────────────────────────────────


def test_sqli_returns_block_with_cross_file_finding(stub_run_json_agent, tmp_workspace):
    res = _run()
    assert res["verdict"] == "block"
    assert len(res["findings"]) >= 1

    categories = {f["category"] for f in res["findings"]}
    assert "broken_object_auth" in categories or "input_tampering" in categories

    # Every finding is anchored to source code with a readable trace.
    for f in res["findings"]:
        assert f["where"].count(":") == 1
        assert "-" in f["where"].split(":", 1)[1]
        assert f["peril"]["total"] >= 1
        assert f["trace"]
        assert f["missing_control"]
        assert f["verdict"] == "uncertain"  # LLM disabled → deterministic fallback
        assert f["llm_used"] is False
        assert f["llm_error"] is None

    assert res["suggested_revision"]
    assert res["stats"]["detected"] >= len(res["findings"])
    assert res["stats"]["files_indexed"] == 3
    assert res["stats"]["llm_calls"] == 0


def test_findings_sorted_by_peril_descending(stub_run_json_agent, tmp_workspace):
    res = _run()
    totals = [f["peril"]["total"] for f in res["findings"]]
    assert totals == sorted(totals, reverse=True)


def test_duplicates_collapsed_by_rule_and_location(stub_run_json_agent, tmp_workspace):
    res = _run()
    seen = set()
    for f in res["findings"]:
        key = (f["rule_id"], f["where"])
        assert key not in seen, f"duplicate finding survived dedup: {key}"
        seen.add(key)


# ──────────────────────────────────────────────────────────────────────
# LLM verification paths
# ──────────────────────────────────────────────────────────────────────


def test_llm_false_positive_drops_finding(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_graph_verifier",
        {
            "verdict": "false_positive",
            "confidence": 0.92,
            "reasoning": "handler validates the input against an allowlist before use.",
            "suggested_fix": "",
            "evidence_nodes": [],
            "missing_context": [],
        },
    )
    res = _run(llm_enabled=True, max_llm_calls=50)
    # All findings the LLM saw should have been filtered out.
    llm_touched = [f for f in res["findings"] if f["llm_used"]]
    assert len(llm_touched) == 0
    # LLM was actually called at least once.
    assert res["stats"]["llm_calls"] >= 1


def test_llm_true_positive_populates_verdict_fields(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_graph_verifier",
        {
            "verdict": "true_positive",
            "confidence": 0.87,
            "reasoning": "user_id flows from path parameter into an f-string SQL query with no validation.",
            "suggested_fix": "Use parameterised queries — conn.execute('SELECT * FROM u WHERE id = ?', (user_id,))",
            "evidence_nodes": ["function:read_user", "function:query_user_unsafe"],
            "missing_context": [],
        },
    )
    res = _run(llm_enabled=True, max_llm_calls=50)
    confirmed = [f for f in res["findings"] if f["llm_used"]]
    assert len(confirmed) >= 1
    first = confirmed[0]
    assert first["verdict"] == "true_positive"
    assert first["confidence"] == pytest.approx(0.87)
    assert "parameterised" in first["suggested_fix"]
    assert "function:read_user" in first["evidence_nodes"]


def test_llm_failure_falls_back_to_deterministic(stub_run_json_agent, tmp_workspace):
    stub_run_json_agent.set_response(
        "secure_graph_verifier",
        RuntimeError("Anthropic timeout"),
    )
    res = _run(llm_enabled=True, max_llm_calls=50)
    assert res["stats"]["llm_calls"] >= 1
    # Every finding still present; verdict is "uncertain" + error captured.
    assert res["findings"]
    for f in res["findings"]:
        assert f["verdict"] == "uncertain"
        assert f["llm_used"] is False
        assert f["llm_error"] == "RuntimeError"


def test_llm_call_cap_respected(stub_run_json_agent, tmp_workspace):
    # Many findings exist — cap LLM calls at 1 and assert only one of them
    # carries an LLM verdict; the rest fall through deterministically.
    stub_run_json_agent.set_response(
        "secure_graph_verifier",
        {
            "verdict": "uncertain",
            "confidence": 0.4,
            "reasoning": "not enough evidence in slice.",
            "suggested_fix": "",
            "evidence_nodes": [],
            "missing_context": ["caller context for read_user"],
        },
    )
    res = _run(llm_enabled=True, max_llm_calls=1)
    assert res["stats"]["llm_calls"] == 1
    llm_used_count = sum(1 for f in res["findings"] if f["llm_used"])
    assert llm_used_count == 1
    # The rest (if any) are deterministic fallbacks.
    for f in res["findings"]:
        if not f["llm_used"]:
            assert f["verdict"] == "uncertain"


# ──────────────────────────────────────────────────────────────────────
# input validation
# ──────────────────────────────────────────────────────────────────────


def test_too_many_files_raises(stub_run_json_agent, tmp_workspace):
    files = [{"path": f"app/mod_{i}.py", "content": f"x = {i}\n"} for i in range(65)]
    with pytest.raises(GraphReviewInputTooLargeError) as excinfo:
        run_secure_graph_review(
            user_id=1,
            org_id=1,
            project_id=2,
            files=files,
            context_id=None,
            llm_enabled=False,
        )
    assert excinfo.value.details["reason"] == "too_many_files"


def test_single_file_too_large_raises(stub_run_json_agent, tmp_workspace):
    files = [{"path": "app/big.py", "content": "x = 0\n" + ("a" * (17 * 1024))}]
    with pytest.raises(GraphReviewInputTooLargeError) as excinfo:
        run_secure_graph_review(
            user_id=1,
            org_id=1,
            project_id=2,
            files=files,
            context_id=None,
            llm_enabled=False,
        )
    assert excinfo.value.details["reason"] == "file_too_large"


def test_empty_file_list_returns_ok(stub_run_json_agent, tmp_workspace):
    res = run_secure_graph_review(
        user_id=1,
        org_id=1,
        project_id=2,
        files=[],
        context_id=None,
        llm_enabled=False,
    )
    assert res["verdict"] == "ok"
    assert res["reason"] == "no_supported_files"
    assert res["findings"] == []
    assert res["stats"]["llm_calls"] == 0


def test_unsupported_files_only_returns_ok(stub_run_json_agent, tmp_workspace):
    res = run_secure_graph_review(
        user_id=1,
        org_id=1,
        project_id=2,
        files=[{"path": "README.md", "content": "# hi"}],
        context_id=None,
        llm_enabled=False,
    )
    assert res["verdict"] == "ok"
    # Either no_supported_files (VirtualRepo filtered it out) or zero findings.
    assert res["findings"] == []


# ──────────────────────────────────────────────────────────────────────
# decision suppression
# ──────────────────────────────────────────────────────────────────────


def test_accepted_risk_decision_suppresses_matching_finding(
    stub_run_json_agent,
    tmp_workspace,
):
    """A previously accepted decision for a category+location must drop matching hits."""
    baseline = _run()
    assert baseline["findings"], "baseline must surface at least one finding"
    victim = baseline["findings"][0]

    rec = DecisionRecord(
        record_id=str(uuid.uuid4()),
        decision="false_positive",
        category=victim["category"],
        where=victim["where"],
        justification="verified safe during graph review test",
        peril={"P": 0, "E": 0, "R": 0, "I": 0, "L": 0, "total": 0},
        created_at="2026-04-20T12:00:00Z",
        created_by_user_id=1,
        project_id=2,
    )
    append(rec, org_id=1, project_id=2, zero_config=False)

    after = _run()
    surviving = [f for f in after["findings"] if f["category"] == victim["category"] and f["where"] == victim["where"]]
    assert surviving == [], "recorded false_positive decision must suppress matching finding"
