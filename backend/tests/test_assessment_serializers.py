"""Tests for _assessment_to_dict and _assessment_summary serializer helpers.

Bug fix: drift_json stores findings under added_findings/modified_findings keys,
not new_findings/findings. The serializers previously always returned 0 counts.
"""

from unittest.mock import MagicMock

import pytest

from api.v1.routes.projects import _assessment_summary, _assessment_to_dict


def _make_assessment(drift_json=None, **kwargs):
    a = MagicMock()
    a.drift_json = drift_json
    a.id = kwargs.get("id", 1)
    a.pr_number = kwargs.get("pr_number", 42)
    a.pr_url = kwargs.get("pr_url", "https://github.com/org/repo/pull/42")
    a.repo_full_name = kwargs.get("repo_full_name", "org/repo")
    a.base_branch = kwargs.get("base_branch", "main")
    a.baseline_version = kwargs.get("baseline_version", 1)
    a.status = kwargs.get("status", "pending")
    a.recommendation_action = kwargs.get("recommendation_action", "review")
    a.head_sha = kwargs.get("head_sha", "abc123")
    a.created_at = None
    a.resolved_at = None
    return a


class TestAssessmentToDict:
    def test_reads_added_findings(self):
        a = _make_assessment(
            drift_json={
                "added_findings": [{"id": 1}, {"id": 2}],
                "modified_findings": [{"id": 3}],
            }
        )
        result = _assessment_to_dict(a)
        assert result["finding_count"] == 2
        assert result["modified_finding_count"] == 1

    def test_falls_back_to_legacy_new_findings_key(self):
        a = _make_assessment(drift_json={"new_findings": [{"id": 1}]})
        result = _assessment_to_dict(a)
        assert result["finding_count"] == 1

    def test_falls_back_to_legacy_findings_key(self):
        a = _make_assessment(drift_json={"findings": [{"id": 1}, {"id": 2}, {"id": 3}]})
        result = _assessment_to_dict(a)
        assert result["finding_count"] == 3

    def test_empty_drift_returns_zero_counts(self):
        a = _make_assessment(drift_json={})
        result = _assessment_to_dict(a)
        assert result["finding_count"] == 0
        assert result["modified_finding_count"] == 0

    def test_null_drift_returns_zero_counts(self):
        a = _make_assessment(drift_json=None)
        result = _assessment_to_dict(a)
        assert result["finding_count"] == 0
        assert result["modified_finding_count"] == 0

    def test_includes_modified_finding_count_in_response(self):
        a = _make_assessment(
            drift_json={
                "added_findings": [{"id": 1}],
                "modified_findings": [{"id": 2}, {"id": 3}],
            }
        )
        result = _assessment_to_dict(a)
        assert "modified_finding_count" in result
        assert result["modified_finding_count"] == 2

    def test_added_findings_takes_priority_over_new_findings(self):
        # added_findings should win over legacy new_findings
        a = _make_assessment(
            drift_json={
                "added_findings": [{"id": 1}, {"id": 2}],
                "new_findings": [{"id": 99}],  # legacy, should be ignored
            }
        )
        result = _assessment_to_dict(a)
        assert result["finding_count"] == 2


class TestAssessmentSummary:
    def test_reads_added_findings(self):
        a = _make_assessment(
            drift_json={
                "added_findings": [{"id": 1}, {"id": 2}],
                "modified_findings": [{"id": 3}],
                "mitigated_findings": [{"id": 4}, {"id": 5}],
            }
        )
        result = _assessment_summary(a)
        assert result["new_finding_count"] == 2
        assert result["modified_finding_count"] == 1
        assert result["mitigated_count"] == 2

    def test_falls_back_to_legacy_keys(self):
        a = _make_assessment(drift_json={"new_findings": [{"id": 1}]})
        result = _assessment_summary(a)
        assert result["new_finding_count"] == 1

    def test_empty_drift_returns_zero_counts(self):
        a = _make_assessment(drift_json={})
        result = _assessment_summary(a)
        assert result["new_finding_count"] == 0
        assert result["modified_finding_count"] == 0
        assert result["mitigated_count"] == 0

    def test_null_drift_returns_zero_counts(self):
        a = _make_assessment(drift_json=None)
        result = _assessment_summary(a)
        assert result["new_finding_count"] == 0
        assert result["modified_finding_count"] == 0
        assert result["mitigated_count"] == 0

    def test_includes_modified_finding_count_key(self):
        a = _make_assessment(drift_json={})
        result = _assessment_summary(a)
        assert "modified_finding_count" in result

    def test_mitigated_findings_counted_independently(self):
        a = _make_assessment(
            drift_json={
                "added_findings": [],
                "mitigated_findings": [{"id": 1}, {"id": 2}, {"id": 3}],
            }
        )
        result = _assessment_summary(a)
        assert result["new_finding_count"] == 0
        assert result["mitigated_count"] == 3
