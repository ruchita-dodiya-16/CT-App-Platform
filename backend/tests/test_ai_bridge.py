"""Tests for AI engine bridge service."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

pytest.importorskip("services.ai_bridge", reason="services.ai_bridge module not present in this build")

import asyncio
from unittest.mock import patch

from services.ai_bridge import AIBridge, AIRequest


def _make_request(**overrides):
    defaults = dict(
        action="governance_check",
        org_id=1,
        payload={"code": "print('hello')"},
        policies=[{"id": "p1", "rule": "no-eval"}],
        context={"repo": "acme/app"},
        timeout_seconds=5,
    )
    defaults.update(overrides)
    return AIRequest(**defaults)


class TestAnalyzeGovernance:
    @pytest.mark.asyncio
    async def test_success(self):
        fake_result = {
            "verdict": "pass",
            "guidance": "Code looks clean.",
            "violations": [],
        }

        def fake_analyze(**kw):
            return fake_result

        fake_mod = type(sys)("ai_engine.phase2.orchestrators.pre_generation")
        fake_mod.analyze = fake_analyze
        with patch.dict(
            "sys.modules",
            {
                "ai_engine": type(sys)("ai_engine"),
                "ai_engine.phase2": type(sys)("ai_engine.phase2"),
                "ai_engine.phase2.orchestrators": type(sys)("ai_engine.phase2.orchestrators"),
                "ai_engine.phase2.orchestrators.pre_generation": fake_mod,
            },
        ):
            resp = await AIBridge.analyze_governance(
                _make_request(),
            )
            assert resp.success is True
            assert resp.verdict == "pass"
            assert resp.violations == []

    @pytest.mark.asyncio
    async def test_timeout(self):
        def slow_analyze(**kw):
            import time

            time.sleep(10)

        fake_mod = type(sys)("ai_engine.phase2.orchestrators.pre_generation")
        fake_mod.analyze = slow_analyze
        with patch.dict(
            "sys.modules",
            {
                "ai_engine": type(sys)("ai_engine"),
                "ai_engine.phase2": type(sys)("ai_engine.phase2"),
                "ai_engine.phase2.orchestrators": type(sys)("ai_engine.phase2.orchestrators"),
                "ai_engine.phase2.orchestrators.pre_generation": fake_mod,
            },
        ):
            resp = await AIBridge.analyze_governance(
                _make_request(timeout_seconds=0.01),
            )
            assert resp.success is False
            assert "timed out" in resp.error

    @pytest.mark.asyncio
    async def test_import_error(self):
        with patch.dict(
            "sys.modules",
            {
                "ai_engine": None,
                "ai_engine.phase2": None,
            },
        ):
            req = _make_request()
            resp = await AIBridge.analyze_governance(req)
            assert resp.success is False or resp.error is not None


class TestRunAgent:
    @pytest.mark.asyncio
    async def test_success(self):
        fake_result = {
            "verdict": "warn",
            "guidance": "Review needed",
            "violations": [{"rule": "no-eval", "line": 10}],
        }
        with patch(
            "asyncio.wait_for",
            return_value=fake_result,
        ):
            resp = await AIBridge.run_agent(
                "pre_generation",
                _make_request(),
            )
            assert resp.success is True
            assert resp.verdict == "warn"
            assert len(resp.violations) == 1

    @pytest.mark.asyncio
    async def test_unknown_agent_type(self):
        resp = await AIBridge.run_agent(
            "unknown_agent",
            _make_request(),
        )
        assert resp.success is False
        assert "Unknown agent type" in resp.error

    @pytest.mark.asyncio
    async def test_timeout(self):
        with patch("asyncio.get_event_loop") as mock_loop:
            run_in = mock_loop.return_value.run_in_executor
            run_in.return_value = asyncio.Future()
            with patch(
                "asyncio.wait_for",
                side_effect=asyncio.TimeoutError,
            ):
                resp = await AIBridge.run_agent(
                    "pre_generation",
                    _make_request(),
                )
                assert resp.success is False
                assert "timed out" in resp.error
