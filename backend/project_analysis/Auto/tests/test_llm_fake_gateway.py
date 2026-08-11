"""Tests for FakeLLMGateway — deterministic, offline, no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from project_analysis.Auto.llm.contracts import LLMFixRequest, LLMRepairRequest, LLMUsage
from project_analysis.Auto.llm.fake_gateway import (
    FakeLLMGateway,
    empty_response,
    error_response,
    malformed_json_response,
    multi_patch_response,
    patch_response,
    timeout_response,
)

_SIMPLE_PATCH = "--- a/target.py\n+++ b/target.py\n@@ -1,3 +1,3 @@\n x = 1\n-old_line\n+new_line\n y = 2\n"


def _make_request() -> LLMFixRequest:
    return LLMFixRequest(
        finding={"id": "f1", "title": "Test", "archetype": "test"},
        source_path=Path("target.py"),
        source_code="x = 1\nold_line\ny = 2\n",
        language="python",
    )


def _make_repair_request(candidate=None) -> LLMRepairRequest:
    from project_analysis.Auto.llm.contracts import LLMFixCandidate

    req = _make_request()
    if candidate is None:
        from project_analysis.Auto.llm.contracts import LLMFixCandidate

        candidate = LLMFixCandidate(
            candidate_id="c1",
            patch_unified_diff=_SIMPLE_PATCH,
            explanation="fix",
            files_touched=["target.py"],
            risk_notes=[],
            assumptions=[],
            confidence=0.7,
            model="fake",
            prompt_version="v1",
        )
    return LLMRepairRequest(
        original_request=req,
        failed_candidate=candidate,
        validator_feedback={"syntax": "fail"},
        repair_round=1,
    )


# ---------------------------------------------------------------------------
# Basic scripted responses
# ---------------------------------------------------------------------------


def test_fake_gateway_returns_scripted_patch():
    gw = FakeLLMGateway(scripted_responses=[patch_response(_SIMPLE_PATCH)])
    req = _make_request()
    resp = gw.generate_fix(req, prompt="test")
    assert len(resp.candidates) == 1
    assert resp.candidates[0].patch_unified_diff == _SIMPLE_PATCH
    assert resp.model == "fake-model"


def test_fake_gateway_returns_empty_response():
    gw = FakeLLMGateway(scripted_responses=[empty_response()])
    resp = gw.generate_fix(_make_request(), prompt="test")
    assert resp.candidates == []


def test_fake_gateway_simulates_malformed_json():
    gw = FakeLLMGateway(scripted_responses=[malformed_json_response()])
    resp = gw.generate_fix(_make_request(), prompt="test")
    assert resp.candidates == []


def test_fake_gateway_simulates_timeout():
    gw = FakeLLMGateway(scripted_responses=[timeout_response()])
    with pytest.raises(TimeoutError):
        gw.generate_fix(_make_request(), prompt="test")


def test_fake_gateway_simulates_error():
    gw = FakeLLMGateway(scripted_responses=[error_response("Provider down")])
    with pytest.raises(Exception, match="Provider down"):
        gw.generate_fix(_make_request(), prompt="test")


def test_fake_gateway_multi_patch_response():
    patches = [_SIMPLE_PATCH, _SIMPLE_PATCH.replace("new_line", "alt_line")]
    gw = FakeLLMGateway(scripted_responses=[multi_patch_response(patches)])
    resp = gw.generate_fix(_make_request(), prompt="test")
    assert len(resp.candidates) == 2


# ---------------------------------------------------------------------------
# Usage is deterministic
# ---------------------------------------------------------------------------


def test_fake_gateway_usage_is_deterministic():
    usage = LLMUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
    from project_analysis.Auto.llm.fake_gateway import ScriptedResponse

    scripted = ScriptedResponse(
        candidates=[{"patch_unified_diff": _SIMPLE_PATCH, "explanation": "x", "confidence": 0.8}],
        usage=usage,
    )
    gw = FakeLLMGateway(scripted_responses=[scripted])
    resp = gw.generate_fix(_make_request(), prompt="test")
    assert resp.usage.prompt_tokens == 100
    assert resp.usage.total_tokens == 150


# ---------------------------------------------------------------------------
# Repair call tracking
# ---------------------------------------------------------------------------


def test_fake_gateway_tracks_generate_calls():
    gw = FakeLLMGateway(scripted_responses=[empty_response(), empty_response()])
    req = _make_request()
    gw.generate_fix(req, prompt="a")
    gw.generate_fix(req, prompt="b")
    assert gw.generate_call_count == 2


def test_fake_gateway_tracks_repair_calls():
    gw = FakeLLMGateway(scripted_responses=[empty_response()])
    gw.repair_fix(_make_repair_request(), prompt="test")
    assert gw.repair_call_count == 1


def test_fake_gateway_call_count_cumulative():
    gw = FakeLLMGateway(scripted_responses=[empty_response(), empty_response()])
    gw.generate_fix(_make_request(), prompt="a")
    gw.repair_fix(_make_repair_request(), prompt="b")
    assert gw.call_count == 2


# ---------------------------------------------------------------------------
# Default response when queue empty
# ---------------------------------------------------------------------------


def test_fake_gateway_default_empty_when_no_patch():
    gw = FakeLLMGateway()
    resp = gw.generate_fix(_make_request(), prompt="test")
    assert resp.candidates == []


def test_fake_gateway_default_patch():
    gw = FakeLLMGateway(default_patch=_SIMPLE_PATCH)
    resp = gw.generate_fix(_make_request(), prompt="test")
    assert len(resp.candidates) == 1


# ---------------------------------------------------------------------------
# health()
# ---------------------------------------------------------------------------


def test_fake_gateway_health():
    gw = FakeLLMGateway()
    h = gw.health()
    assert h["provider"] == "fake"
    assert h["status"] == "ok"


# ---------------------------------------------------------------------------
# Protocol check
# ---------------------------------------------------------------------------


def test_fake_gateway_satisfies_protocol():
    from project_analysis.Auto.llm.gateway import LLMGateway

    gw = FakeLLMGateway()
    assert isinstance(gw, LLMGateway)
