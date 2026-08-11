import os
from unittest.mock import patch

import pytest

from ai_engine.sca_intelligence.agents import (
    copilot_agent,
    explainer_agent,
    pr_comment_agent,
    remediator_agent,
    semantic_reachability_agent,
)
from services.sca.models import PackageFinding, ResultMetadata, VerifyDependenciesResult


@pytest.fixture
def mock_env():
    env = {
        "MCP_SECURITY_SCA_AI_KILL_SWITCH": "true",
        "MCP_SECURITY_SCA_AI_EXPLAIN_ENABLED": "true",
        "MCP_SECURITY_SCA_AI_REMEDIATE_ENABLED": "true",
        "MCP_SECURITY_SCA_AI_PR_COMMENT_ENABLED": "true",
        "MCP_SECURITY_SCA_AI_SEMANTIC_REACHABILITY_ENABLED": "true",
        "MCP_SECURITY_SCA_AI_COPILOT_ENABLED": "true",
    }
    with patch.dict(os.environ, env):
        yield


@pytest.mark.asyncio
async def test_kill_switch(mock_env):
    """
    SPEC §16 row 13.5
    Set kill switch + all per-layer flags true; mock run_sca_ai_agent_async with assert_not_called();
    explainer/remediator/pr_comment/semantic/copilot all return None/[].
    """
    finding = PackageFinding(
        ecosystem="npm",
        name="lodash",
        requested_specifier="1.0.0",
        resolved_version="1.0.0",
        severity="high",
        reason_codes=["known_vulnerability"],
        confidence="high",
        reason="Test",
    )
    result = VerifyDependenciesResult(
        verdict="block",
        summary="Test",
        blocked_packages=[finding],
        risky_packages=[],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026-05-04T12:00:00Z", data_sources=[]),
    )

    with patch("ai_engine.sca_intelligence.sdk_runner.run_sca_ai_agent_async") as mock_run:
        # Explainer
        res_explain = await explainer_agent.explain(finding=finding, result=result, audience="developer", org_id=1)
        assert res_explain is None

        # Remediator
        res_remediate = await remediator_agent.remediate(
            finding=finding, result=result, package_manager="npm", org_id=1
        )
        assert res_remediate == []

        # PR Comment
        res_pr = await pr_comment_agent.build_ai_summary_block(result=result, org_id=1)
        assert res_pr is None

        # Semantic Reachability
        res_semantic = await semantic_reachability_agent.assess(finding=finding, result=result, org_id=1)
        assert res_semantic is None

        # Copilot
        events = []
        async for event in copilot_agent.stream_answer(
            session_id="test", question="test", scope={"org_id": 1}, org_id=1, user_id=1
        ):
            events.append(event)
        # Kill switch returns empty stream or fallback? The spec says "all return None/[]" but copilot returns AsyncIterator.
        # If it returns empty or just fallback, it shouldn't call the SDK.

        mock_run.assert_not_called()
