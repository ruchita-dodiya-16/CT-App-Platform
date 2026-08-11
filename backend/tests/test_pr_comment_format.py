"""Tests for PR comment formatting improvements (Bug 11).

Covers:
- format_risk_delta_line with qualitative labels and direction indicators
- _format_computed_at with human-readable timestamps
- _build_review_body overall structure
"""

import os
import sys

# ai_engine sub-packages use bare `from phase3.*` imports; ensure ai_engine/ is on the path.
_ai_engine_path = os.path.join(os.path.dirname(__file__), "..", "ai_engine")
if _ai_engine_path not in sys.path:
    sys.path.insert(0, os.path.abspath(_ai_engine_path))

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from phase3.reporting.report_formatter import _risk_label, format_risk_delta_line


def _make_drift(before=20, after=55, delta=35, computed_at="2026-04-29T14:05:00+00:00"):
    drift = MagicMock()
    drift.risk_score_before = before
    drift.risk_score_after = after
    drift.net_risk_delta = delta
    drift.computed_at = computed_at
    drift.baseline_finding_count = 10
    drift.added_count = 2
    drift.added_findings = []
    drift.mitigated_count = 0
    drift.mitigated_findings = []
    return drift


class TestRiskLabel:
    def test_low_range(self):
        assert _risk_label(0) == "Low"
        assert _risk_label(10) == "Low"
        assert _risk_label(24) == "Low"

    def test_medium_range(self):
        assert _risk_label(25) == "Medium"
        assert _risk_label(49) == "Medium"

    def test_high_range(self):
        assert _risk_label(50) == "High"
        assert _risk_label(74) == "High"

    def test_critical_range(self):
        assert _risk_label(75) == "Critical"
        assert _risk_label(100) == "Critical"


class TestFormatRiskDeltaLine:
    def test_includes_qualitative_labels(self):
        # 20 → Low (0-25), 35 → Medium (25-50)
        drift = _make_drift(before=20, after=35, delta=15)
        result = format_risk_delta_line(drift)
        assert "Low" in result
        assert "Medium" in result

    def test_includes_numeric_scores(self):
        drift = _make_drift(before=20, after=55, delta=35)
        result = format_risk_delta_line(drift)
        assert "20" in result
        assert "55" in result

    def test_increase_has_up_indicator(self):
        drift = _make_drift(before=20, after=55, delta=35)
        result = format_risk_delta_line(drift)
        assert "↑" in result or "increase" in result.lower()

    def test_decrease_has_down_indicator(self):
        drift = _make_drift(before=55, after=20, delta=-35)
        result = format_risk_delta_line(drift)
        assert "↓" in result or "decrease" in result.lower()

    def test_zero_delta_shows_stable(self):
        drift = _make_drift(before=30, after=30, delta=0)
        result = format_risk_delta_line(drift)
        assert "stable" in result.lower() or "→" in result or "0" in result

    def test_same_label_when_within_same_band(self):
        drift = _make_drift(before=30, after=40, delta=10)
        result = format_risk_delta_line(drift)
        assert "Medium" in result
        assert result.count("Medium") >= 2  # both before and after are Medium


class TestFormatComputedAt:
    def test_formats_iso_string_to_human_readable(self):
        from phase3.reporting.pr_review_generator import _format_computed_at

        result = _format_computed_at("2026-04-29T14:05:00+00:00")
        assert "2026" in result
        assert "April" in result or "29" in result

    def test_accepts_datetime_object(self):
        from phase3.reporting.pr_review_generator import _format_computed_at

        dt = datetime(2026, 4, 29, 14, 5, 0, tzinfo=timezone.utc)
        result = _format_computed_at(dt)
        assert "2026" in result
        assert "April" in result or "UTC" in result

    def test_handles_none_gracefully(self):
        from phase3.reporting.pr_review_generator import _format_computed_at

        result = _format_computed_at(None)
        assert result == "unknown"

    def test_falls_back_on_parse_error(self):
        from phase3.reporting.pr_review_generator import _format_computed_at

        result = _format_computed_at("not-a-date")
        assert "not-a-date" in result  # raw value preserved

    def test_does_not_contain_raw_iso_separators(self):
        from phase3.reporting.pr_review_generator import _format_computed_at

        result = _format_computed_at("2026-04-29T14:05:00+00:00")
        # Should not just be the raw ISO string
        assert result != "2026-04-29T14:05:00+00:00"


class TestBuildReviewBody:
    def test_contains_expected_sections(self):
        from phase3.reporting.pr_review_generator import _build_review_body
        from phase3.schemas.alerts import ReviewRecommendation

        drift = _make_drift()
        drift.added_count = 0

        rec = MagicMock(spec=ReviewRecommendation)
        rec.action = "review"
        rec.summary = "Some security concerns found."
        rec.reasons = ["Reason A", "Reason B"]

        body = _build_review_body(drift, rec, [])

        assert "CognitivTrust Security Review" in body
        assert "Risk Assessment" in body
        assert "---" in body

    def test_footer_contains_human_readable_timestamp(self):
        from phase3.reporting.pr_review_generator import _build_review_body
        from phase3.schemas.alerts import ReviewRecommendation

        drift = _make_drift(computed_at="2026-04-29T14:05:00+00:00")
        drift.added_count = 0

        rec = MagicMock(spec=ReviewRecommendation)
        rec.action = "approve"
        rec.summary = "All clear."
        rec.reasons = []

        body = _build_review_body(drift, rec, [])

        # Footer should NOT contain raw ISO format
        assert "T14:05:00" not in body
        assert "2026" in body

    def test_risk_delta_in_body_has_qualitative_labels(self):
        from phase3.reporting.pr_review_generator import _build_review_body
        from phase3.schemas.alerts import ReviewRecommendation

        # 20 → Low (0-25), 35 → Medium (25-50)
        drift = _make_drift(before=20, after=35, delta=15)
        drift.added_count = 0

        rec = MagicMock(spec=ReviewRecommendation)
        rec.action = "review"
        rec.summary = "Review needed."
        rec.reasons = []

        body = _build_review_body(drift, rec, [])

        assert "Low" in body
        assert "Medium" in body
