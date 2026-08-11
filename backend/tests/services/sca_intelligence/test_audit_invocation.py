import os
from unittest.mock import MagicMock, patch

import pytest

from ai_engine.sca_intelligence.agents import explainer_agent
from services.sca.models import PackageFinding, ResultMetadata, VerifyDependenciesResult


@pytest.mark.asyncio
async def test_audit_invocation():
    """
    SPEC §16 row 13.8
    Successful explainer call writes exactly one sca_ai_invocations row with all required columns populated.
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

    valid_envelope_json = (
        '{"kind":"explanatory","confidence":"high","text":"Test text",'
        '"provenance":{"deterministic_signals_used":[],"packages_referenced":[],'
        '"advisories_referenced":[],"reasoning_inputs":[]},'
        '"rationale":"Test rationale","model_id":"test-model","prompt_version":"explainer-v1",'
        '"cache_hit":false,"generated_at":"2026-05-04T12:00:00Z","redaction_applied":false}'
    )

    mock_db = MagicMock()
    captured_calls: list[dict] = []

    async def fake_runner(**kwargs):
        return valid_envelope_json

    def fake_record_invocation(db, **kwargs):
        captured_calls.append(kwargs)
        return 1

    with (
        patch.dict(os.environ, {"MCP_SECURITY_SCA_AI_EXPLAIN_ENABLED": "true"}, clear=False),
        patch(
            "ai_engine.sca_intelligence.agents.explainer_agent.run_sca_ai_agent_async",
            side_effect=fake_runner,
        ),
        patch(
            "ai_engine.sca_intelligence.agents.record_invocation",
            side_effect=fake_record_invocation,
        ),
    ):
        await explainer_agent.explain(
            finding=finding,
            result=result,
            audience="developer",
            org_id=1,
            db=mock_db,
            redis_client=None,
        )

    assert len(captured_calls) == 1, "Successful explainer call must write exactly one audit row"
    row = captured_calls[0]
    required_columns = {
        "org_id",
        "run_id",
        "agent",
        "prompt_version",
        "model_id",
        "input_hash",
        "output_hash",
        "provenance",
        "cost_tokens",
        "latency_ms",
        "redaction_applied",
        "outcome",
    }
    missing = required_columns - row.keys()
    assert not missing, f"audit row missing required columns: {missing}"
    assert row["org_id"] == 1
    assert row["agent"] == "explainer"
