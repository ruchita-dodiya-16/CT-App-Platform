"""Comprehensive T4 watchdog + auto-revert production-readiness tests.

Fills coverage gaps NOT already in test_watchdog.py or test_ops.py.
No network, no real GitHub, no new env vars.  ~20 tests.
"""

from __future__ import annotations

import json
import os
from unittest.mock import MagicMock, patch

import pytest

from project_analysis.Auto.watchdog.auto_revert import AutoRevert
from project_analysis.Auto.watchdog.models import (
    MonitorResult,
    MonitorStatus,
    WatchdogDecision,
    WatchdogIncident,
    WatchdogPolicy,
    WatchdogVerdict,
    WatchdogWindow,
)
from project_analysis.Auto.watchdog.monitor import WatchdogMonitor
from project_analysis.Auto.watchdog.persistence import (
    InMemoryWatchdogPersistence,
    WatchdogPersistence,
)
from project_analysis.Auto.watchdog.service import WatchdogService

# ── Helpers ────────────────────────────────────────────────────────────


class _FakeMonitor(WatchdogMonitor):
    def __init__(self, name_val: str, status_val: MonitorStatus) -> None:
        self._name = name_val
        self._status = status_val

    @property
    def name(self) -> str:
        return self._name

    def check(self, window: WatchdogWindow) -> MonitorResult:
        return MonitorResult(monitor_name=self._name, status=self._status)


class _RaisingMonitor(WatchdogMonitor):
    """Monitor that always raises — used to test exception isolation."""

    def __init__(self, name_val: str) -> None:
        self._name = name_val

    @property
    def name(self) -> str:
        return self._name

    def check(self, window: WatchdogWindow) -> MonitorResult:
        raise RuntimeError("monitor boom")


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self._t = start

    def __call__(self) -> float:
        return self._t

    def advance(self, s: float) -> None:
        self._t += s


def _window(**overrides) -> WatchdogWindow:
    defaults = dict(
        pr_number=42,
        head_sha="abc123",
        branch="autofix/finding_1",
        finding_id="finding_1",
        project_id=1,
        policy=WatchdogPolicy(window_seconds=10, poll_interval_seconds=2),
    )
    defaults.update(overrides)
    return WatchdogWindow(**defaults)


def _verdict(window_id: str = "w1") -> WatchdogVerdict:
    return WatchdogVerdict(
        window_id=window_id,
        decision=WatchdogDecision.AUTO_REVERTED,
        reason="CI failed",
        results=(
            MonitorResult(
                monitor_name="ci_status",
                status=MonitorStatus.RED,
                detail="failure",
            ),
        ),
    )


def _build_service(monitors, policy=None):
    store = InMemoryWatchdogPersistence()
    clk = _FakeClock()
    client = MagicMock()
    ar = AutoRevert(client, store)
    svc = WatchdogService(
        monitors=monitors,
        auto_revert=ar,
        persistence=store,
        clock_fn=clk,
        sleep_fn=lambda _: clk.advance(2),
    )
    return svc, store, client


# ═══════════════════════════════════════════════════════════════════════
#  1. AutoRevert safety — branch guard + dry-run
# ═══════════════════════════════════════════════════════════════════════


