"""Phase 3 additional coverage tests.

Covers code_survival.py, feature_tag_agent.py, and defect_correlation
branches not exercised by the core integration tests.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from database.models.metrics_models import CodeAttribution

# ── code_survival tests ───────────────────────────────────────────────────────


def test_check_survival_batch_empty_org(db_session, test_org):
    """No attributions older than cutoff → returns 0."""
    from services.metrics.code_survival import check_survival_batch

    count = check_survival_batch(db_session, test_org.id, age_days=30)
    assert count == 0


def test_check_survival_batch_recent_rows_skipped(db_session, test_org, test_user):
    """Attributions created today are not old enough → skipped."""
    from services.metrics.code_survival import check_survival_batch

    now = datetime.now(timezone.utc)
    db_session.add(
        CodeAttribution(
            org_id=test_org.id,
            user_id=test_user.id,
            conversation_id="conv-surv-1",
            file_path="src/recent.py",
            contributor_type="ai",
            ai_line_count=10,
            total_line_count=10,
            created_at=now,
        )
    )
    db_session.commit()

    count = check_survival_batch(db_session, test_org.id, age_days=30)
    assert count == 0


def test_check_survival_batch_old_rows(db_session, test_org, test_user):
    """Attributions older than cutoff are processed; VCS plugin falls back → True."""
    from services.metrics.code_survival import check_survival_batch

    now = datetime.now(timezone.utc)
    db_session.add(
        CodeAttribution(
            org_id=test_org.id,
            user_id=test_user.id,
            conversation_id="conv-surv-old",
            file_path="src/old.py",
            contributor_type="ai",
            ai_line_count=20,
            total_line_count=20,
            survival_30d=None,
            created_at=now - timedelta(days=40),
        )
    )
    db_session.commit()

    count = check_survival_batch(db_session, test_org.id, age_days=30)
    assert count == 1


def test_check_line_survived_via_plugin_no_plugin():
    """No VCS plugins configured → returns True (assumed survived)."""
    from services.metrics.code_survival import _check_line_survived_via_plugin

    result = _check_line_survived_via_plugin(
        org_id=99999,
        file_path="src/any.py",
        content_hash=None,
        branch_name="feature/any",
    )
    assert result is True


# ── feature_tag_agent tests ───────────────────────────────────────────────────


def test_enrich_feature_tags_returns_dict():
    """enrich_feature_tags falls back to deterministic in test env."""
    from services.metrics.feature_tag_agent import enrich_feature_tags

    result = enrich_feature_tags(
        branch_name="feature/auth-login",
        file_paths=["src/auth/login.py"],
        prompt_texts=["Add OAuth support"],
        work_category="feature",
    )
    assert isinstance(result, dict)
    assert "feature_tags" in result
    assert "source" in result


def test_enrich_session_work_classification_returns_dict():
    """enrich_session_work_classification falls back to deterministic in test env."""
    from services.metrics.feature_tag_agent import enrich_session_work_classification

    result = enrich_session_work_classification(
        conversation_id="conv-classify-1",
        branch_name="feature/new-feature",
        dominant_intent="code_generation",
        total_traces=3,
    )
    assert isinstance(result, dict)
    assert "work_category" in result
    assert "source" in result


# ── defect_correlation additional branches ────────────────────────────────────


def test_correlate_revert_with_seeded_attribution(db_session, test_org, test_user):
    """correlate_revert with branch that has code attributions."""
    from services.metrics.defect_correlation import correlate_revert

    now = datetime.now(timezone.utc)

    # Seed an attribution on a specific branch
    db_session.add(
        CodeAttribution(
            org_id=test_org.id,
            user_id=test_user.id,
            conversation_id="conv-revert-1",
            file_path="src/reverted.py",
            contributor_type="ai",
            branch_name="feature/reverted-branch",
            ai_line_count=100,
            total_line_count=100,
            created_at=now - timedelta(days=1),
        )
    )
    db_session.commit()

    # With no PR in DB, should fall back to unknown
    result = correlate_revert(db_session, test_org.id, 12345)
    assert result["origin"] == "unknown"
    assert result["pr_id"] == 12345


def test_correlate_bug_issue_with_unknown_prs(db_session, test_org):
    """correlate_bug_issue aggregates across PR refs that don't exist."""
    from services.metrics.defect_correlation import correlate_bug_issue

    result = correlate_bug_issue(db_session, test_org.id, [1, 2, 3])
    assert "origin" in result
    assert result["total_prs"] == 3
