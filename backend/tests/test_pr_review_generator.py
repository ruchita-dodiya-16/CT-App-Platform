"""Tests for the PR review generator (Phase 3 → inline review comments)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ai_engine"))


from phase3.reporting.pr_review_generator import (
    _finding_to_comment,
    _map_verdict,
    _parse_lines,
    generate_pr_review,
    normalize_diff_path,
)
from phase3.schemas.alerts import (
    ACTION_APPROVE,
    ACTION_ESCALATE,
    ACTION_REVIEW,
    REVIEW_APPROVE,
    REVIEW_COMMENT,
    REVIEW_REQUEST_CHANGES,
    PRReviewComment,
    PRReviewPayload,
    ReviewRecommendation,
)
from phase3.schemas.drift import DriftFinding, DriftResult, SeverityDelta
from phase3.schemas.pr_analysis import NormalizedPRAnalysis, PRFinding


def _make_pr_finding(
    title="SQL Injection",
    severity="high",
    pr_status="introduced",
    file="src/db.py",
    lines="10-15",
) -> PRFinding:
    return PRFinding(
        title=title,
        threat_description="User input passed directly to SQL query",
        categories=["injection"],
        archetype="sql_injection",
        severity=severity,
        confidence=0.9,
        locations=[{"repo": "org/repo", "file": file, "lines": lines, "role": "sink"}],
        evidence="raw query with f-string",
        attack={"entry": "HTTP param", "path": ["handler"], "sink": "db.execute"},
        exploit="Attacker can inject SQL via the search parameter",
        impact="Full database read/write access",
        fix="Use parameterized queries",
        pr_status=pr_status,
    )


def _make_drift_finding(title="SQL Injection", severity="high", pr_status="introduced") -> DriftFinding:
    return DriftFinding(
        title=title,
        severity=severity,
        pr_status=pr_status,
        threat_description="User input passed directly to SQL query",
        categories=["injection"],
        confidence=0.9,
        impact="Full database read/write access",
        fix="Use parameterized queries",
    )


def _make_recommendation(action=ACTION_REVIEW) -> ReviewRecommendation:
    return ReviewRecommendation(
        action=action,
        reasons=["1 high severity finding introduced"],
        summary="Human review recommended: 1 new threat(s), risk delta +4.",
    )


def _make_drift(
    added=None,
    mitigated=None,
    modified=None,
    net_risk_delta=4,
) -> DriftResult:
    return DriftResult(
        project_id=1,
        baseline_finding_count=5,
        pr_finding_count=6,
        added_findings=added or [],
        modified_findings=modified or [],
        mitigated_findings=mitigated or [],
        severity_delta=SeverityDelta(high=1),
        risk_score_before=10,
        risk_score_after=10 + net_risk_delta,
        net_risk_delta=net_risk_delta,
        risk_direction="increased" if net_risk_delta > 0 else "stable",
        computed_at="2026-04-08T00:00:00Z",
    )


def _make_pr_analysis(findings=None) -> NormalizedPRAnalysis:
    all_findings = findings or []
    introduced = [f for f in all_findings if f.pr_status == "introduced"]
    modified = [f for f in all_findings if f.pr_status == "modified"]
    mitigated = [f for f in all_findings if f.pr_status == "mitigated"]
    new_findings = [f for f in all_findings if f.pr_status in ("new", "")]
    return NormalizedPRAnalysis(
        project_id=1,
        generated_at="2026-04-08T00:00:00Z",
        repositories=[{"name": "org/repo", "commit": "abc123"}],
        findings=all_findings,
        introduced=introduced,
        modified=modified,
        mitigated=mitigated,
        new_findings=new_findings,
        total_findings=len(all_findings),
    )


# ─────────────────────────────────────────────────────────────
# _parse_lines
# ─────────────────────────────────────────────────────────────


class TestParseLines:
    def test_single_line(self):
        assert _parse_lines("42") == (42, None)

    def test_range(self):
        assert _parse_lines("10-25") == (25, 10)

    def test_same_start_end(self):
        assert _parse_lines("5-5") == (5, None)

    def test_invalid(self):
        assert _parse_lines("abc") == (None, None)

    def test_empty(self):
        assert _parse_lines("") == (None, None)


# ─────────────────────────────────────────────────────────────
# _map_verdict
# ─────────────────────────────────────────────────────────────


class TestMapVerdict:
    def test_approve(self):
        rec = _make_recommendation(ACTION_APPROVE)
        assert _map_verdict(rec) == REVIEW_APPROVE

    def test_escalate(self):
        rec = _make_recommendation(ACTION_ESCALATE)
        assert _map_verdict(rec) == REVIEW_REQUEST_CHANGES

    def test_review(self):
        rec = _make_recommendation(ACTION_REVIEW)
        assert _map_verdict(rec) == REVIEW_COMMENT


# ─────────────────────────────────────────────────────────────
# _finding_to_comment
# ─────────────────────────────────────────────────────────────


class TestFindingToComment:
    def test_creates_comment_from_finding(self):
        finding = _make_pr_finding(file="src/db.py", lines="10-15")
        loc = finding.locations[0]
        comment = _finding_to_comment(finding, loc)
        assert comment is not None
        assert comment.path == "src/db.py"
        assert comment.line == 15
        assert comment.start_line == 10
        assert "SQL Injection" in comment.body
        assert comment.severity == "high"

    def test_workspace_repo_and_codebase_prefix_stripped(self):
        """Agent emits '{org}_{repo}/codebase/path'. Both the repo segment AND
        the 'codebase/' workspace marker must be stripped so the path matches
        GitHub's diff (which is bare repo-relative). Leaving 'codebase/' in
        would cause every inline comment to 422, forcing a fallback to a
        PR-level body-only review — the bug reported in production."""
        finding = _make_pr_finding()
        loc = {
            "repo": "test-yash-ct/record-service",
            "file": "test-yash-ct_record-service/codebase/routes.py",
            "lines": "80-84",
            "role": "session restore endpoint",
        }
        comment = _finding_to_comment(finding, loc)
        assert comment is not None
        assert comment.path == "routes.py"
        assert comment.line == 84
        assert comment.start_line == 80

    def test_path_without_repo_prefix_unchanged(self):
        """Paths that don't start with the workspace prefix pass through as-is."""
        finding = _make_pr_finding()
        loc = {
            "repo": "org/repo",
            "file": "src/db.py",
            "lines": "10",
            "role": "sink",
        }
        comment = _finding_to_comment(finding, loc)
        assert comment is not None
        assert comment.path == "src/db.py"

    def test_missing_file_returns_none(self):
        finding = _make_pr_finding()
        loc = {"repo": "org/repo", "file": "", "lines": "10-15", "role": "sink"}
        assert _finding_to_comment(finding, loc) is None

    def test_missing_lines_returns_none(self):
        finding = _make_pr_finding()
        loc = {"repo": "org/repo", "file": "src/db.py", "lines": "", "role": "sink"}
        assert _finding_to_comment(finding, loc) is None