class TestAutoRevertSafety:
    def test_rejects_main_branch(self) -> None:
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(MagicMock(), store)
        w = _window(branch="main")
        incident = ar.revert(w, _verdict(w.window_id))
        assert incident.revert_status == "revert_failed"
        assert "main" in incident.revert_error

    def test_rejects_develop_branch(self) -> None:
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(MagicMock(), store)
        w = _window(branch="develop")
        incident = ar.revert(w, _verdict(w.window_id))
        assert incident.revert_status == "revert_failed"
        assert "develop" in incident.revert_error

    def test_rejects_empty_branch(self) -> None:
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(MagicMock(), store)
        w = _window(branch="")
        incident = ar.revert(w, _verdict(w.window_id))
        assert incident.revert_status == "revert_failed"
        assert "autofix/*" in incident.revert_error

    def test_dry_run_persists_dry_run_skipped(self) -> None:
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(MagicMock(), store, dry_run=True)
        w = _window()
        incident = ar.revert(w, _verdict(w.window_id))
        assert incident.revert_status == "dry_run_skipped"
        saved = store.list_incidents(w.project_id)
        assert len(saved) == 1
        assert saved[0].revert_status == "dry_run_skipped"

    def test_dry_run_incident_json_serializable(self) -> None:
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(MagicMock(), store, dry_run=True)
        w = _window()
        incident = ar.revert(w, _verdict(w.window_id))
        raw = json.dumps(incident.to_dict())
        roundtrip = json.loads(raw)
        assert roundtrip["revert_status"] == "dry_run_skipped"
        assert roundtrip["verdict"] is not None


# ═══════════════════════════════════════════════════════════════════════
#  2. Multiple monitors — mixed required / optional status
# ═══════════════════════════════════════════════════════════════════════


class TestMultipleMonitorsMixedStatus:
    def test_required_green_optional_red_mark_mergeable(self) -> None:
        policy = WatchdogPolicy(
            window_seconds=10,
            poll_interval_seconds=2,
            required_monitors=("ci_status",),
            optional_monitors=("static_recheck",),
        )
        svc, *_ = _build_service(
            [
                _FakeMonitor("ci_status", MonitorStatus.GREEN),
                _FakeMonitor("static_recheck", MonitorStatus.RED),
            ]
        )
        verdict = svc.start_window(_window(policy=policy))
        assert verdict.decision == WatchdogDecision.MARK_MERGEABLE

    def test_required_red_optional_green_auto_reverted(self) -> None:
        policy = WatchdogPolicy(
            window_seconds=10,
            poll_interval_seconds=2,
            required_monitors=("ci_status",),
            optional_monitors=("static_recheck",),
            revert_on_first_red=True,
        )
        svc, *_ = _build_service(
            [
                _FakeMonitor("ci_status", MonitorStatus.RED),
                _FakeMonitor("static_recheck", MonitorStatus.GREEN),
            ]
        )
        verdict = svc.start_window(_window(policy=policy))
        assert verdict.decision == WatchdogDecision.AUTO_REVERTED

    def test_two_required_one_green_one_pending_waits(self) -> None:
        """Per-tick _evaluate returns None (wait) → window expires."""
        policy = WatchdogPolicy(
            window_seconds=4,
            poll_interval_seconds=2,
            required_monitors=("ci_status", "static_recheck"),
            optional_monitors=(),
        )
        svc, *_ = _build_service(
            [
                _FakeMonitor("ci_status", MonitorStatus.GREEN),
                _FakeMonitor("static_recheck", MonitorStatus.PENDING),
            ]
        )
        verdict = svc.start_window(_window(policy=policy))
        assert verdict.decision == WatchdogDecision.EXPIRED_UNKNOWN_HOLDING

    def test_two_required_both_green_mark_mergeable(self) -> None:
        policy = WatchdogPolicy(
            window_seconds=10,
            poll_interval_seconds=2,
            required_monitors=("ci_status", "static_recheck"),
            optional_monitors=(),
        )
        svc, *_ = _build_service(
            [
                _FakeMonitor("ci_status", MonitorStatus.GREEN),
                _FakeMonitor("static_recheck", MonitorStatus.GREEN),
            ]
        )
        verdict = svc.start_window(_window(policy=policy))
        assert verdict.decision == WatchdogDecision.MARK_MERGEABLE


# ═══════════════════════════════════════════════════════════════════════
#  3. Monitor exception isolation
# ═══════════════════════════════════════════════════════════════════════


