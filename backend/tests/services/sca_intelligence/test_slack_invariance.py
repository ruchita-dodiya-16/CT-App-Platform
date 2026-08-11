import os
from unittest.mock import MagicMock, patch

import pytest

from services.sca.models import PackageFinding, ResultMetadata, VerifyDependenciesResult
from services.sca.pr_comments import should_send_sca_slack_alert


def test_slack_invariance():
    """
    SPEC §16 row 13.13
    should_send_sca_slack_alert output unchanged in shape and fields when AI flags toggled.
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
                severity="critical",
                reason_codes=["known_vulnerability"],
                reason="vuln",
            )
        ],
    )

    mock_redis = MagicMock()
    mock_redis.set.return_value = True

    # With AI flags OFF
    with patch.dict(os.environ, {"MCP_SECURITY_SCA_AI_PR_COMMENT_ENABLED": "false"}):
        alerts_off = should_send_sca_slack_alert(
            result=result, redis_client=mock_redis, repo_full_name="org/repo", pr_number=1, head_sha="sha"
        )
        assert len(alerts_off) == 1
        dict_off = alerts_off[0].__dict__

    # With AI flags ON
    with patch.dict(os.environ, {"MCP_SECURITY_SCA_AI_PR_COMMENT_ENABLED": "true"}):
        alerts_on = should_send_sca_slack_alert(
            result=result, redis_client=mock_redis, repo_full_name="org/repo", pr_number=1, head_sha="sha"
        )
        assert len(alerts_on) == 1
        dict_on = alerts_on[0].__dict__

    # Output shape and field set must be unchanged
    assert dict_off.keys() == dict_on.keys()
    assert dict_off == dict_on