# ─────────────────────────────────────────────────────────────
# normalize_diff_path — central path normalization for all VCS plugins
# ─────────────────────────────────────────────────────────────


class TestNormalizeDiffPath:
    """Every agent-emitted path shape we know about must come out as a
    bare VCS-diff-relative path. If any of these regress, inline review
    comments will silently 422 against GitHub and be reported at PR level
    instead of the offending file/line."""

    def test_agent_contract_underscore_repo(self):
        # {org}_{repo}/codebase/<path> — the format dictated by
        # project_analysis.constants.FILE_PATH_INSTRUCTION
        assert (
            normalize_diff_path(
                "test-yash-ct_record-service/codebase/routes.py",
                "test-yash-ct/record-service",
            )
            == "routes.py"
        )

    def test_agent_contract_nested_path(self):
        assert (
            normalize_diff_path(
                "auth-service/codebase/src/routes/auth.js",
                "acme/auth-service",
            )
            == "src/routes/auth.js"
        )

    def test_org_slash_repo_slash_codebase(self):
        assert (
            normalize_diff_path(
                "acme/auth-service/codebase/src/app.py",
                "acme/auth-service",
            )
            == "src/app.py"
        )

    def test_user_codebase_workspace_layout(self):
        assert (
            normalize_diff_path(
                "user_codebase/acme/auth-service/codebase/src/app.py",
                "acme/auth-service",
            )
            == "src/app.py"
        )

    def test_leading_codebase_only(self):
        assert normalize_diff_path("codebase/routes.py", "") == "routes.py"

    def test_bare_repo_relative_path_unchanged(self):
        assert normalize_diff_path("src/db.py", "org/repo") == "src/db.py"

    def test_repo_prefix_without_codebase_marker(self):
        # Agent dropped the codebase/ marker — still strip the repo prefix.
        assert normalize_diff_path("org_repo/src/main.py", "org/repo") == "src/main.py"

    def test_leading_slash_and_whitespace_tolerated(self):
        assert normalize_diff_path("  /repo/codebase/src/app.py  ", "org/repo") == "src/app.py"

    def test_empty_path(self):
        assert normalize_diff_path("", "org/repo") == ""

    def test_repo_has_legit_codebase_subdir(self):
        # If the repo itself genuinely contains a nested 'codebase/' folder,
        # only the FIRST /codebase/ (workspace marker) is stripped — the
        # repo's real 'codebase/' dir is preserved.
        assert normalize_diff_path("repo/codebase/codebase/helper.py", "org/repo") == "codebase/helper.py"


