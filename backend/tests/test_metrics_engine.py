"""Tests for engineering_metrics.py -- Phase 2 metrics engine."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.governance_models import AgentTrace
from database.models.metrics_models import (
    CodeAttribution,
    MetricsSnapshot,
)


@pytest.fixture
def org_with_traces(db_session, test_user, test_org):
    """Seed org with agent traces for metric tests."""
    now = datetime.now(timezone.utc)
    org_id = test_org.id

    traces = []
    for i in range(5):
        t = AgentTrace(
            org_id=org_id,
            user_id=test_user.id,
            event_type="afterFileEdit",
            verdict="allow",
            model_id="claude-sonnet-4",
            input_tokens=1000 + i * 100,
            output_tokens=500 + i * 50,
            estimated_cost_usd=0.01 * (i + 1),
            branch_name="feature/PROJ-123",
            feature_tag="PROJ-123",
            prompt_intent="implement",
            prompt_complexity="moderate",
            generation_outcome="accepted",
            conversation_id=f"conv-{i}",
            pr_phase="pre_pr",
            created_at=now - timedelta(hours=i),
        )
        db_session.add(t)
        traces.append(t)

    for i in range(3):
        t = AgentTrace(
            org_id=org_id,
            user_id=test_user.id,
            event_type="afterFileEdit",
            verdict="allow",
            model_id="gpt-4o",
            input_tokens=2000,
            output_tokens=800,
            estimated_cost_usd=0.05,
            branch_name="feature/PROJ-123",
            feature_tag="PROJ-123",
            prompt_intent="debug",
            generation_outcome="completed",
            conversation_id=f"conv-post-{i}",
            pr_phase="post_pr",
            created_at=now - timedelta(hours=i),
        )
        db_session.add(t)

    db_session.commit()
    return {
        "org_id": org_id,
        "period_start": now - timedelta(days=1),
        "period_end": now + timedelta(hours=1),
    }


class TestImpactInsights:
    def test_returns_required_keys(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_impact_insights,
        )

        result = compute_impact_insights(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
        )
        assert "prs_ai_assisted" in result
        assert "prs_manual" in result
        assert "total_traces" in result
        assert "agent_contribution_pct" in result
        assert "quality_delta" in result

    def test_counts_traces(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_impact_insights,
        )

        result = compute_impact_insights(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
        )
        assert result["total_traces"] == 8


class TestWorkflowInsights:
    def test_returns_intent_distribution(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_workflow_insights,
        )

        result = compute_workflow_insights(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
        )
        assert "implement" in result["intent_distribution"]
        assert "debug" in result["intent_distribution"]


class TestSpendInsights:
    def test_groups_by_model(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_spend_insights,
        )

        result = compute_spend_insights(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
            group_by="model",
        )
        assert result["total_cost_usd"] > 0
        assert len(result["breakdown"]) >= 1

    def test_groups_by_feature(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_spend_insights,
        )

        result = compute_spend_insights(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
            group_by="feature",
        )
        keys = [b["key"] for b in result["breakdown"]]
        assert "PROJ-123" in keys


class TestPrePRMetrics:
    def test_filters_pre_pr_traces(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_pre_pr_metrics,
        )

        result = compute_pre_pr_metrics(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
        )
        assert result["trace_count"] == 5

    def test_returns_intent_distribution(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_pre_pr_metrics,
        )

        result = compute_pre_pr_metrics(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
        )
        assert "implement" in result["intent_distribution"]


class TestPostPRMetrics:
    def test_filters_post_pr_traces(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            compute_post_pr_metrics,
        )

        result = compute_post_pr_metrics(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
        )
        assert result["trace_count"] == 3


class TestMaterializeAll:
    def test_writes_snapshots(
        self,
        db_session,
        org_with_traces,
    ):
        from services.metrics.engineering_metrics import (
            materialize_all,
        )

        count = materialize_all(
            db_session,
            org_with_traces["org_id"],
            org_with_traces["period_start"],
            org_with_traces["period_end"],
        )
        assert count >= 13
        db_session.commit()

        snapshots = (
            db_session.query(MetricsSnapshot)
            .filter(
                MetricsSnapshot.org_id == org_with_traces["org_id"],
            )
            .all()
        )
        assert len(snapshots) >= 13

    def test_handles_empty_org(self, db_session, test_org):
        from services.metrics.engineering_metrics import (
            materialize_all,
        )

        now = datetime.now(timezone.utc)
        count = materialize_all(
            db_session,
            test_org.id,
            now - timedelta(days=1),
            now,
        )
        assert count >= 13
