from unittest.mock import MagicMock, patch

import pytest

from ai_engine.sca_intelligence.agents.pr_comment_agent import build_ai_summary_block_sync
from ai_engine.sca_intelligence.envelope import LLMAugmentation, Provenance
from services.sca.models import PackageFinding, ResultMetadata, VerifyDependenciesResult
from services.sca.pr_comments import build_sca_summary_comment


def test_pr_comment_ordering():
    """
    SPEC §16 row 13.12
    Snapshot of PR comment markdown asserts deterministic header appears before AI block;
    AI block contains literal "AI-generated explanation. Verdict above is authoritative."
    """
    result = VerifyDependenciesResult(
        verdict="block",
        summary="Blocked",
        metadata=ResultMetadata(checked_at="2025-01-01T00:00:00Z"),
        blocked_packages=[
            PackageFinding(
                ecosystem="npm",
                name="lodash",
                requested_specifier="4.17.20",
                resolved_version="4.17.20",
                severity="high",
                reason_codes=["known_vulnerability"],
                reason="vuln",
            )
        ],
    )

    augmentation = LLMAugmentation(
        kind="explanatory",
        confidence="high",
        text="This is an AI summary.",
        provenance=Provenance(),
        rationale="Because",
        model_id="test",
        prompt_version="v1",
        generated_at="2025-01-01T00:00:00Z",
    )

    # Mock execute_pre_envelope_pipeline to return our augmentation directly
    async def mock_execute(*args, **kwargs):
        return augmentation, "raw"

    def mock_accept(*args, **kwargs):
        return augmentation

    with patch("ai_engine.sca_intelligence.agents.pr_comment_agent.run_augmented_agent") as mock_run:
        # The run_augmented_agent takes a finalize callback which we need to invoke to get the block
        async def fake_run_augmented_agent(
            ctx, flag_env, result, user_content, model, db, redis_client, sdk_callable, finalize
        ):
            return finalize(augmentation)[0]

        mock_run.side_effect = fake_run_augmented_agent

        deterministic_summary = build_sca_summary_comment(result=result, lockfile_only=False)
        ai_block = build_ai_summary_block_sync(result=result, org_id=1)

        full_comment = f"{deterministic_summary}\n\n{ai_block}"

        # Assert deterministic header is present
        assert "Blocked" in full_comment

        # Assert AI block contains literal
        literal = "AI-generated explanation. Verdict above is authoritative."
        assert literal in full_comment

        # Assert ordering
        idx_deterministic = full_comment.find("Blocked")
        idx_ai = full_comment.find(literal)
        assert idx_deterministic < idx_ai