# ─────────────────────────────────────────────────────────────
# generate_pr_review — integration
# ─────────────────────────────────────────────────────────────


class TestGeneratePrReview:
    def test_full_review_with_findings(self):
        finding = _make_pr_finding()
        drift_finding = _make_drift_finding()
        drift = _make_drift(added=[drift_finding])
        recommendation = _make_recommendation(ACTION_REVIEW)
        pr_analysis = _make_pr_analysis([finding])

        review = generate_pr_review(drift, recommendation, pr_analysis)

        assert isinstance(review, PRReviewPayload)
        assert review.verdict == REVIEW_COMMENT
        assert len(review.comments) == 1
        assert review.comments[0].path == "src/db.py"
        assert "Security Review" in review.body
        assert "Review before merging" in review.summary

    def test_approve_verdict_no_findings(self):
        drift = _make_drift(net_risk_delta=0)
        recommendation = _make_recommendation(ACTION_APPROVE)
        pr_analysis = _make_pr_analysis([])

        review = generate_pr_review(drift, recommendation, pr_analysis)

        assert review.verdict == REVIEW_APPROVE
        assert len(review.comments) == 0

    def test_escalate_produces_request_changes(self):
        finding = _make_pr_finding(severity="critical")
        drift_finding = _make_drift_finding(severity="critical")
        drift = _make_drift(added=[drift_finding], net_risk_delta=10)
        recommendation = _make_recommendation(ACTION_ESCALATE)
        pr_analysis = _make_pr_analysis([finding])

        review = generate_pr_review(drift, recommendation, pr_analysis)

        assert review.verdict == REVIEW_REQUEST_CHANGES
        assert len(review.comments) == 1

    def test_mitigated_finding_no_inline_comment(self):
        finding = _make_pr_finding(pr_status="mitigated")
        drift_finding = _make_drift_finding(pr_status="mitigated")
        drift = _make_drift(mitigated=[drift_finding], net_risk_delta=-2)
        recommendation = _make_recommendation(ACTION_APPROVE)
        pr_analysis = _make_pr_analysis([finding])

        review = generate_pr_review(drift, recommendation, pr_analysis)

        assert review.verdict == REVIEW_APPROVE
        assert len(review.comments) == 0

    def test_multiple_locations_per_finding(self):
        finding = PRFinding(
            title="Hardcoded Secret",
            threat_description="API key embedded in source",
            categories=["secrets"],
            archetype="hardcoded_secret",
            severity="critical",
            confidence=0.95,
            locations=[
                {"repo": "org/repo", "file": "src/config.py", "lines": "5-5", "role": "storage"},
                {"repo": "org/repo", "file": "src/api.py", "lines": "20-22", "role": "usage"},
            ],
            evidence="Found API_KEY = 'sk-...'",
            attack={"entry": "source code", "path": ["config"], "sink": "API call"},
            exploit="Extract key from source",
            impact="Unauthorized API access",
            fix="Use environment variables",
            pr_status="new",
        )
        drift = _make_drift(added=[_make_drift_finding(severity="critical")], net_risk_delta=8)
        recommendation = _make_recommendation(ACTION_ESCALATE)
        pr_analysis = _make_pr_analysis([finding])

        review = generate_pr_review(drift, recommendation, pr_analysis)

        assert len(review.comments) == 2
        paths = {c.path for c in review.comments}
        assert paths == {"src/config.py", "src/api.py"}

    def test_to_dict_serialization(self):
        finding = _make_pr_finding()
        drift = _make_drift(added=[_make_drift_finding()])
        recommendation = _make_recommendation()
        pr_analysis = _make_pr_analysis([finding])

        review = generate_pr_review(drift, recommendation, pr_analysis)
        d = review.to_dict()

        assert "verdict" in d
        assert "summary" in d
        assert "body" in d
        assert isinstance(d["comments"], list)
        assert len(d["comments"]) == 1
        assert "path" in d["comments"][0]
        assert "line" in d["comments"][0]
        assert "body" in d["comments"][0]
        assert "start_line" not in d["comments"][0] or d["comments"][0].get("start_line") is not None
