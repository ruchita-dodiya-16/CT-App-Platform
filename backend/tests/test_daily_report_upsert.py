"""Tests for daily_reports upsert robustness (Bug 9)."""

import json
from dataclasses import dataclass
from datetime import date
from unittest.mock import MagicMock, patch

import pytest


@dataclass
class FakeDigestPayload:
    org_id: int
    total_projects: int
    correlations: list  # Should be excluded from metrics_json


def _mock_session_local(mock_session):
    """Patch database.db.SessionLocal (lazy-imported inside _upsert_db_record)."""
    return patch("database.db.SessionLocal", return_value=mock_session)


class TestUpsertDbRecord:
    def _call_upsert(self, payload, report_date=None):
        from reporting.storage import _upsert_db_record

        _upsert_db_record(
            report_date=report_date or date(2026, 4, 29),
            artifact_url="file:///tmp/report.html",
            payload=payload,
        )

    def test_upsert_db_record_succeeds_with_dataclass_payload(self):
        payload = FakeDigestPayload(org_id=1, total_projects=5, correlations=[])
        mock_session = MagicMock()

        with _mock_session_local(mock_session):
            self._call_upsert(payload)

        mock_session.execute.assert_called_once()
        mock_session.commit.assert_called_once()

    def test_upsert_db_record_excludes_correlations(self):
        payload = FakeDigestPayload(org_id=1, total_projects=5, correlations=[{"a": "b"}])
        mock_session = MagicMock()
        captured_args = {}

        def capture_execute(sql, params):
            captured_args.update(params)

        mock_session.execute.side_effect = capture_execute

        with _mock_session_local(mock_session):
            self._call_upsert(payload)

        metrics = json.loads(captured_args.get("metrics_json", "{}"))
        assert "correlations" not in metrics
        assert metrics.get("total_projects") == 5

    def test_upsert_db_record_handles_non_dataclass_dict_payload(self):
        payload = {"org_id": 1, "total_projects": 3}
        mock_session = MagicMock()

        with _mock_session_local(mock_session):
            self._call_upsert(payload)

        mock_session.execute.assert_called_once()
        args = mock_session.execute.call_args[0][1]
        metrics = json.loads(args["metrics_json"])
        assert metrics.get("total_projects") == 3

    def test_upsert_db_record_handles_non_dataclass_non_dict_payload(self):
        """A plain string payload should fall back to empty metrics, no crash."""
        payload = "not a dataclass"
        mock_session = MagicMock()

        with _mock_session_local(mock_session):
            self._call_upsert(payload)  # Should not raise

        mock_session.execute.assert_called_once()
        args = mock_session.execute.call_args[0][1]
        assert json.loads(args["metrics_json"]) == {}

    def test_upsert_db_record_handles_session_execute_error(self):
        """DB error should be logged but not propagated."""
        payload = FakeDigestPayload(org_id=1, total_projects=1, correlations=[])
        mock_session = MagicMock()
        mock_session.execute.side_effect = RuntimeError("DB down")

        with _mock_session_local(mock_session):
            # Should not raise
            self._call_upsert(payload)

    def test_upsert_db_record_handles_asdict_error(self):
        """Unexpected asdict failure should fall back to empty metrics."""
        payload = FakeDigestPayload(org_id=1, total_projects=1, correlations=[])
        mock_session = MagicMock()

        with (
            patch("reporting.storage.asdict", side_effect=RuntimeError("asdict error")),
            _mock_session_local(mock_session),
        ):
            self._call_upsert(payload)  # Should not raise

        args = mock_session.execute.call_args[0][1]
        assert json.loads(args["metrics_json"]) == {}

    def test_upsert_commits_and_closes_session(self):
        payload = FakeDigestPayload(org_id=1, total_projects=1, correlations=[])
        mock_session = MagicMock()

        with _mock_session_local(mock_session):
            self._call_upsert(payload)

        mock_session.commit.assert_called_once()
        mock_session.close.assert_called_once()
