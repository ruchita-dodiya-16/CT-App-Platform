import os
from unittest.mock import patch

import pytest

from ai_engine.sca_intelligence import agents as agents_init
from ai_engine.sca_intelligence.agents import explainer_agent


@pytest.mark.asyncio
async def test_feature_flags_default_off():
    """
    SPEC §16 row 13.6
    With no env set, _layer_enabled(...) returns False for all five layers;
    run_sca_ai_agent_async is not called.
    """
    # Ensure no env vars are set
    env_vars = [
        "MCP_SECURITY_SCA_AI_KILL_SWITCH",
        "MCP_SECURITY_SCA_AI_EXPLAIN_ENABLED",
        "MCP_SECURITY_SCA_AI_REMEDIATE_ENABLED",
        "MCP_SECURITY_SCA_AI_PR_COMMENT_ENABLED",
        "MCP_SECURITY_SCA_AI_SEMANTIC_REACHABILITY_ENABLED",
        "MCP_SECURITY_SCA_AI_COPILOT_ENABLED",
    ]
    with patch.dict(os.environ, {}, clear=True):
        for flag in env_vars[1:]:
            assert not agents_init._layer_enabled(flag), f"{flag} should default to False"

        with patch("ai_engine.sca_intelligence.agents.explainer_agent.run_sca_ai_agent_async") as mock_run:
            # Try calling an agent
            from services.sca.models import PackageFinding, ResultMetadata, VerifyDependenciesResult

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
            res = await explainer_agent.explain(finding=finding, result=result, audience="developer", org_id=1)
            assert res is None
            mock_run.assert_not_called()