class TestMonitorExceptionIsolation:
    def test_raising_monitor_yields_unknown_result(self) -> None:
        policy = WatchdogPolicy(
            window_seconds=4,
            poll_interval_seconds=2,
            required_monitors=("bad_monitor", "ci_status"),
            optional_monitors=(),
        )
        store = InMemoryWatchdogPersistence()
        clk = _FakeClock()
        ar = AutoRevert(MagicMock(), store)
        svc = WatchdogService(
            monitors=[_RaisingMonitor("bad_monitor"), _FakeMonitor("ci_status", MonitorStatus.GREEN)],
            auto_revert=ar,
            persistence=store,
            clock_fn=clk,
            sleep_fn=lambda _: clk.advance(2),
        )
        verdict = svc.start_window(_window(policy=policy))
        assert verdict.decision == WatchdogDecision.EXPIRED_UNKNOWN_HOLDING
        unknown = [r for r in verdict.results if r.monitor_name == "bad_monitor"]
        assert len(unknown) == 1
        assert unknown[0].status == MonitorStatus.UNKNOWN

    def test_working_monitor_still_recorded_alongside_failure(self) -> None:
        policy = WatchdogPolicy(
            window_seconds=4,
            poll_interval_seconds=2,
            required_monitors=("bad_monitor",),
            optional_monitors=("ci_status",),
        )
        store = InMemoryWatchdogPersistence()
        clk = _FakeClock()
        ar = AutoRevert(MagicMock(), store)
        svc = WatchdogService(
            monitors=[_RaisingMonitor("bad_monitor"), _FakeMonitor("ci_status", MonitorStatus.GREEN)],
            auto_revert=ar,
            persistence=store,
            clock_fn=clk,
            sleep_fn=lambda _: clk.advance(2),
        )
        verdict = svc.start_window(_window(policy=policy))
        green = [r for r in verdict.results if r.monitor_name == "ci_status"]
        assert len(green) == 1
        assert green[0].status == MonitorStatus.GREEN


# ═══════════════════════════════════════════════════════════════════════
#  4. Persistence failure
# ═══════════════════════════════════════════════════════════════════════


class TestPersistenceFailure:
    def test_save_incident_raises_propagates_from_revert(self) -> None:
        store = MagicMock(spec=WatchdogPersistence)
        store.save_incident.side_effect = IOError("disk full")
        ar = AutoRevert(MagicMock(), store)
        w = _window()
        with pytest.raises(IOError, match="disk full"):
            ar.revert(w, _verdict(w.window_id))

    def test_save_window_raises_propagates_from_service(self) -> None:
        store = MagicMock(spec=WatchdogPersistence)
        store.save_window.side_effect = IOError("disk full")
        ar = AutoRevert(MagicMock(), store)
        svc = WatchdogService(monitors=[], auto_revert=ar, persistence=store)
        with pytest.raises(IOError, match="disk full"):
            svc.start_window(_window())

    def test_incident_constructed_before_failed_save(self) -> None:
        """The incident object exists even when persistence blows up."""
        captured: dict = {}

        class _FailOnSave(InMemoryWatchdogPersistence):
            def save_incident(self, incident: WatchdogIncident) -> None:
                captured["incident"] = incident
                raise IOError("disk full")

        store = _FailOnSave()
        ar = AutoRevert(MagicMock(), store, dry_run=True)
        w = _window()
        with pytest.raises(IOError):
            ar.revert(w, _verdict(w.window_id))
        assert "incident" in captured
        assert captured["incident"].revert_status == "dry_run_skipped"
        assert captured["incident"].window_id == w.window_id


# ═══════════════════════════════════════════════════════════════════════
#  5. Watchdog never auto-merges
# ═══════════════════════════════════════════════════════════════════════


