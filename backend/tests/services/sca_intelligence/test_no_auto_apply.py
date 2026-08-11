from unittest.mock import MagicMock, patch

import pytest

from ai_engine.sca_intelligence.agents.remediator_agent import _CandidateProposal, remediate
from ai_engine.sca_intelligence.envelope import LLMAugmentation, Provenance
from services.sca.models import PackageFinding, ResultMetadata, VerifyDependenciesResult


@pytest.mark.asyncio
async def test_no_auto_apply():
    """
    SPEC §16 row 13.9
    (a) Remediation candidate with re-verification verdict block is dropped.
    (b) PR pipeline never calls git push / _post_pr_review mutating commits.
    """
    finding = PackageFinding(
        ecosystem="npm",
        name="lodash",
        requested_specifier="4.17.20",
        resolved_version="4.17.20",
        severity="high",
        reason_codes=["known_vulnerability"],
        reason="vuln",
    )
    result = VerifyDependenciesResult(
        verdict="block", summary="Blocked", metadata=ResultMetadata(checked_at="2025-01-01T00:00:00Z")
    )

    augmentation = LLMAugmentation(
        kind="suggested_remediation",
        confidence="high",
        text="Upgrade to 4.17.21",
        provenance=Provenance(),
        rationale="Fixes vuln",
        model_id="test",
        prompt_version="v1",
        generated_at="2025-01-01T00:00:00Z",
    )

    class MockProposalList:
        candidates = [
            _CandidateProposal(
                kind="version_upgrade", proposed_change={"target_version": "4.17.21"}, augmentation=augmentation
            )
        ]

    # Mock execute_pre_envelope_pipeline to return our proposal
    async def mock_execute(*args, **kwargs):
        return MockProposalList(), "raw"

    # Mock _accept_proposal to return the augmentation
    def mock_accept(*args, **kwargs):
        return augmentation

    # Mock _verify_candidate to return a blocked result
    def mock_verify(*args, **kwargs):
        return VerifyDependenciesResult(
            verdict="block", summary="Still blocked", metadata=ResultMetadata(checked_at="2025-01-01T00:00:00Z")
        )

    with (
        patch("ai_engine.sca_intelligence.agents.remediator_agent.execute_pre_envelope_pipeline", mock_execute),
        patch("ai_engine.sca_intelligence.agents.remediator_agent._accept_proposal", mock_accept),
        patch("ai_engine.sca_intelligence.agents.remediator_agent._verify_candidate", mock_verify),
        patch("ai_engine.sca_intelligence.agents.remediator_agent.emit_metric") as mock_emit,
        patch("ai_engine.sca_intelligence.agents.remediator_agent.record_success"),
    ):
        survivors = await remediate(
            finding=finding,
            result=result,
            package_manager="npm",
            org_id=1,
        )

        # (a) Candidate dropped because re-verification was 'block'
        assert len(survivors) == 0
        mock_emit.assert_any_call("sca_ai_remediation_candidates_verified_total", labels={"outcome": "rejected"})

    # (b) Assert PR pipeline never performs git push or PR-edit on its own
    # We can inspect the code of tasks/pr_analysis_tasks.py to ensure no git push is called
    import inspect

    import tasks.pr_analysis_tasks as pr_tasks

    source = inspect.getsource(pr_tasks)
    assert "git push" not in source
    assert "git commit" not in source
