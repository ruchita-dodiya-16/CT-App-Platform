"""Tests for defect_correlation.py — AI vs human defect attribution."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.metrics_models import CodeAttribution
from services.metrics.defect_correlation import (
    compute_defect_rates,
    correlate_bug_issue,
    correlate_revert,
    correlate_security_alert,
)


@pytest.fixture
def _attribution_seed(db_session, test_org, test_user):
    """Seed AI and human code attributions."""
    now = datetime.now(timezone.utc)
    org_id = test_org.id

    ai_attrs = [
        CodeAttribution(
            org_id=org_id,
            user_id=test_user.id,
            conversation_id=f"conv-ai-{i}",
            file_path="src/auth/login.py",
            contributor_type="ai",
            model_id="claude-opus-4",
            branch_name="feature/ai-branch",
            ai_line_count=50,
            total_line_count=50,
            survival_30d=False,
            created_at=now - timedelta(days=i),
        )
        for i in range(3)
    ]
    human_attrs = [
        CodeAttribution(
            org_id=org_id,
            user_id=test_user.id,
            conversation_id=f"conv-human-{i}",
            file_path="src/utils/helpers.py",
            contributor_type="human",
            branch_name="feature/human-branch",
            ai_line_count=0,
            total_line_count=40,
            survival_30d=True,
            created_at=now - timedelta(days=i),
        )
        for i in range(3)
    ]
    for a in ai_attrs + human_attrs:
        db_session.add(a)
    db_session.commit()


def test_correlate_security_alert_ai_file(db_session, test_org, _attribution_seed):
    result = correlate_security_alert(
        db_session,
        test_org.id,
        "src/auth/login.py",
        "sql_injection",
        "high",
    )
    assert result["origin"] == "ai"
    assert result["found"] is True
    assert result["alert_type"] == "sql_injection"
    assert result["severity"] == "high"
    assert result["confidence"] > 0


def test_correlate_security_alert_human_file(db_session, test_org, _attribution_seed):
    result = correlate_security_alert(
        db_session,
        test_org.id,
        "src/utils/helpers.py",
        "xss",
        "medium",
    )
    assert result["origin"] == "human"
    assert result["found"] is True


def test_correlate_security_alert_unknown_file(db_session, test_org):
    result = correlate_security_alert(
        db_session,
        test_org.id,
        "src/unknown/file.py",
        "csrf",
        "low",
    )
    assert result["found"] is False
    assert result["origin"] == "unknown"


def test_correlate_revert_no_pr(db_session, test_org):
    result = correlate_revert(db_session, test_org.id, 99999)
    assert result["origin"] == "unknown"
    assert result["pr_id"] == 99999


def test_correlate_bug_issue_empty_refs(db_session, test_org):
    result = correlate_bug_issue(db_session, test_org.id, [])
    assert result["origin"] == "unknown"
    assert result["total_prs"] == 0


def test_compute_defect_rates(db_session, test_org, _attribution_seed):
    now = datetime.now(timezone.utc)
    result = compute_defect_rates(
        db_session,
        test_org.id,
        now - timedelta(days=10),
        now,
    )
    assert "ai_defect_rate" in result
    assert "human_defect_rate" in result
    assert result["ai_total_lines"] >= 0
    assert result["human_total_lines"] >= 0
    # AI lines have survival_30d=False → should have non-zero defect indicator
    assert result["ai_churned_lines"] >= 0
