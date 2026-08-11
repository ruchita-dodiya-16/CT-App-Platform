"""Extended tests for services/threat_model_service.py."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

TM_PATCH = "services.threat_model_service.get_db_session"


def _tm_ctx(first_val=None, all_vals=None):
    session = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.order_by.return_value = q
    q.with_for_update.return_value = q  # support SELECT FOR UPDATE chains
    q.first.return_value = first_val
    q.all.return_value = all_vals or []
    session.query.return_value = q
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx, session, q


# ---------------------------------------------------------------------------
# ThreatModelService.create_initial_baseline
# ---------------------------------------------------------------------------


class TestCreateInitialBaseline:
    def test_creates_baseline_version_1_when_no_existing(self):
        from services.threat_model_service import ThreatModelService

        ctx, session, q = _tm_ctx(first_val=None)
        mock_baseline = MagicMock()
        mock_baseline.finding_count = 0

        with patch(TM_PATCH, return_value=ctx):
            with patch("services.threat_model_service.ThreatModelBaseline") as MockBL:
                MockBL.return_value = mock_baseline
                result = ThreatModelService.create_initial_baseline(
                    project_id=1,
                    architecture_mermaid="graph TD; A-->B",
                    threat_model={"findings": [{"id": 1}]},
                    created_by="test",
                    base_branch="main",
                )
        assert result == 1  # first version

    def test_creates_incremented_version_when_baseline_exists(self):
        from services.threat_model_service import ThreatModelService

        existing = MagicMock()
        existing.version = 3
        ctx, session, q = _tm_ctx(first_val=existing)
        mock_baseline = MagicMock()

        with patch(TM_PATCH, return_value=ctx):
            with patch("services.threat_model_service.ThreatModelBaseline") as MockBL:
                MockBL.return_value = mock_baseline
                result = ThreatModelService.create_initial_baseline(
                    project_id=1,
                    architecture_mermaid="",
                    threat_model={"findings": []},
                    created_by="test",
                )
        assert result == 4  # existing.version + 1


# ---------------------------------------------------------------------------
# ThreatModelService.store_pr_assessment
# ---------------------------------------------------------------------------


class TestStorePrAssessment:
    def test_creates_new_assessment_when_none_pending(self):
        from services.threat_model_service import ThreatModelService

        ctx, session, q = _tm_ctx(first_val=None)
        mock_assessment = MagicMock()
        mock_assessment.id = 10

        with patch(TM_PATCH, return_value=ctx):
            with patch("services.threat_model_service.PRThreatAssessment") as MockAss:
                MockAss.return_value = mock_assessment
                result = ThreatModelService.store_pr_assessment(
                    project_id=1,
                    pr_number=5,
                    pr_url="https://example.com/pr/5",
                    repo_full_name="owner/repo",
                    base_branch="main",
                    baseline_version=1,
                )
        assert result == 10

    def test_updates_existing_pending_assessment(self):
        from services.threat_model_service import ThreatModelService

        existing = MagicMock()
        existing.id = 7
        ctx, session, q = _tm_ctx(first_val=existing)

        with patch(TM_PATCH, return_value=ctx):
            result = ThreatModelService.store_pr_assessment(
                project_id=1,
                pr_number=5,
                pr_url="https://example.com/pr/5",
                repo_full_name="owner/repo",
                base_branch="main",
                baseline_version=2,
                recommendation_action="review",
            )
        assert result == 7
        assert existing.baseline_version == 2


# ---------------------------------------------------------------------------
# ThreatModelService.merge_pr_into_baseline
# ---------------------------------------------------------------------------


class TestMergePrIntoBaseline:
    def test_returns_error_when_no_pending_assessment(self):
        from services.threat_model_service import ThreatModelService

        ctx, session, q = _tm_ctx(first_val=None)

        with patch(TM_PATCH, return_value=ctx):
            result = ThreatModelService.merge_pr_into_baseline(project_id=1, pr_number=99)
        assert result["ok"] is False
        assert "No pending assessment" in result["error"]

    def test_returns_error_when_baseline_version_mismatch(self):
        from services.threat_model_service import ThreatModelService

        mock_assessment = MagicMock()
        mock_assessment.baseline_version = 1
        mock_current = MagicMock()
        mock_current.version = 3  # mismatch

        ctx, session, q = _tm_ctx()
        q.first.side_effect = [mock_assessment, mock_current]

        with patch(TM_PATCH, return_value=ctx):
            result = ThreatModelService.merge_pr_into_baseline(project_id=1, pr_number=5)
        assert result["ok"] is False
        assert "Baseline changed" in result["error"]

    def test_merges_successfully_when_versions_match(self):
        from services.threat_model_service import ThreatModelService

        mock_assessment = MagicMock()
        mock_assessment.baseline_version = 2
        mock_assessment.pr_threat_model_json = {"findings": []}
        mock_assessment.drift_json = None
        mock_assessment.recommendation_json = {}
        mock_assessment.base_branch = "main"
        mock_current = MagicMock()
        mock_current.version = 2
        mock_current.threat_model_json = {"findings": []}
        mock_current.architecture_mermaid = "graph TD; A-->B"
        mock_current.base_branch = "main"

        ctx, session, q = _tm_ctx()
        q.first.side_effect = [mock_assessment, mock_current]

        new_baseline = MagicMock()
        with patch(TM_PATCH, return_value=ctx):
            with patch("services.threat_model_service.ThreatModelBaseline") as MockBL:
                MockBL.return_value = new_baseline
                result = ThreatModelService.merge_pr_into_baseline(project_id=1, pr_number=5)
        assert result["ok"] is True
        assert result["new_version"] == 3


# ---------------------------------------------------------------------------
# tasks/pr_analysis_tasks.py — _post_pr_comment / _send_chat_alert / _store_pr_assessment
# ---------------------------------------------------------------------------


class TestPostPrComment:
    def test_skips_when_no_comment_text(self):
        from tasks.pr_analysis_tasks import _post_pr_comment

        with patch("services.vcs_integration_service.VCSIntegrationService.get_stored_token") as mock_tok:
            _post_pr_comment(org_id=1, repo_full_name="owner/repo", pr_number=1, phase3_data={})
        mock_tok.assert_not_called()

    def test_skips_when_no_vcs_token(self):
        from tasks.pr_analysis_tasks import _post_pr_comment

        phase3 = {"pr_comment": {"full_comment": "Security review done."}}
        with patch("services.vcs_integration_service.VCSIntegrationService.get_stored_token", return_value=None):
            # Should not raise, just log warning
            _post_pr_comment(org_id=1, repo_full_name="owner/repo", pr_number=1, phase3_data=phase3)

    def test_skips_when_invalid_repo_format(self):
        from tasks.pr_analysis_tasks import _post_pr_comment

        phase3 = {"pr_comment": {"full_comment": "Review done."}}
        with patch("services.vcs_integration_service.VCSIntegrationService.get_stored_token", return_value="tok"):
            # repo_full_name without slash - should return early
            _post_pr_comment(org_id=1, repo_full_name="no-slash-repo", pr_number=1, phase3_data=phase3)


class TestSendChatAlert:
    def test_calls_with_fallback_when_no_slack_alert(self):
        """When phase3_data has no slack_alert, the function still fires with fallback values."""
        from unittest.mock import AsyncMock, MagicMock

        from tasks.pr_analysis_tasks import _send_chat_alert

        mock_loop = MagicMock()
        mock_loop.run_until_complete.return_value = {"ok": True}

        with patch("tasks.pr_analysis_tasks._get_or_create_event_loop", return_value=mock_loop):
            with patch("services.chat_integration_service.ChatIntegrationService.notify_security_alert") as mock_notify:
                _send_chat_alert(org_id=1, phase3_data={}, pr_url="https://x.com/pr/1", action="review")
        mock_notify.assert_called_once()

    def test_calls_notify_when_message_present(self):
        from tasks.pr_analysis_tasks import _send_chat_alert

        phase3 = {
            "slack_alert": {
                "full_message": "Alert!",
                "headline": "Security Alert",
                "findings_summary": "1 finding",
                "repo_name": "repo",
            }
        }

        with patch("tasks.pr_analysis_tasks._get_or_create_event_loop") as mock_loop_factory:
            mock_loop = MagicMock()
            mock_loop.run_until_complete.return_value = {"ok": True}
            mock_loop_factory.return_value = mock_loop
            with patch("services.chat_integration_service.ChatIntegrationService.notify_security_alert"):
                _send_chat_alert(
                    org_id=1,
                    phase3_data=phase3,
                    pr_url="https://x.com/pr/1",
                    action="escalate",
                )


class TestStorePrAssessmentTask:
    def test_calls_threat_model_service(self):
        from tasks.pr_analysis_tasks import _store_pr_assessment

        with patch("tasks.pr_analysis_tasks.ThreatModelService.store_pr_assessment") as mock_store:
            mock_store.return_value = 1
            _store_pr_assessment(
                project_id=1,
                pr_number=5,
                pr_url="https://example.com/pr/5",
                repo_full_name="owner/repo",
                base_branch="main",
                baseline_version=1,
                pr_result={"findings": []},
                phase3_data={"recommendation": {"action": "review"}},
            )
        mock_store.assert_called_once()

    def test_handles_exception_gracefully(self):
        from tasks.pr_analysis_tasks import _store_pr_assessment

        with patch("tasks.pr_analysis_tasks.ThreatModelService.store_pr_assessment", side_effect=Exception("DB error")):
            # Should not raise
            _store_pr_assessment(
                project_id=1,
                pr_number=5,
                pr_url="",
                repo_full_name="owner/repo",
                base_branch="main",
                baseline_version=1,
                pr_result=None,
                phase3_data={},
            )
