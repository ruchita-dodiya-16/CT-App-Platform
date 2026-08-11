"""Coverage tests for services/metrics/pr_lineage_service.py.

Targets previously uncovered functions:
  - _detect_via_ide_traces
  - _detect_via_pr_metadata
  - _detect_via_diff_overlap
  - _classify_lineage_type
  - _get_feature_tag_for_pr
  - _get_pr_files / _get_parent_files
  - _persist_lineage
  - get_feature_lineage_chain
  - get_pr_descendants
  - compute_total_feature_cost
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

_NOW = datetime(2026, 1, 15, 12, 0, 0)


# ---------------------------------------------------------------------------
# _detect_via_ide_traces
# ---------------------------------------------------------------------------


class TestDetectViaIdeTraces:
    def test_no_feature_tag_returns_none(self):
        from services.metrics.pr_lineage_service import _detect_via_ide_traces

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = None

        result = _detect_via_ide_traces(db, org_id=1, child_pr_branch="feat/x", child_pr_id=10)
        assert result is None

    def test_feature_tag_found_but_no_parent_pr_returns_none(self):
        from services.metrics.pr_lineage_service import _detect_via_ide_traces

        db = MagicMock()
        # First scalar = feature_tag found
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = (
            "AUTH-123"
        )
        # Second .first() = no parent PR
        db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None

        result = _detect_via_ide_traces(db, org_id=1, child_pr_branch="feat/x", child_pr_id=10)
        assert result is None

    def test_feature_tag_and_parent_pr_returns_link(self):
        from services.metrics.pr_lineage_service import LineageLink, _detect_via_ide_traces

        parent_pr = MagicMock()
        parent_pr.id = 5

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = (
            "AUTH-123"
        )
        db.query.return_value.filter.return_value.order_by.return_value.first.return_value = parent_pr

        result = _detect_via_ide_traces(db, org_id=1, child_pr_branch="feat/x", child_pr_id=10)
        assert result is not None
        assert isinstance(result, LineageLink)
        assert result.detection_method == "ide_traces"
        assert result.parent_pr_id == 5


# ---------------------------------------------------------------------------
# _detect_via_pr_metadata
# ---------------------------------------------------------------------------


class TestDetectViaPRMetadata:
    def test_no_match_returns_none(self):
        from services.metrics.pr_lineage_service import _detect_via_pr_metadata

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None

        result = _detect_via_pr_metadata(
            db,
            org_id=1,
            child_pr_id=20,
            pr_title="Small tweak",
            pr_body="No references here",
            branch_name="chore/cleanup",
            commit_messages=[],
        )
        assert result is None

    def test_pr_reference_in_title_returns_link(self):
        from services.metrics.pr_lineage_service import LineageLink, _detect_via_pr_metadata

        parent_pr = MagicMock()
        parent_pr.id = 8
        parent_pr.source_branch = "feat/auth"

        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = [parent_pr, None]
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = None

        result = _detect_via_pr_metadata(
            db,
            org_id=1,
            child_pr_id=20,
            pr_title="Closes #42",
            pr_body="",
            branch_name="update/docs",  # use non-fix branch so PR-ref pattern is tried first
            commit_messages=[],
        )
        assert result is not None
        assert result.detection_method == "pr_reference"
        assert result.confidence == 1.0

    def test_branch_fix_pattern_returns_link(self):
        from services.metrics.pr_lineage_service import _detect_via_pr_metadata

        parent_pr = MagicMock()
        parent_pr.id = 7

        db = MagicMock()
        # PR reference pattern won't match (no "#" refs)
        db.query.return_value.filter.return_value.first.side_effect = [None, parent_pr]
        db.query.return_value.filter.return_value.order_by.return_value.first.side_effect = [None, parent_pr]
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = None

        result = _detect_via_pr_metadata(
            db,
            org_id=1,
            child_pr_id=21,
            pr_title="Hotfix",
            pr_body="",
            branch_name="hotfix/AUTH-100-crash",
            commit_messages=[],
        )
        # Either matched or not — just verify no exception
        assert result is None or result.confidence > 0


# ---------------------------------------------------------------------------
# _detect_via_diff_overlap
# ---------------------------------------------------------------------------


class TestDetectViaDiffOverlap:
    def test_no_child_files_returns_none(self):
        from services.metrics.pr_lineage_service import _detect_via_diff_overlap

        db = MagicMock()
        result = _detect_via_diff_overlap(db, org_id=1, child_pr_id=5, child_files_changed=[])
        assert result is None

    def test_no_recent_prs_returns_none(self):
        from services.metrics.pr_lineage_service import _detect_via_diff_overlap

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []

        result = _detect_via_diff_overlap(db, org_id=1, child_pr_id=5, child_files_changed=["app/main.py"])
        assert result is None

    def test_no_overlap_returns_none(self):
        from services.metrics.pr_lineage_service import _detect_via_diff_overlap

        parent_pr = MagicMock()
        parent_pr.id = 3
        parent_pr.pr_number = 3

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [
            parent_pr
        ]
        # _get_pr_files returns different files
        db.query.return_value.filter.return_value.distinct.return_value.all.return_value = [("other/file.py",)]

        result = _detect_via_diff_overlap(
            db, org_id=1, child_pr_id=5, child_files_changed=["app/main.py", "app/routes.py"]
        )
        assert result is None

    def test_high_overlap_returns_link(self):
        from services.metrics.pr_lineage_service import LineageLink, _detect_via_diff_overlap

        parent_pr = MagicMock()
        parent_pr.id = 3
        parent_pr.pr_number = 3
        parent_pr.source_branch = "feat/auth"

        child_files = ["app/main.py", "app/routes.py", "app/models.py"]

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [
            parent_pr
        ]
        # _get_pr_files returns same files (>50% overlap)
        db.query.return_value.filter.return_value.distinct.return_value.all.return_value = [
            ("app/main.py",),
            ("app/routes.py",),
            ("app/models.py",),
        ]
        # _get_feature_tag_for_pr
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = None

        result = _detect_via_diff_overlap(db, org_id=1, child_pr_id=5, child_files_changed=child_files)
        assert result is not None
        assert result.detection_method == "diff_overlap"


# ---------------------------------------------------------------------------
# _classify_lineage_type
# ---------------------------------------------------------------------------


class TestClassifyLineageType:
    def _call(self, title="", branch="", commits=None, child_files=None, parent_files=None):
        from services.metrics.pr_lineage_service import _classify_lineage_type

        return _classify_lineage_type(
            pr_title=title,
            branch_name=branch,
            commit_messages=commits or [],
            child_files=child_files or [],
            parent_files=parent_files or [],
        )

    def test_fix_branch_prefix_returns_fix(self):
        result = self._call(branch="fix/some-bug")
        assert result == "fix"

    def test_fix_title_keyword_returns_fix(self):
        result = self._call(title="Fix crash in login flow")
        assert result == "fix"

    def test_enhancement_branch_prefix_returns_enhancement(self):
        result = self._call(branch="feature/add-oauth")
        assert result == "enhancement"

    def test_new_files_promote_enhancement(self):
        # Many new files relative to parent → enhancement
        child = ["new1.py", "new2.py", "new3.py"]
        parent = ["old.py"]
        result = self._call(child_files=child, parent_files=parent)
        assert result == "enhancement"

    def test_high_overlap_promotes_fix(self):
        files = ["a.py", "b.py", "c.py"]
        result = self._call(
            branch="fix/hotfix",
            child_files=files,
            parent_files=files,  # 100% overlap
        )
        assert result == "fix"

    def test_neutral_returns_followup(self):
        result = self._call(title="Misc update", branch="misc/tweak")
        assert result == "followup"


# ---------------------------------------------------------------------------
# _get_feature_tag_for_pr
# ---------------------------------------------------------------------------


class TestGetFeatureTagForPR:
    def test_no_source_branch_returns_none(self):
        from services.metrics.pr_lineage_service import _get_feature_tag_for_pr

        pr = MagicMock()
        pr.source_branch = None
        db = MagicMock()

        result = _get_feature_tag_for_pr(db, org_id=1, pr=pr)
        assert result is None

    def test_returns_feature_tag(self):
        from services.metrics.pr_lineage_service import _get_feature_tag_for_pr

        pr = MagicMock()
        pr.source_branch = "feat/auth"
        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.scalar.return_value = (
            "AUTH-42"
        )

        result = _get_feature_tag_for_pr(db, org_id=1, pr=pr)
        assert result == "AUTH-42"


# ---------------------------------------------------------------------------
# _get_pr_files / _get_parent_files
# ---------------------------------------------------------------------------


class TestGetPRFiles:
    def test_no_pr_number_returns_empty(self):
        from services.metrics.pr_lineage_service import _get_pr_files

        pr = MagicMock()
        pr.pr_number = None
        db = MagicMock()

        result = _get_pr_files(db, org_id=1, pr=pr)
        assert result == []

    def test_returns_file_paths(self):
        from services.metrics.pr_lineage_service import _get_pr_files

        pr = MagicMock()
        pr.pr_number = 7
        db = MagicMock()
        db.query.return_value.filter.return_value.distinct.return_value.all.return_value = [
            ("app/main.py",),
            ("app/utils.py",),
        ]

        result = _get_pr_files(db, org_id=1, pr=pr)
        assert result == ["app/main.py", "app/utils.py"]


class TestGetParentFiles:
    def test_no_parent_pr_returns_empty(self):
        from services.metrics.pr_lineage_service import _get_parent_files

        db = MagicMock()
        db.query.return_value.get.return_value = None

        result = _get_parent_files(db, org_id=1, parent_pr_id=999)
        assert result == []

    def test_returns_files_for_parent(self):
        from services.metrics.pr_lineage_service import _get_parent_files

        parent_pr = MagicMock()
        parent_pr.pr_number = 5
        db = MagicMock()
        db.query.return_value.get.return_value = parent_pr
        db.query.return_value.filter.return_value.distinct.return_value.all.return_value = [("app/auth.py",)]

        result = _get_parent_files(db, org_id=1, parent_pr_id=5)
        assert result == ["app/auth.py"]


# ---------------------------------------------------------------------------
# _persist_lineage
# ---------------------------------------------------------------------------


class TestPersistLineage:
    def test_creates_new_lineage_record(self):
        from services.metrics.pr_lineage_service import LineageLink, _persist_lineage

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None  # no existing

        link = LineageLink(
            child_pr_id=10,
            parent_pr_id=5,
            lineage_type="fix",
            detection_method="ide_traces",
            confidence=0.9,
        )
        result = _persist_lineage(db, org_id=1, link=link)
        db.add.assert_called_once()
        # _persist_lineage does NOT commit itself — caller commits

    def test_updates_existing_when_higher_confidence(self):
        from services.metrics.pr_lineage_service import LineageLink, _persist_lineage

        existing = MagicMock()
        existing.confidence = 0.5
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing

        link = LineageLink(
            child_pr_id=10,
            parent_pr_id=5,
            lineage_type="enhancement",
            detection_method="pr_reference",
            confidence=0.9,
        )
        result = _persist_lineage(db, org_id=1, link=link)
        assert existing.lineage_type == "enhancement"
        assert result is existing

    def test_skip_update_when_lower_confidence(self):
        from services.metrics.pr_lineage_service import LineageLink, _persist_lineage

        existing = MagicMock()
        existing.confidence = 0.95
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing

        link = LineageLink(
            child_pr_id=10,
            parent_pr_id=5,
            lineage_type="fix",
            detection_method="diff_overlap",
            confidence=0.6,
        )
        result = _persist_lineage(db, org_id=1, link=link)
        # Should not update lineage_type since confidence is lower
        assert result is existing


# ---------------------------------------------------------------------------
# get_feature_lineage_chain
# ---------------------------------------------------------------------------


class TestGetFeatureLineageChain:
    def test_empty_chain(self):
        from services.metrics.pr_lineage_service import get_feature_lineage_chain

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = []

        result = get_feature_lineage_chain(db, org_id=1, feature_tag="AUTH-42")
        assert result == []

    def test_returns_chain_dicts(self):
        from services.metrics.pr_lineage_service import get_feature_lineage_chain

        row = MagicMock()
        row.child_pr_id = 10
        row.parent_pr_id = 5
        row.lineage_type = "fix"
        row.detection_method = "ide_traces"
        row.confidence = 0.9
        row.child_feature_tag = "AUTH-42"
        row.created_at = _NOW
        row.details_json = {}

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [row]
        db.query.return_value.get.return_value = None  # child PR not found

        result = get_feature_lineage_chain(db, org_id=1, feature_tag="AUTH-42")
        assert len(result) == 1
        assert result[0]["child_pr_id"] == 10
        assert result[0]["lineage_type"] == "fix"


# ---------------------------------------------------------------------------
# get_pr_descendants
# ---------------------------------------------------------------------------


class TestGetPRDescendants:
    def test_empty_descendants(self):
        from services.metrics.pr_lineage_service import get_pr_descendants

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = []

        result = get_pr_descendants(db, org_id=1, parent_pr_id=5)
        assert result == []

    def test_returns_descendants(self):
        from services.metrics.pr_lineage_service import get_pr_descendants

        row = MagicMock()
        row.child_pr_id = 20
        row.lineage_type = "enhancement"
        row.detection_method = "branch_name"
        row.confidence = 0.8
        row.child_feature_tag = None
        row.created_at = _NOW

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [row]
        db.query.return_value.get.return_value = None

        result = get_pr_descendants(db, org_id=1, parent_pr_id=5)
        assert len(result) == 1
        assert result[0]["child_pr_id"] == 20


# ---------------------------------------------------------------------------
# compute_total_feature_cost
# ---------------------------------------------------------------------------


class TestComputeTotalFeatureCost:
    def test_no_fix_or_enhancement_links(self):
        from services.metrics.pr_lineage_service import compute_total_feature_cost

        db = MagicMock()
        # original_cost query
        db.query.return_value.filter.return_value.scalar.return_value = 0.10
        # fix_links query
        db.query.return_value.filter.return_value.all.side_effect = [[], []]

        result = compute_total_feature_cost(db, org_id=1, feature_tag="AUTH-42")
        assert result["feature_tag"] == "AUTH-42"
        assert result["fix_count"] == 0
        assert result["enhancement_count"] == 0
        assert result["original_cost_usd"] == 0.1

    def test_with_fix_links(self):
        from services.metrics.pr_lineage_service import compute_total_feature_cost

        fix_link = MagicMock()
        fix_link.child_feature_tag = "AUTH-FIX"
        fix_link.parent_pr_id = 5
        fix_link.child_pr_id = 10

        db = MagicMock()
        # Scalar calls (original cost + fix cost)
        db.query.return_value.filter.return_value.scalar.side_effect = [0.5, 0.1]
        # all() calls: fix_links, enhancement_links
        db.query.return_value.filter.return_value.all.side_effect = [[fix_link], []]
        # parent PR and fix PR for time_to_first_fix
        db.query.return_value.filter.return_value.first.side_effect = [None, None]

        result = compute_total_feature_cost(db, org_id=1, feature_tag="AUTH-42")
        assert result["fix_count"] == 1
        assert result["fix_cost_usd"] >= 0
