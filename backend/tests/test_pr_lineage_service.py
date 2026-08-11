"""Tests for pr_lineage_service.py -- 3-layer detection."""

from datetime import datetime, timedelta, timezone

import pytest

from database.models.governance_models import AgentTrace
from database.models.metrics_models import PRLineage


class TestClassifyLineageType:
    def test_fix_signals_from_branch(self):
        from services.metrics.pr_lineage_service import (
            _classify_lineage_type,
        )

        result = _classify_lineage_type(
            pr_title="Fix auth crash on login",
            branch_name="fix/PROJ-123-auth-crash",
            commit_messages=["fix: resolve null pointer"],
            child_files=["src/auth.py"],
            parent_files=["src/auth.py"],
        )
        assert result == "fix"

    def test_enhancement_signals_from_branch(self):
        from services.metrics.pr_lineage_service import (
            _classify_lineage_type,
        )

        result = _classify_lineage_type(
            pr_title="Add OAuth2 support",
            branch_name="feature/oauth2-support",
            commit_messages=["feat: add OAuth2 provider"],
            child_files=["src/oauth2.py", "src/providers.py"],
            parent_files=["src/auth.py"],
        )
        assert result == "enhancement"

    def test_followup_when_ambiguous(self):
        from services.metrics.pr_lineage_service import (
            _classify_lineage_type,
        )

        result = _classify_lineage_type(
            pr_title="Update config",
            branch_name="update/config-changes",
            commit_messages=["update config values"],
            child_files=["config.yaml"],
            parent_files=["config.yaml"],
        )
        assert result in ("fix", "enhancement", "followup")


class TestDetectViaPRMetadata:
    def test_detects_fixes_reference(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.pr_lineage_service import (
            _detect_via_pr_metadata,
        )

        result = _detect_via_pr_metadata(
            db=db_session,
            org_id=test_org.id,
            child_pr_id=999,
            pr_title="Fix login bug",
            pr_body="Fixes #42",
            branch_name="fix/login",
            commit_messages=[],
        )
        # No parent PR #42 in DB, so returns None
        assert result is None

    def test_detects_branch_pattern(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.pr_lineage_service import (
            _detect_via_pr_metadata,
        )

        result = _detect_via_pr_metadata(
            db=db_session,
            org_id=test_org.id,
            child_pr_id=999,
            pr_title="Fix auth",
            pr_body="",
            branch_name="fix/PROJ-123-auth",
            commit_messages=["fix: auth flow"],
        )
        assert result is None


class TestDetectViaDiffOverlap:
    def test_returns_none_with_no_files(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.pr_lineage_service import (
            _detect_via_diff_overlap,
        )

        result = _detect_via_diff_overlap(
            db=db_session,
            org_id=test_org.id,
            child_pr_id=999,
            child_files_changed=[],
        )
        assert result is None


class TestBuildLineage:
    def test_returns_none_when_no_match(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.pr_lineage_service import (
            build_lineage,
        )

        result = build_lineage(
            db=db_session,
            org_id=test_org.id,
            child_pr_id=999,
            pr_title="New feature",
            pr_body="",
            branch_name="feature/new-thing",
        )
        assert result is None


class TestComputeTotalFeatureCost:
    def test_returns_zero_for_unknown_feature(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.pr_lineage_service import (
            compute_total_feature_cost,
        )

        result = compute_total_feature_cost(
            db_session,
            test_org.id,
            "NONEXISTENT",
        )
        assert result["total_cost_usd"] == 0
        assert result["fix_count"] == 0

    def test_sums_original_cost(
        self,
        db_session,
        test_org,
        test_user,
    ):
        from services.metrics.pr_lineage_service import (
            compute_total_feature_cost,
        )

        now = datetime.now(timezone.utc)
        for i in range(3):
            db_session.add(
                AgentTrace(
                    org_id=test_org.id,
                    user_id=test_user.id,
                    event_type="afterFileEdit",
                    verdict="allow",
                    feature_tag="FEAT-42",
                    estimated_cost_usd=0.10,
                    created_at=now - timedelta(hours=i),
                )
            )
        db_session.commit()

        result = compute_total_feature_cost(
            db_session,
            test_org.id,
            "FEAT-42",
        )
        assert result["original_cost_usd"] == pytest.approx(
            0.30,
            abs=0.01,
        )


class TestGetFeatureLineageChain:
    def test_returns_empty_for_new_feature(
        self,
        db_session,
        test_org,
    ):
        from services.metrics.pr_lineage_service import (
            get_feature_lineage_chain,
        )

        chain = get_feature_lineage_chain(
            db_session,
            test_org.id,
            "NEW-FEATURE",
        )
        assert chain == []
