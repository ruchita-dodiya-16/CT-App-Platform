import pytest

from services.sca.models import PackageFinding, ResultMetadata, SaferVersion, VerifyDependenciesResult
from services.sca.pr_comments import build_sca_inline_comments, build_sca_summary_comment, should_send_sca_slack_alert


def test_lockfile_only_finding_routes_to_summary_not_inline():
    # TC-EDGE-08
    finding = PackageFinding(
        ecosystem="npm",
        name="lodash",
        requested_specifier="1.0.0",
        resolved_version="1.0.0",
        severity="critical",
        reason_codes=["known_vulnerability"],
        reason="test",
        source_file="package-lock.json",
    )
    result = VerifyDependenciesResult(
        verdict="block",
        summary="test",
        blocked_packages=[finding],
        risky_packages=[],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )

    inlines = build_sca_inline_comments(result=result, changed_files=["package-lock.json"], commentable_lines={})
    assert len(inlines) == 0

    summary = build_sca_summary_comment(result=result, lockfile_only=True)
    assert summary is not None
    assert "lodash" in summary


def test_inline_comment_appends_recommended_fix_without_duplication():
    finding = PackageFinding(
        ecosystem="npm",
        name="lodash",
        requested_specifier="4.17.21",
        resolved_version="4.17.21",
        severity="critical",
        reason_codes=["known_vulnerability"],
        reason="Known exploitable vulnerability in lodash.",
        source_file="package.json",
    )
    result = VerifyDependenciesResult(
        verdict="block",
        summary="test",
        blocked_packages=[finding],
        risky_packages=[],
        safer_versions=[
            SaferVersion(
                ecosystem="npm",
                name="lodash",
                current_specifier="4.17.21",
                recommended_specifier="4.17.22",
                reason="First non-vulnerable release.",
            )
        ],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )

    inlines = build_sca_inline_comments(
        result=result,
        changed_files=["package.json"],
        commentable_lines={"package.json": {7}},
    )

    assert len(inlines) == 1
    assert inlines[0]["body"].count("Known exploitable vulnerability in lodash.") == 1
    assert "Recommended fix: upgrade to 4.17.22." in inlines[0]["body"]


def test_redis_setnx_dedupe_blocks_second_slack_send(mock_redis):
    # TC-EDGE-07
    result = VerifyDependenciesResult(
        verdict="block",
        summary="test",
        blocked_packages=[
            PackageFinding(
                ecosystem="npm", name="lodash", severity="critical", reason_codes=["known_vulnerability"], reason="test"
            )
        ],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )

    alerts1 = should_send_sca_slack_alert(
        result=result, redis_client=mock_redis, repo_full_name="o/r", pr_number=1, head_sha="abc"
    )
    assert len(alerts1) == 1

    # second call should hit the cache and return empty list
    alerts2 = should_send_sca_slack_alert(
        result=result, redis_client=mock_redis, repo_full_name="o/r", pr_number=1, head_sha="abc"
    )
    assert len(alerts2) == 0


def test_non_critical_block_does_not_send_slack(mock_redis):
    # TC-PR-07
    result = VerifyDependenciesResult(
        verdict="block",
        summary="test",
        blocked_packages=[
            PackageFinding(
                ecosystem="npm", name="lodash", severity="medium", reason_codes=["org_policy_blocked"], reason="test"
            )
        ],
        metadata=ResultMetadata(checked_at="2026", data_sources=[]),
    )
    alerts = should_send_sca_slack_alert(
        result=result, redis_client=mock_redis, repo_full_name="o/r", pr_number=1, head_sha="abc"
    )
    assert len(alerts) == 0
