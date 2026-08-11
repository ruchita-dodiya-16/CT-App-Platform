"""Unit tests for services.metrics.attribution_service.

Tests validation, bulk-insert logic, relationship-edge creation, and
guard-rails (file count cap, contributor_type allowlist, commit_sha format).
All tests use a MagicMock DB session — no real database required.
"""

from unittest.mock import MagicMock, call, patch

import pytest

from services.metrics.attribution_service import (
    ALLOWED_CONTRIBUTOR_TYPES,
    MAX_FILES_PER_REQUEST,
    AttributionValidationError,
    _validate_commit_sha,
    _validate_contributor_type,
    ingest_attribution,
)

# ── _validate_commit_sha ──────────────────────────────────────────────────────


class TestValidateCommitSha:
    def test_none_is_valid(self):
        _validate_commit_sha(None)  # must not raise

    def test_short_sha_valid(self):
        _validate_commit_sha("abc1234")  # 7 chars

    def test_full_40_char_sha_valid(self):
        _validate_commit_sha("a" * 40)

    def test_64_char_sha_valid(self):
        _validate_commit_sha("f" * 64)

    def test_uppercase_hex_valid(self):
        _validate_commit_sha("DEADBEEF1234567890ABCDEF")

    def test_too_short_raises(self):
        with pytest.raises(AttributionValidationError, match="commit_sha"):
            _validate_commit_sha("abc")  # only 3 chars

    def test_path_traversal_raises(self):
        with pytest.raises(AttributionValidationError):
            _validate_commit_sha("../../etc/passwd")

    def test_spaces_raises(self):
        with pytest.raises(AttributionValidationError):
            _validate_commit_sha("abc 123")

    def test_non_hex_raises(self):
        with pytest.raises(AttributionValidationError):
            _validate_commit_sha("xyz123notahex")


# ── _validate_contributor_type ────────────────────────────────────────────────


class TestValidateContributorType:
    @pytest.mark.parametrize("value", list(ALLOWED_CONTRIBUTOR_TYPES))
    def test_allowed_values_pass(self, value):
        _validate_contributor_type(value)  # must not raise

    def test_invalid_value_raises(self):
        with pytest.raises(AttributionValidationError, match="contributor_type"):
            _validate_contributor_type("robot")

    def test_empty_string_raises(self):
        with pytest.raises(AttributionValidationError):
            _validate_contributor_type("")

    def test_sql_injection_attempt_raises(self):
        with pytest.raises(AttributionValidationError):
            _validate_contributor_type("ai'; DROP TABLE code_attributions;--")


# ── ingest_attribution — guard-rails ─────────────────────────────────────────


class TestIngestAttributionGuardRails:
    def _db(self):
        db = MagicMock()
        db.execute = MagicMock()
        return db

    def test_empty_files_returns_zero(self):
        db = self._db()
        result = ingest_attribution(
            db=db,
            org_id=1,
            user_id=None,
            conversation_id=None,
            repo_name=None,
            commit_sha=None,
            pr_number=None,
            files=[],
        )
        assert result == 0
        db.execute.assert_not_called()

    def test_too_many_files_raises(self):
        db = self._db()
        files = [{"file_path": f"src/f{i}.py", "contributor_type": "ai"} for i in range(MAX_FILES_PER_REQUEST + 1)]
        with pytest.raises(AttributionValidationError, match="maximum"):
            ingest_attribution(
                db=db,
                org_id=1,
                user_id=None,
                conversation_id=None,
                repo_name=None,
                commit_sha=None,
                pr_number=None,
                files=files,
            )

    def test_invalid_commit_sha_raises(self):
        db = self._db()
        with pytest.raises(AttributionValidationError):
            ingest_attribution(
                db=db,
                org_id=1,
                user_id=None,
                conversation_id=None,
                repo_name=None,
                commit_sha="bad/../sha",
                pr_number=None,
                files=[{"file_path": "src/x.py", "contributor_type": "ai"}],
            )

    def test_invalid_contributor_type_raises(self):
        db = self._db()
        with pytest.raises(AttributionValidationError, match="contributor_type"):
            ingest_attribution(
                db=db,
                org_id=1,
                user_id=None,
                conversation_id=None,
                repo_name=None,
                commit_sha=None,
                pr_number=None,
                files=[{"file_path": "src/x.py", "contributor_type": "robot"}],
            )


# ── ingest_attribution — happy path ──────────────────────────────────────────


