"""Tests for pr_lifecycle_metrics.py -- Pre/Post-PR split."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.governance_models import AgentTrace


class TestPrePRSummary:
    def test_computes_pre_pr_trace_count(
        self,
        db_session,
        test_org,
        test_user,
    ):
        from services.metrics.pr_lifecycle_metrics import (
            compute_pre_pr,
        )

        now = datetime.now(timezone.utc)
        pr_opened = now - timedelta(hours=2)

        for i in range(4):
            db_session.add(
                AgentTrace(
                    org_id=test_org.id,
                    user_id=test_user.id,
                    event_type="afterFileEdit",
                    verdict="allow",
                    branch_name="feature/test",
                    estimated_cost_usd=0.01,
                    prompt_intent="implement",
                    conversation_id="conv-1",
                    created_at=pr_opened - timedelta(hours=i + 1),
                )
            )
        db_session.commit()

        result = compute_pre_pr(
            db_session,
            test_org.id,
            "feature/test",
            pr_opened,
            now - timedelta(days=1),
            now,
        )
        assert result.trace_count == 4
        assert result.total_spend_usd > 0

    def test_empty_when_no_traces(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.pr_lifecycle_metrics import (
            compute_pre_pr,
        )

        now = datetime.now(timezone.utc)
        result = compute_pre_pr(
            db_session,
            test_org.id,
            "nonexistent-branch",
            now,
            now - timedelta(days=1),
            now,
        )
        assert result.trace_count == 0


class TestPostPRSummary:
    def test_computes_post_pr_trace_count(
        self,
        db_session,
        test_org,
        test_user,
    ):
        from services.metrics.pr_lifecycle_metrics import (
            compute_post_pr,
        )

        now = datetime.now(timezone.utc)
        pr_opened = now - timedelta(hours=5)

        for i in range(3):
            db_session.add(
                AgentTrace(
                    org_id=test_org.id,
                    user_id=test_user.id,
                    event_type="afterFileEdit",
                    verdict="allow",
                    branch_name="feature/test",
                    estimated_cost_usd=0.02,
                    prompt_intent="debug",
                    created_at=pr_opened + timedelta(hours=i + 1),
                )
            )
        db_session.commit()

        result = compute_post_pr(
            db_session,
            test_org.id,
            "feature/test",
            pr_opened,
            None,
            now - timedelta(days=1),
            now,
        )
        assert result.trace_count == 3
        assert result.total_spend_usd > 0
