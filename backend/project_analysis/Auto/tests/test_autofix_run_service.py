"""Tests for autofix run service helpers."""

from __future__ import annotations

from services.autofix_run_service import collect_merge_shas_from_report, collect_tier2_pending_ids


def test_collect_merge_shas():
    report = {
        "autofix_results": [
            {"metadata": {"merge_status": "merged", "merge_sha": "aaa"}},
            {"metadata": {"merge_status": "failed"}},
        ]
    }
    assert collect_merge_shas_from_report(report) == ["aaa"]


def test_collect_tier2_pending():
    report = {
        "autofix_results": [
            {
                "tier": "TIER_2",
                "finding_id": "f2",
                "metadata": {"manual_approval_required": True},
            },
            {"tier": "TIER_1", "finding_id": "f1", "metadata": {}},
        ]
    }
    assert collect_tier2_pending_ids(report) == ["f2"]
