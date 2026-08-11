"""Tests for project_analysis.autofix_chat_notify.

Covers:
- build_autofix_summary_from_report — aggregates tier counts and PR URLs
- collect_autofix_change_items — per-finding rows, truncation, overflow row
- _count_tier2_pending_human_approval — top-level list and metadata fallback
- notify_autofix_completed — no-op when org_id is None, happy path, exception swallow
- Backend isolation guard: autofix_chat_notify must not import plugin.chat.slack
"""

import asyncio
import importlib
import os
import sys
from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.autofix_chat_notify import (
    _count_tier2_pending_human_approval,
    _patch_diff_line_counts,
    build_autofix_summary_from_report,
    collect_autofix_change_items,
    notify_autofix_completed,
    notify_autofix_completed_sync,
)

# ── Fixtures ──────────────────────────────────────────────────────────────────


def _make_report(
    *,
    total_findings: int = 3,
    items: list | None = None,
) -> Dict[str, Any]:
    if items is None:
        items = [
            {
                "finding_id": "f1",
                "tier": "TIER_1",
                "pattern_id": "sql_injection",
                "patch": "+fix\n-old",
                "metadata": {
                    "finding_title": "SQL Injection",
                    "file_path": "app/db.py",
                    "pr_url": "https://github.com/org/repo/pull/1",
                },
            },
            {
                "finding_id": "f2",
                "tier": "TIER_2",
                "pattern_id": "hardcoded_secret",
                "patch": "",
                "metadata": {
                    "finding_title": "Hardcoded secret",
                    "file_path": "config.py",
                    "pr_url": "",
                    "manual_approval_required": True,
                },
            },
            {
                "finding_id": "f3",
                "tier": "TIER_3",
                "pattern_id": "",
                "patch": "",
                "metadata": {"finding_title": "Complex vuln", "file_path": ""},
            },
        ]
    return {"total_findings": total_findings, "autofix_results": items}


# ── build_autofix_summary_from_report ─────────────────────────────────────────


class TestBuildAutofixSummaryFromReport:
    def test_tier_distribution_counts(self):
        report = _make_report()
        summary = build_autofix_summary_from_report(report)
        td = summary["tier_distribution"]
        assert td["TIER_1"] == 1
        assert td["TIER_2"] == 1
        assert td["TIER_3"] == 1

    def test_total_findings_from_report_field(self):
        report = _make_report(total_findings=5)
        summary = build_autofix_summary_from_report(report)
        assert summary["total_findings"] == 5

    def test_total_findings_falls_back_to_len_items(self):
        report = _make_report()
        del report["total_findings"]
        summary = build_autofix_summary_from_report(report)
        assert summary["total_findings"] == 3

    def test_pr_urls_collected(self):
        report = _make_report()
        summary = build_autofix_summary_from_report(report)
        assert summary["pull_request_urls"] == ["https://github.com/org/repo/pull/1"]
        assert summary["pull_requests_opened"] == 1

    def test_applied_fixes_counts_items_with_patch(self):
        report = _make_report()
        summary = build_autofix_summary_from_report(report)
        assert summary["applied_fixes"] == 1

    def test_empty_report(self):
        summary = build_autofix_summary_from_report({})
        assert summary["total_findings"] == 0
        assert summary["pull_requests_opened"] == 0
        assert summary["tier_distribution"] == {"TIER_1": 0, "TIER_2": 0, "TIER_3": 0}


# ── _patch_diff_line_counts ───────────────────────────────────────────────────


class TestPatchDiffLineCounts:
    def test_counts_adds_and_dels(self):
        patch = "--- a/file.py\n+++ b/file.py\n+added\n+added2\n-removed\n context"
        adds, dels = _patch_diff_line_counts(patch)
        assert adds == 2
        assert dels == 1

    def test_empty_patch(self):
        adds, dels = _patch_diff_line_counts("")
        assert adds == 0
        assert dels == 0


# ── collect_autofix_change_items ──────────────────────────────────────────────


class TestCollectAutofixChangeItems:
    def test_basic_row_shape(self):
        report = _make_report()
        rows = collect_autofix_change_items(report)
        assert len(rows) == 3
        for row in rows:
            assert "finding_id" in row
            assert "title" in row
            assert "tier" in row
            assert "file" in row
            assert "diff_stats" in row
            assert "pr_url" in row

    def test_first_item_has_patch_stats(self):
        report = _make_report()
        rows = collect_autofix_change_items(report)
        assert "lines" in rows[0]["diff_stats"] or rows[0]["diff_stats"] == "patch present"

    def test_item_without_patch_says_no_patch(self):
        report = _make_report()
        rows = collect_autofix_change_items(report)
        assert rows[2]["diff_stats"] == "no patch"

    def test_truncates_after_max_items(self):
        items = [
            {
                "finding_id": f"f{i}",
                "tier": "TIER_1",
                "pattern_id": "p",
                "patch": "",
                "metadata": {"finding_title": f"Finding {i}", "file_path": "f.py"},
            }
            for i in range(10)
        ]
        report = {"total_findings": 10, "autofix_results": items}
        rows = collect_autofix_change_items(report, max_items=5)
        assert len(rows) == 6  # 5 real + 1 overflow
        last = rows[-1]
        assert "5 more" in last["title"]
        assert last["finding_id"] == ""

    def test_no_overflow_when_within_limit(self):
        report = _make_report()
        rows = collect_autofix_change_items(report, max_items=10)
        assert all(row["finding_id"] != "" for row in rows)

    def test_title_truncated_to_100_chars(self):
        long_title = "A" * 150
        items = [
            {
                "finding_id": "f1",
                "tier": "TIER_1",
                "pattern_id": "",
                "patch": "",
                "metadata": {"finding_title": long_title, "file_path": ""},
            }
        ]
        rows = collect_autofix_change_items({"total_findings": 1, "autofix_results": items})
        assert len(rows[0]["title"]) <= 101  # 100 chars + ellipsis char