class TestWatchdogNeverAutoMerges:
    def test_no_merge_decision_exists(self) -> None:
        values = {d.value for d in WatchdogDecision}
        for forbidden in ("auto_merged", "merge", "merged"):
            assert forbidden not in values, f"WatchdogDecision must never include {forbidden!r}"

    def test_mark_mergeable_makes_zero_github_calls(self) -> None:
        client = MagicMock()
        store = InMemoryWatchdogPersistence()
        clk = _FakeClock()
        ar = AutoRevert(client, store)
        svc = WatchdogService(
            monitors=[_FakeMonitor("ci_status", MonitorStatus.GREEN)],
            auto_revert=ar,
            persistence=store,
            clock_fn=clk,
            sleep_fn=lambda _: clk.advance(2),
        )
        policy = WatchdogPolicy(
            window_seconds=10,
            poll_interval_seconds=2,
            required_monitors=("ci_status",),
        )
        verdict = svc.start_window(_window(policy=policy))
        assert verdict.decision == WatchdogDecision.MARK_MERGEABLE
        assert not client.method_calls, "MARK_MERGEABLE must never call the GitHub client"


# ═══════════════════════════════════════════════════════════════════════
#  6. Engine integration — Tier 2/3 don't start watchdog
# ═══════════════════════════════════════════════════════════════════════


class TestEngineTierWatchdogGuard:
    def test_tier2_unapplied_does_not_start_watchdog(self) -> None:
        from project_analysis.Auto.engine import AutoFixEngine
        from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, github_client=MagicMock())
        recorder = StageRecorder(enabled=True)
        git_meta = {
            "apply_status": "tier2_approved_apply_guard_failed",
            "branch": "autofix/f1",
        }
        with engine.with_stage_recording(recorder):
            with patch.dict(os.environ, {"AUTOFIX_ENABLE_WATCHDOG": "1"}, clear=False):
                engine._sr_finish_watchdog(git_meta=git_meta)
        wd = [s for s in recorder.get_results() if s.stage_name == "watchdog"]
        assert len(wd) == 1
        assert wd[0].metadata["watchdog_status"] != "watching"

    def test_tier3_source_missing_produces_no_watchdog_window(self) -> None:
        from project_analysis.Auto.engine import AutoFixEngine
        from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        recorder = StageRecorder(enabled=True)
        with engine.with_stage_recording(recorder):
            with patch.dict(os.environ, {"AUTOFIX_ENABLE_WATCHDOG": "1"}, clear=False):
                engine._sr_finish_watchdog()
        wd = [s for s in recorder.get_results() if s.stage_name == "watchdog"]
        assert len(wd) == 1
        assert wd[0].metadata["watchdog_window_id"] is None


# ═══════════════════════════════════════════════════════════════════════
#  7. WatchdogIncident serialization
# ═══════════════════════════════════════════════════════════════════════


class TestWatchdogIncidentSerialization:
    def test_dry_run_skipped_serializes_correctly(self) -> None:
        incident = WatchdogIncident(
            window_id="w1",
            pr_number=42,
            head_sha="abc123",
            branch="autofix/finding_1",
            revert_status="dry_run_skipped",
        )
        raw = json.dumps(incident.to_dict())
        parsed = json.loads(raw)
        assert parsed["revert_status"] == "dry_run_skipped"
        assert parsed["verdict"] is None

    def test_incident_with_nested_verdict_serializes(self) -> None:
        verdict = WatchdogVerdict(
            window_id="w1",
            decision=WatchdogDecision.AUTO_REVERTED,
            reason="CI red",
            results=(
                MonitorResult(
                    monitor_name="ci_status",
                    status=MonitorStatus.RED,
                    detail="failure",
                ),
            ),
        )
        incident = WatchdogIncident(
            window_id="w1",
            pr_number=42,
            verdict=verdict,
            revert_status="completed",
        )
        raw = json.dumps(incident.to_dict())
        parsed = json.loads(raw)
        assert parsed["verdict"]["decision"] == "auto_reverted"
        assert len(parsed["verdict"]["results"]) == 1
        assert parsed["verdict"]["results"][0]["status"] == "red"