class TestIngestAttributionHappyPath:
    def _db(self):
        db = MagicMock()
        db.execute = MagicMock()
        return db

    @patch("services.metrics.attribution_service.build_trace_relationship")
    def test_returns_correct_count(self, mock_rel):
        db = self._db()
        files = [
            {"file_path": "src/auth.py", "contributor_type": "ai", "start_line": 1, "end_line": 20},
            {"file_path": "src/utils.py", "contributor_type": "human"},
        ]
        result = ingest_attribution(
            db=db,
            org_id=42,
            user_id=7,
            conversation_id="conv-001",
            repo_name="org/repo",
            commit_sha="abc1234def5678",
            pr_number=13,
            files=files,
        )
        assert result == 2

    @patch("services.metrics.attribution_service.build_trace_relationship")
    def test_uses_bulk_insert_not_row_by_row(self, mock_rel):
        """Verify db.execute is called once (bulk INSERT) not N times."""
        db = self._db()
        files = [{"file_path": f"src/f{i}.py", "contributor_type": "ai"} for i in range(10)]
        ingest_attribution(
            db=db,
            org_id=1,
            user_id=None,
            conversation_id=None,
            repo_name=None,
            commit_sha=None,
            pr_number=None,
            files=files,
        )
        # db.execute called exactly once for the bulk INSERT
        assert db.execute.call_count == 1

    @patch("services.metrics.attribution_service.build_trace_relationship")
    def test_org_id_enforced_on_every_row(self, mock_rel):
        """org_id must be on every value dict passed to the bulk insert."""
        db = self._db()
        files = [{"file_path": "src/x.py", "contributor_type": "ai"}]

        ingest_attribution(
            db=db,
            org_id=99,
            user_id=None,
            conversation_id=None,
            repo_name=None,
            commit_sha=None,
            pr_number=None,
            files=files,
        )

        # Extract the rows list from the execute call
        execute_call = db.execute.call_args
        # Second positional arg is the rows list
        rows = execute_call[0][1]
        assert all(r["org_id"] == 99 for r in rows)

    @patch("services.metrics.attribution_service.build_trace_relationship")
    def test_relationship_edge_wired_when_both_ids_present(self, mock_rel):
        db = self._db()
        ingest_attribution(
            db=db,
            org_id=1,
            user_id=None,
            conversation_id="conv-abc",
            repo_name="org/repo",
            commit_sha="deadbeef1234",
            pr_number=None,
            files=[{"file_path": "f.py", "contributor_type": "ai"}],
        )
        mock_rel.assert_called_once()
        kwargs = mock_rel.call_args.kwargs
        assert kwargs["source_type"] == "session"
        assert kwargs["source_id"] == "conv-abc"
        assert kwargs["target_type"] == "commit"
        assert kwargs["target_id"] == "deadbeef1234"
        assert kwargs["relationship"] == "produced_attribution"

    @patch("services.metrics.attribution_service.build_trace_relationship")
    def test_no_edge_when_conv_id_missing(self, mock_rel):
        db = self._db()
        ingest_attribution(
            db=db,
            org_id=1,
            user_id=None,
            conversation_id=None,
            repo_name=None,
            commit_sha="abc1234",
            pr_number=None,  # valid 7-char sha
            files=[{"file_path": "f.py", "contributor_type": "ai"}],
        )
        mock_rel.assert_not_called()

    @patch("services.metrics.attribution_service.build_trace_relationship")
    def test_no_edge_when_commit_sha_missing(self, mock_rel):
        db = self._db()
        ingest_attribution(
            db=db,
            org_id=1,
            user_id=None,
            conversation_id="conv-xyz",
            repo_name=None,
            commit_sha=None,
            pr_number=None,
            files=[{"file_path": "f.py", "contributor_type": "ai"}],
        )
        mock_rel.assert_not_called()

    @patch("services.metrics.attribution_service.build_trace_relationship")
    def test_exactly_max_files_accepted(self, mock_rel):
        """Boundary: exactly MAX_FILES_PER_REQUEST must not raise."""
        db = self._db()
        files = [{"file_path": f"src/f{i}.py", "contributor_type": "ai"} for i in range(MAX_FILES_PER_REQUEST)]
        result = ingest_attribution(
            db=db,
            org_id=1,
            user_id=None,
            conversation_id=None,
            repo_name=None,
            commit_sha=None,
            pr_number=None,
            files=files,
        )
        assert result == MAX_FILES_PER_REQUEST