# ── _count_tier2_pending_human_approval ───────────────────────────────────────


class TestCountTier2PendingHumanApproval:
    def test_uses_top_level_list_when_present(self):
        report = {"tier2_pending_human_approval": ["f1", "f2"], "autofix_results": []}
        assert _count_tier2_pending_human_approval(report) == 2

    def test_derives_from_metadata_when_no_top_level_list(self):
        report = _make_report()  # f2 has manual_approval_required=True
        assert _count_tier2_pending_human_approval(report) == 1

    def test_empty_top_level_list_falls_back_to_metadata(self):
        items = [
            {
                "finding_id": "f1",
                "tier": "TIER_2",
                "patch": "",
                "metadata": {"manual_approval_required": True},
            }
        ]
        report = {
            "tier2_pending_human_approval": [],  # empty list — fall back
            "autofix_results": items,
        }
        assert _count_tier2_pending_human_approval(report) == 1

    def test_zero_when_no_pending(self):
        items = [{"finding_id": "f1", "tier": "TIER_1", "patch": "+x", "metadata": {}}]
        report = {"autofix_results": items}
        assert _count_tier2_pending_human_approval(report) == 0


# ── notify_autofix_completed ──────────────────────────────────────────────────


class TestNotifyAutofixCompleted:
    @pytest.mark.asyncio
    async def test_no_op_when_org_id_is_none(self):
        report = _make_report()
        summary = build_autofix_summary_from_report(report)
        with (
            patch("project_analysis.workspace.get_project_org_id", return_value=None),
            patch(
                "services.chat_integration_service.ChatIntegrationService.notify_autofix_run",
            ) as mock_notify,
        ):
            await notify_autofix_completed(7, report, summary)
        mock_notify.assert_not_called()

    @pytest.mark.asyncio
    async def test_calls_notify_autofix_run_with_structured_kwargs(self):
        report = _make_report()
        summary = build_autofix_summary_from_report(report)
        mock_result = AsyncMock(return_value={"ok": True, "ts": "123"})
        with (
            patch("project_analysis.workspace.get_project_org_id", return_value=42),
            patch(
                "services.chat_integration_service.ChatIntegrationService.notify_autofix_run",
                mock_result,
            ),
        ):
            await notify_autofix_completed(7, report, summary)

        mock_result.assert_called_once()
        call_kwargs = mock_result.call_args[1]
        assert call_kwargs["project_id"] == 7
        assert call_kwargs["total_findings"] == summary["total_findings"]
        assert call_kwargs["tier_1"] == summary["tier_distribution"]["TIER_1"]
        assert call_kwargs["tier_2"] == summary["tier_distribution"]["TIER_2"]
        assert call_kwargs["tier_3"] == summary["tier_distribution"]["TIER_3"]
        assert call_kwargs["pull_requests_opened"] == summary["pull_requests_opened"]
        assert isinstance(call_kwargs["pull_request_urls"], list)
        assert isinstance(call_kwargs["change_items"], list)
        assert "project #7" in call_kwargs["title"]

    @pytest.mark.asyncio
    async def test_logs_warning_when_not_delivered(self, caplog):
        report = _make_report()
        summary = build_autofix_summary_from_report(report)
        import logging

        mock_result = AsyncMock(return_value={"ok": False, "error": "channel_not_found"})
        with (
            patch("project_analysis.workspace.get_project_org_id", return_value=42),
            patch(
                "services.chat_integration_service.ChatIntegrationService.notify_autofix_run",
                mock_result,
            ),
            caplog.at_level(logging.WARNING, logger="project_analysis.autofix_chat_notify"),
        ):
            await notify_autofix_completed(7, report, summary)
        assert any("not delivered" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_exception_is_swallowed(self):
        """notify_autofix_completed must not propagate exceptions — AutoFix should not fail."""
        report = _make_report()
        summary = build_autofix_summary_from_report(report)
        with (
            patch("project_analysis.workspace.get_project_org_id", return_value=42),
            patch(
                "services.chat_integration_service.ChatIntegrationService.notify_autofix_run",
                side_effect=RuntimeError("Slack is down"),
            ),
        ):
            # Must not raise
            await notify_autofix_completed(7, report, summary)


# ── Backend isolation guard ───────────────────────────────────────────────────


class TestBackendIsolation:
    def test_autofix_chat_notify_does_not_import_slack_plugin(self):
        """autofix_chat_notify must never import from plugins.chat.slack.*."""
        import services.autofix_chat_notify as mod

        source_file = mod.__file__
        with open(source_file, encoding="utf-8") as fh:
            source = fh.read()
        # Check for actual import statements (from/import), not docstring references
        import_lines = [line.strip() for line in source.splitlines() if line.strip().startswith(("import ", "from "))]
        slack_imports = [ln for ln in import_lines if "plugins.chat.slack" in ln]
        assert not slack_imports, (
            f"autofix_chat_notify.py must not import Slack-specific modules; found: {slack_imports}"
        )
