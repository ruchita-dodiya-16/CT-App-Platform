"""Tests for trace_correlation.py — prompt→PR chain building."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.governance_models import AgentTrace
from database.models.metrics_models import DevSession, MetricsSnapshot
from services.metrics.trace_correlation import build_correlation_chain, correlate_period


@pytest.fixture
def _correlation_seed(db_session, test_org, test_user):
    """Seed traces on two branches for correlation tests."""
    now = datetime.now(timezone.utc)
    org_id = test_org.id

    for i in range(3):
        db_session.add(
            AgentTrace(
                org_id=org_id,
                user_id=test_user.id,
                event_type="beforeSubmitPrompt",
                verdict="allow",
                branch_name="feature/corr-branch",
                conversation_id="conv-corr-1",
                estimated_cost_usd=0.01,
                user_email="dev@example.com",
                created_at=now - timedelta(hours=i),
            )
        )

    # Branch with no PR
    db_session.add(
        AgentTrace(
            org_id=org_id,
            user_id=test_user.id,
            event_type="afterFileEdit",
            verdict="allow",
            branch_name="feature/orphan-branch",
            conversation_id="conv-corr-2",
            estimated_cost_usd=0.01,
            user_email="dev@example.com",
            created_at=now - timedelta(hours=1),
        )
    )
    db_session.commit()


def test_build_chain_returns_trace_count(db_session, test_org, _correlation_seed):
    chain = build_correlation_chain(db_session, test_org.id, "feature/corr-branch")
    assert chain["branch_name"] == "feature/corr-branch"
    assert chain["trace_count"] == 3
    assert chain["conversation_id"] == "conv-corr-1"


def test_build_chain_no_traces(db_session, test_org):
    chain = build_correlation_chain(db_session, test_org.id, "nonexistent/branch")
    assert chain["trace_count"] == 0
    assert chain["has_pr"] is False
    assert chain["has_deployment"] is False


def test_build_chain_orphan_branch(db_session, test_org, _correlation_seed):
    chain = build_correlation_chain(db_session, test_org.id, "feature/orphan-branch")
    assert chain["trace_count"] == 1
    assert chain["has_pr"] is False


def test_correlate_period_creates_snapshots(db_session, test_org, _correlation_seed):
    now = datetime.now(timezone.utc)
    count = correlate_period(db_session, test_org.id, now - timedelta(days=1), now)
    assert count >= 2

    snaps = (
        db_session.query(MetricsSnapshot)
        .filter(
            MetricsSnapshot.org_id == test_org.id,
            MetricsSnapshot.metric_category == "correlation",
        )
        .all()
    )
    assert len(snaps) >= 2


def test_correlate_period_idempotent(db_session, test_org, _correlation_seed):
    """Running twice should not create duplicates (upsert semantics)."""
    now = datetime.now(timezone.utc)
    window = (now - timedelta(days=1), now)

    count1 = correlate_period(db_session, test_org.id, *window)
    count2 = correlate_period(db_session, test_org.id, *window)
    assert count1 == count2

    snaps = (
        db_session.query(MetricsSnapshot)
        .filter(
            MetricsSnapshot.org_id == test_org.id,
            MetricsSnapshot.metric_category == "correlation",
        )
        .all()
    )
    # Should still be the same number — upserted, not duplicated
    assert len(snaps) == count1


def test_correlate_period_empty_org(db_session, test_org):
    now = datetime.now(timezone.utc)
    count = correlate_period(db_session, test_org.id, now - timedelta(days=1), now)
    assert count == 0
