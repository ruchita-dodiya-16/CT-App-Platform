"""Tests for services/metrics/feature_tagger.py"""

import pytest

from services.metrics.feature_tagger import DEFAULT_PATTERNS, extract, extract_with_fallback


class TestExtract:
    # ── JIRA-style ticket patterns ──────────────────────────────────

    def test_feature_branch_jira_ticket(self):
        assert extract("feature/PROJ-123-user-authentication") == "PROJ-123"

    def test_feature_branch_jira_ticket_short(self):
        assert extract("feature/PROJ-123") == "PROJ-123"

    def test_feat_shorthand_jira(self):
        assert extract("feat/APP-456-add-dashboard") == "APP-456"

    def test_fix_branch_jira_ticket(self):
        assert extract("fix/BUG-789-login-crash") == "BUG-789"

    def test_bugfix_branch_jira_ticket(self):
        assert extract("bugfix/SEC-101-xss-fix") == "SEC-101"

    def test_hotfix_branch_jira_ticket(self):
        assert extract("hotfix/CRIT-999-data-loss") == "CRIT-999"

    def test_chore_branch_jira_ticket(self):
        assert extract("chore/INFRA-200-upgrade-deps") == "INFRA-200"

    def test_refactor_branch_jira_ticket(self):
        assert extract("refactor/DEBT-55-clean-auth") == "DEBT-55"

    def test_docs_branch_jira_ticket(self):
        assert extract("docs/DOC-33-api-reference") == "DOC-33"

    # ── Feature branch without ticket ───────────────────────────────

    def test_feature_branch_no_ticket(self):
        result = extract("feature/my-cool-feature")
        assert result == "my-cool-feature"

    def test_feat_branch_no_ticket(self):
        result = extract("feat/new-dashboard")
        assert result == "new-dashboard"

    # ── Protected branch names — no tag ─────────────────────────────

    def test_main_branch_returns_none(self):
        assert extract("main") is None

    def test_master_branch_returns_none(self):
        assert extract("master") is None

    def test_develop_branch_returns_none(self):
        assert extract("develop") is None

    def test_staging_branch_returns_none(self):
        assert extract("staging") is None

    def test_production_branch_returns_none(self):
        assert extract("production") is None

    # ── Edge cases ───────────────────────────────────────────────────

    def test_none_input_returns_none(self):
        assert extract(None) is None

    def test_empty_string_returns_none(self):
        assert extract("") is None

    def test_whitespace_string_returns_none(self):
        assert extract("   ") is None

    def test_ticket_with_hyphens_in_name(self):
        # Pattern [A-Z]+-\d+ should capture MYAPP-12 not partial
        result = extract("feature/MYAPP-12-fix-the-broken-thing")
        assert result == "MYAPP-12"

    def test_ticket_in_arbitrary_position(self):
        result = extract("users/john/TICKET-42-experiment")
        assert result == "TICKET-42"

    def test_strips_leading_slash(self):
        result = extract_with_fallback("feature/MY-1")
        assert result is not None
        assert not result.startswith("/")

    # ── Org override patterns ────────────────────────────────────────

    def test_org_patterns_applied_before_defaults(self):
        # Custom pattern that maps "release/v*" -> "release-{version}"
        org_patterns = [(r"^release/v([\d.]+)", r"release-\1")]
        result = extract("release/v2.3.1", org_patterns)
        assert result == "release-2.3.1"

    def test_org_patterns_dict_format(self):
        org_patterns = [{"pattern": r"^deploy/([a-z0-9-]+)", "replacement": r"\1"}]
        result = extract("deploy/prod-us-east", org_patterns)
        assert result == "prod-us-east"

    def test_org_patterns_invalid_regex_skipped(self):
        # Invalid regex should not crash — just skip it and use defaults
        org_patterns = [("[invalid regex", r"\1")]
        result = extract("feature/VALID-123-test", org_patterns)
        assert result == "VALID-123"

    def test_org_patterns_fallback_to_defaults(self):
        # Org pattern doesn't match; should fall through to defaults
        org_patterns = [(r"^deploy/", r"deploy/")]
        result = extract("feature/PROJ-99-test", org_patterns)
        assert result == "PROJ-99"

    def test_multiple_org_patterns_first_match_wins(self):
        org_patterns = [
            (r"^env/staging", "staging-env"),
            (r"^env/", "env"),
        ]
        result = extract("env/staging", org_patterns)
        assert result == "staging-env"


class TestExtractWithFallback:
    def test_returns_tag_when_pattern_matches(self):
        result = extract_with_fallback("feature/JIRA-123")
        assert result == "JIRA-123"

    def test_returns_sanitized_branch_when_no_match(self):
        result = extract_with_fallback("random-branch-name")
        assert result is not None
        assert len(result) > 0

    def test_none_input_returns_none(self):
        result = extract_with_fallback(None)
        assert result is None

    def test_empty_string_returns_none(self):
        result = extract_with_fallback("")
        assert result is None

    def test_main_branch_has_sanitized_fallback(self):
        # main is protected (returns None from extract), fallback uses branch name
        result = extract_with_fallback("main")
        assert result is not None

    def test_long_branch_name_truncated(self):
        long_branch = "feature/" + "x" * 300
        result = extract_with_fallback(long_branch)
        assert result is not None
        assert len(result) <= 255
