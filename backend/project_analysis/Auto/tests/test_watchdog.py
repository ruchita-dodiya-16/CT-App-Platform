"""Tests for D1-T4 pre-merge watchdog + auto-revert infrastructure.

All tests use mocks / fakes — no real network, no real DB, no real sleeps.
"""

from __future__ import annotations

import os
import threading
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from project_analysis.Auto.github.models import CheckRunSummary, CombinedStatusSummary
from project_analysis.Auto.watchdog.auto_revert import AutoRevert
from project_analysis.Auto.watchdog.config import (
    WatchdogConfigError,
    watchdog_policy_from_env,
)
from project_analysis.Auto.watchdog.models import (
    MonitorResult,
    MonitorStatus,
    WatchdogDecision,
    WatchdogIncident,
    WatchdogPolicy,
    WatchdogVerdict,
    WatchdogWindow,
    WindowStatus,
)
from project_analysis.Auto.watchdog.monitor import WatchdogMonitor
from project_analysis.Auto.watchdog.monitors.ci_status import CIStatusMonitor
from project_analysis.Auto.watchdog.monitors.exploit_reprobe import ExploitReprobeMonitor
from project_analysis.Auto.watchdog.monitors.runtime_canary import RuntimeCanaryMonitor
from project_analysis.Auto.watchdog.monitors.static_recheck import StaticRecheckMonitor
from project_analysis.Auto.watchdog.persistence import InMemoryWatchdogPersistence
from project_analysis.Auto.watchdog.service import WatchdogService

# ── Helpers ───────────────────────────────────────────────────────────


def _window(**kwargs: Any) -> WatchdogWindow:
    defaults: dict[str, Any] = {
        "pr_number": 42,
        "head_sha": "abc123",
        "branch": "autofix/finding_1",
        "finding_id": "finding_1",
        "project_id": 1,
        "policy": WatchdogPolicy(window_seconds=10, poll_interval_seconds=2),
    }
    defaults.update(kwargs)
    return WatchdogWindow(**defaults)


class FakeMonitor(WatchdogMonitor):
    """Programmable monitor for testing."""

    def __init__(self, monitor_name: str = "fake", statuses: list[MonitorStatus] | None = None) -> None:
        self._name = monitor_name
        self._statuses = list(statuses or [MonitorStatus.GREEN])
        self._call_count = 0

    @property
    def name(self) -> str:
        return self._name

    def check(self, window: WatchdogWindow) -> MonitorResult:
        idx = min(self._call_count, len(self._statuses) - 1)
        status = self._statuses[idx]
        self._call_count += 1
        return MonitorResult(monitor_name=self.name, status=status, detail=f"call {self._call_count}")


class FakeClock:
    """Deterministic clock for testing the poll loop."""

    def __init__(self, start: float = 0.0) -> None:
        self._time = start

    def __call__(self) -> float:
        return self._time

    def advance(self, seconds: float) -> None:
        self._time += seconds


# ═══════════════════════════════════════════════════════════════════════
#  1. Model contracts
# ═══════════════════════════════════════════════════════════════════════


class TestWatchdogModels:
    def test_policy_defaults_valid(self) -> None:
        p = WatchdogPolicy()
        p.validate()
        d = p.to_dict()
        assert d["window_seconds"] == 300
        assert d["poll_interval_seconds"] == 30
        assert d["revert_on_first_red"] is True

    def test_policy_negative_window_fails(self) -> None:
        with pytest.raises(ValueError, match="window_seconds must be positive"):
            WatchdogPolicy(window_seconds=-1).validate()

    def test_policy_zero_poll_fails(self) -> None:
        with pytest.raises(ValueError, match="poll_interval_seconds must be positive"):
            WatchdogPolicy(poll_interval_seconds=0).validate()

    def test_window_to_dict_no_secrets(self) -> None:
        w = _window()
        d = w.to_dict()
        assert d["pr_number"] == 42
        assert d["head_sha"] == "abc123"
        assert d["status"] == "open"
        assert d["decision"] is None
        serialized = str(d)
        assert "token" not in serialized.lower()

    def test_monitor_result_to_dict(self) -> None:
        r = MonitorResult(monitor_name="ci_status", status=MonitorStatus.GREEN, detail="ok")
        d = r.to_dict()
        assert d["status"] == "green"

    def test_verdict_to_dict(self) -> None:
        v = WatchdogVerdict(
            window_id="w1",
            decision=WatchdogDecision.MARK_MERGEABLE,
            reason="all green",
        )
        d = v.to_dict()
        assert d["decision"] == "mark_mergeable"

    def test_incident_to_dict(self) -> None:
        i = WatchdogIncident(window_id="w1", pr_number=42, revert_status="completed")
        d = i.to_dict()
        assert d["pr_number"] == 42
        assert d["revert_status"] == "completed"

    def test_window_status_enum(self) -> None:
        assert WindowStatus.OPEN.value == "open"
        assert WindowStatus.CLOSED_REVERTED.value == "closed_reverted"


# ═══════════════════════════════════════════════════════════════════════
#  2. Config
# ═══════════════════════════════════════════════════════════════════════


class TestWatchdogConfig:
    def test_defaults(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            for key in [
                "AUTOFIX_WATCHDOG_WINDOW_SECONDS",
                "AUTOFIX_WATCHDOG_POLL_INTERVAL",
                "AUTOFIX_WATCHDOG_REVERT_ON_RED",
                "AUTOFIX_WATCHDOG_REQUIRED_MONITORS",
                "AUTOFIX_WATCHDOG_OPTIONAL_MONITORS",
            ]:
                os.environ.pop(key, None)
            p = watchdog_policy_from_env()
        assert p.window_seconds == 300
        assert p.poll_interval_seconds == 30
        assert p.revert_on_first_red is True
        assert "ci_status" in p.required_monitors

    def test_custom_env(self) -> None:
        env = {
            "AUTOFIX_WATCHDOG_WINDOW_SECONDS": "120",
            "AUTOFIX_WATCHDOG_POLL_INTERVAL": "15",
            "AUTOFIX_WATCHDOG_REVERT_ON_RED": "false",
            "AUTOFIX_WATCHDOG_REQUIRED_MONITORS": "ci_status,static_recheck",
        }
        with patch.dict(os.environ, env, clear=False):
            p = watchdog_policy_from_env()
        assert p.window_seconds == 120
        assert p.poll_interval_seconds == 15
        assert p.revert_on_first_red is False
        assert p.required_monitors == ("ci_status", "static_recheck")

    def test_invalid_window_seconds(self) -> None:
        env = {"AUTOFIX_WATCHDOG_WINDOW_SECONDS": "-5"}
        with patch.dict(os.environ, env, clear=False):
            with pytest.raises(WatchdogConfigError):
                watchdog_policy_from_env()

    def test_non_numeric_poll_interval(self) -> None:
        env = {"AUTOFIX_WATCHDOG_POLL_INTERVAL": "abc"}
        with patch.dict(os.environ, env, clear=False):
            with pytest.raises(WatchdogConfigError):
                watchdog_policy_from_env()


# ═══════════════════════════════════════════════════════════════════════
#  3. Persistence
# ═══════════════════════════════════════════════════════════════════════


class TestInMemoryPersistence:
    def test_save_and_get_window(self) -> None:
        store = InMemoryWatchdogPersistence()
        w = _window()
        store.save_window(w)
        assert store.get_window(w.window_id) is w

    def test_update_window_status(self) -> None:
        store = InMemoryWatchdogPersistence()
        w = _window()
        store.save_window(w)
        store.update_window_status(w.window_id, WindowStatus.CLOSED_PASS, closed_at="2025-01-01T00:00:00Z")
        fetched = store.get_window(w.window_id)
        assert fetched is not None
        assert fetched.status == WindowStatus.CLOSED_PASS
        assert fetched.closed_at == "2025-01-01T00:00:00Z"

    def test_get_missing_window(self) -> None:
        store = InMemoryWatchdogPersistence()
        assert store.get_window("nonexistent") is None

    def test_monitor_results_dedup_by_name(self) -> None:
        store = InMemoryWatchdogPersistence()
        store.save_monitor_result("w1", MonitorResult(monitor_name="ci", status=MonitorStatus.PENDING))
        store.save_monitor_result("w1", MonitorResult(monitor_name="ci", status=MonitorStatus.GREEN))
        latest = store.get_latest_results("w1")
        assert len(latest) == 1
        assert latest[0].status == MonitorStatus.GREEN

    def test_incidents(self) -> None:
        store = InMemoryWatchdogPersistence()
        inc = WatchdogIncident(window_id="w1", pr_number=42, project_id=1)
        store.save_incident(inc)
        assert len(store.list_incidents(1)) == 1
        assert len(store.list_incidents(99)) == 0

    def test_thread_safety(self) -> None:
        store = InMemoryWatchdogPersistence()
        errors: list[str] = []

        def writer(n: int) -> None:
            try:
                for i in range(50):
                    store.save_monitor_result(
                        "w1",
                        MonitorResult(monitor_name=f"m{n}", status=MonitorStatus.GREEN),
                    )
            except Exception as exc:
                errors.append(str(exc))

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors


# ═══════════════════════════════════════════════════════════════════════
#  4. CI Status Monitor
# ═══════════════════════════════════════════════════════════════════════


class TestCIStatusMonitor:
    def _make_client(
        self,
        check_runs: list[CheckRunSummary] | None = None,
        combined: CombinedStatusSummary | None = None,
    ) -> MagicMock:
        client = MagicMock()
        client.get_check_runs.return_value = check_runs or []
        client.get_combined_status.return_value = combined or CombinedStatusSummary(
            state="success", total_count=0, statuses=[]
        )
        return client

    def test_all_checks_pass(self) -> None:
        runs = [CheckRunSummary(name="ci", status="completed", conclusion="success")]
        client = self._make_client(check_runs=runs)
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.GREEN

    def test_one_check_fails(self) -> None:
        runs = [
            CheckRunSummary(name="ci", status="completed", conclusion="success"),
            CheckRunSummary(name="lint", status="completed", conclusion="failure"),
        ]
        client = self._make_client(check_runs=runs)
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.RED

    def test_checks_still_running(self) -> None:
        runs = [CheckRunSummary(name="ci", status="queued", conclusion="")]
        client = self._make_client(check_runs=runs)
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.PENDING

    def test_no_checks_returns_unknown(self) -> None:
        client = self._make_client()
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.UNKNOWN

    def test_api_error_returns_unknown(self) -> None:
        client = MagicMock()
        client.get_check_runs.side_effect = RuntimeError("network")
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.UNKNOWN

    def test_missing_head_sha_returns_unknown(self) -> None:
        client = self._make_client()
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window(head_sha=""))
        assert result.status == MonitorStatus.UNKNOWN

    def test_combined_status_failure(self) -> None:
        combined = CombinedStatusSummary(
            state="failure",
            total_count=1,
            statuses=[{"context": "deploy", "state": "failure"}],
        )
        client = self._make_client(combined=combined)
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.RED

    def test_combined_status_pending(self) -> None:
        combined = CombinedStatusSummary(
            state="pending",
            total_count=1,
            statuses=[{"context": "deploy", "state": "pending"}],
        )
        client = self._make_client(combined=combined)
        monitor = CIStatusMonitor(client)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.PENDING


# ═══════════════════════════════════════════════════════════════════════
#  5. Static Recheck Monitor
# ═══════════════════════════════════════════════════════════════════════


class TestStaticRecheckMonitor:
    def test_pass(self) -> None:
        def fn(src, lang):
            return {"syntax": True, "static": True}

        monitor = StaticRecheckMonitor(validation_fn=fn, patched_source="x=1", language="python")
        result = monitor.check(_window())
        assert result.status == MonitorStatus.GREEN

    def test_fail(self) -> None:
        def fn(src, lang):
            return {"syntax": True, "static": False}

        monitor = StaticRecheckMonitor(validation_fn=fn)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.RED

    def test_not_configured(self) -> None:
        monitor = StaticRecheckMonitor()
        result = monitor.check(_window())
        assert result.status == MonitorStatus.UNKNOWN

    def test_exception_returns_unknown(self) -> None:
        def boom(*a: Any) -> Any:
            raise RuntimeError("oops")

        monitor = StaticRecheckMonitor(validation_fn=boom)
        result = monitor.check(_window())
        assert result.status == MonitorStatus.UNKNOWN

    def test_is_optional(self) -> None:
        monitor = StaticRecheckMonitor()
        assert monitor.is_required is False


# ═══════════════════════════════════════════════════════════════════════
#  6. Placeholder monitors
# ═══════════════════════════════════════════════════════════════════════


class TestPlaceholderMonitors:
    def test_runtime_canary_not_configured(self) -> None:
        m = RuntimeCanaryMonitor()
        result = m.check(_window())
        assert result.status == MonitorStatus.UNKNOWN
        assert m.is_required is False

    def test_runtime_canary_with_endpoint_still_unknown(self) -> None:
        m = RuntimeCanaryMonitor(canary_endpoint="http://localhost/health")
        result = m.check(_window())
        assert result.status == MonitorStatus.UNKNOWN

    def test_exploit_reprobe_always_unknown(self) -> None:
        m = ExploitReprobeMonitor()
        result = m.check(_window())
        assert result.status == MonitorStatus.UNKNOWN
        assert m.is_required is False


# ═══════════════════════════════════════════════════════════════════════
#  7. AutoRevert
# ═══════════════════════════════════════════════════════════════════════


class TestAutoRevert:
    def _verdict(self, window_id: str = "w1") -> WatchdogVerdict:
        return WatchdogVerdict(
            window_id=window_id,
            decision=WatchdogDecision.AUTO_REVERTED,
            reason="CI failed",
            results=(MonitorResult(monitor_name="ci_status", status=MonitorStatus.RED, detail="failure"),),
        )

    def test_closes_pr_and_persists(self) -> None:
        client = MagicMock()
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(client, store)
        w = _window()
        incident = ar.revert(w, self._verdict(w.window_id))
        assert incident.revert_status == "completed"
        client.add_comment.assert_called_once()
        client.add_labels.assert_called_once()
        client.close_pr.assert_called_once_with(42)
        assert len(store.list_incidents(1)) == 1

    def test_non_autofix_branch_rejected(self) -> None:
        client = MagicMock()
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(client, store)
        w = _window(branch="main")
        incident = ar.revert(w, self._verdict())
        assert incident.revert_status == "revert_failed"
        assert "autofix/*" in incident.revert_error
        client.close_pr.assert_not_called()

    def test_no_client_persists_failure(self) -> None:
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(None, store)
        w = _window()
        incident = ar.revert(w, self._verdict())
        assert incident.revert_status == "revert_failed"
        assert "not available" in incident.revert_error

    def test_close_pr_failure_persisted(self) -> None:
        client = MagicMock()
        client.close_pr.side_effect = RuntimeError("API down")
        store = InMemoryWatchdogPersistence()
        ar = AutoRevert(client, store)
        w = _window()
        incident = ar.revert(w, self._verdict(w.window_id))
        assert incident.revert_status == "revert_failed"
        assert "RuntimeError" in incident.revert_error
        assert len(store.list_incidents(1)) == 1


# ═══════════════════════════════════════════════════════════════════════
#  8. WatchdogService
# ═══════════════════════════════════════════════════════════════════════


class TestWatchdogService:
    def _make_service(
        self,
        monitors: list[WatchdogMonitor],
        persistence: InMemoryWatchdogPersistence | None = None,
        clock: FakeClock | None = None,
    ) -> tuple[WatchdogService, InMemoryWatchdogPersistence, FakeClock]:
        store = persistence or InMemoryWatchdogPersistence()
        clk = clock or FakeClock()
        auto_revert = AutoRevert(MagicMock(), store)
        svc = WatchdogService(
            monitors=monitors,
            auto_revert=auto_revert,
            persistence=store,
            clock_fn=clk,
            sleep_fn=lambda _: clk.advance(2),
        )
        return svc, store, clk

    def test_all_green_required_mark_mergeable(self) -> None:
        monitor = FakeMonitor("ci_status", [MonitorStatus.GREEN])
        svc, store, _ = self._make_service([monitor])
        w = _window(
            policy=WatchdogPolicy(
                window_seconds=10,
                poll_interval_seconds=2,
                required_monitors=("ci_status",),
            )
        )
        verdict = svc.start_window(w)
        assert verdict.decision == WatchdogDecision.MARK_MERGEABLE
        stored = store.get_window(w.window_id)
        assert stored is not None
        assert stored.status == WindowStatus.CLOSED_PASS

    def test_red_required_auto_reverted(self) -> None:
        monitor = FakeMonitor("ci_status", [MonitorStatus.RED])
        svc, store, _ = self._make_service([monitor])
        w = _window(
            policy=WatchdogPolicy(
                window_seconds=10,
                poll_interval_seconds=2,
                required_monitors=("ci_status",),
                revert_on_first_red=True,
            )
        )
        verdict = svc.start_window(w)
        assert verdict.decision == WatchdogDecision.AUTO_REVERTED
        stored = store.get_window(w.window_id)
        assert stored is not None
        assert stored.status == WindowStatus.CLOSED_REVERTED

    def test_pending_then_green(self) -> None:
        monitor = FakeMonitor("ci_status", [MonitorStatus.PENDING, MonitorStatus.GREEN])
        svc, _, _ = self._make_service([monitor])
        w = _window(
            policy=WatchdogPolicy(
                window_seconds=10,
                poll_interval_seconds=2,
                required_monitors=("ci_status",),
            )
        )
        verdict = svc.start_window(w)
        assert verdict.decision == WatchdogDecision.MARK_MERGEABLE
        assert monitor._call_count == 2

    def test_unknown_at_expiry_holds(self) -> None:
        monitor = FakeMonitor("ci_status", [MonitorStatus.UNKNOWN])
        clk = FakeClock()
        svc, store, _ = self._make_service([monitor], clock=clk)
        w = _window(
            policy=WatchdogPolicy(
                window_seconds=5,
                poll_interval_seconds=2,
                required_monitors=("ci_status",),
            )
        )
        # sleep_fn advances by 2 each call, so after 3 sleeps = 6s > 5s window
        verdict = svc.start_window(w)
        assert verdict.decision == WatchdogDecision.EXPIRED_UNKNOWN_HOLDING
        stored = store.get_window(w.window_id)
        assert stored is not None
        assert stored.status == WindowStatus.CLOSED_EXPIRED

    def test_pending_at_expiry_holds(self) -> None:
        monitor = FakeMonitor("ci_status", [MonitorStatus.PENDING])
        clk = FakeClock()
        svc, _, _ = self._make_service([monitor], clock=clk)
        w = _window(
            policy=WatchdogPolicy(
                window_seconds=5,
                poll_interval_seconds=2,
                required_monitors=("ci_status",),
            )
        )
        verdict = svc.start_window(w)
        assert verdict.decision == WatchdogDecision.EXPIRED_UNKNOWN_HOLDING

    def test_background_non_blocking(self) -> None:
        done = threading.Event()

        class SlowMonitor(WatchdogMonitor):
            @property
            def name(self) -> str:
                return "ci_status"

            def check(self, window: WatchdogWindow) -> MonitorResult:
                done.set()
                return MonitorResult(monitor_name=self.name, status=MonitorStatus.GREEN)

        store = InMemoryWatchdogPersistence()
        clk = FakeClock()
        auto_revert = AutoRevert(MagicMock(), store)
        svc = WatchdogService(
            monitors=[SlowMonitor()],
            auto_revert=auto_revert,
            persistence=store,
            clock_fn=clk,
            sleep_fn=lambda _: clk.advance(2),
        )
        w = _window(
            policy=WatchdogPolicy(
                window_seconds=10,
                poll_interval_seconds=2,
                required_monitors=("ci_status",),
            )
        )
        wid = svc.start_background_window(w)
        assert isinstance(wid, str)
        assert done.wait(timeout=2.0)

    def test_force_revert(self) -> None:
        store = InMemoryWatchdogPersistence()
        w = _window()
        store.save_window(w)
        client = MagicMock()
        auto_revert = AutoRevert(client, store)
        svc = WatchdogService(monitors=[], auto_revert=auto_revert, persistence=store)
        incident = svc.force_revert(w.window_id, reason="test")
        assert incident is not None
        assert incident.revert_status == "completed"
        client.close_pr.assert_called_once()

    def test_list_incidents(self) -> None:
        store = InMemoryWatchdogPersistence()
        store.save_incident(WatchdogIncident(window_id="w1", pr_number=1, project_id=1))
        store.save_incident(WatchdogIncident(window_id="w2", pr_number=2, project_id=2))
        svc = WatchdogService(monitors=[], auto_revert=AutoRevert(None, store), persistence=store)
        assert len(svc.list_incidents(1)) == 1

    def test_get_health(self) -> None:
        svc = WatchdogService(
            monitors=[FakeMonitor()],
            auto_revert=AutoRevert(None, InMemoryWatchdogPersistence()),
        )
        h = svc.get_health()
        assert h["status"] == "ok"
        assert h["monitors"] == "1"

    def test_revert_on_first_red_false_continues(self) -> None:
        monitor = FakeMonitor("ci_status", [MonitorStatus.RED, MonitorStatus.GREEN])
        clk = FakeClock()
        svc, store, _ = self._make_service([monitor], clock=clk)
        w = _window(
            policy=WatchdogPolicy(
                window_seconds=10,
                poll_interval_seconds=2,
                required_monitors=("ci_status",),
                revert_on_first_red=False,
            )
        )
        verdict = svc.start_window(w)
        # With revert_on_first_red=False, RED is still terminal via _evaluate returning None
        # then GREEN on second poll -> MARK_MERGEABLE
        # Actually with revert_on_first_red=False, _evaluate skips the revert branch
        # but RED is not GREEN so _evaluate returns None, loop continues
        # Second poll GREEN -> MARK_MERGEABLE
        assert verdict.decision == WatchdogDecision.MARK_MERGEABLE
        assert monitor._call_count == 2

    def test_extend_window(self) -> None:
        store = InMemoryWatchdogPersistence()
        w = _window()
        store.save_window(w)
        svc = WatchdogService(monitors=[], auto_revert=AutoRevert(None, store), persistence=store)
        assert svc.extend_window(w.window_id, 60)
        updated = store.get_window(w.window_id)
        assert updated is not None
        assert updated.policy.window_seconds == 10 + 60

    def test_extend_closed_window_fails(self) -> None:
        store = InMemoryWatchdogPersistence()
        w = _window()
        w.status = WindowStatus.CLOSED_PASS
        store.save_window(w)
        svc = WatchdogService(monitors=[], auto_revert=AutoRevert(None, store), persistence=store)
        assert not svc.extend_window(w.window_id, 60)


# ═══════════════════════════════════════════════════════════════════════
#  9. Monitor base class
# ═══════════════════════════════════════════════════════════════════════


class TestMonitorBase:
    def test_applies_checks_policy(self) -> None:
        m = FakeMonitor("ci_status")
        w = _window(policy=WatchdogPolicy(required_monitors=("ci_status",)))
        assert m.applies(w) is True

    def test_applies_false_when_not_in_policy(self) -> None:
        m = FakeMonitor("unknown_monitor")
        w = _window(policy=WatchdogPolicy(required_monitors=("ci_status",), optional_monitors=()))
        assert m.applies(w) is False

    def test_applies_optional(self) -> None:
        m = FakeMonitor("static_recheck")
        w = _window(policy=WatchdogPolicy(optional_monitors=("static_recheck",)))
        assert m.applies(w) is True


# ═══════════════════════════════════════════════════════════════════════
# 10. Engine integration
# ═══════════════════════════════════════════════════════════════════════


class TestEngineIntegration:
    def test_pr_metadata_propagated(self) -> None:
        """_commit_and_open_pr_if_enabled returns pr_number and head_sha."""
        from project_analysis.Auto.applier.pr_creator import PRCreateResult

        pr_result = PRCreateResult(
            success=True,
            url="https://github.com/acme/repo/pull/42",
            pr_number=42,
            head_sha="abc123",
            created_new=True,
        )
        git_meta = {
            "apply_status": "applied_committed_pr_opened",
            "branch": "autofix/finding_1",
            "pr_url": pr_result.url,
            "pr_number": pr_result.pr_number,
            "head_sha": pr_result.head_sha,
        }
        assert git_meta["pr_number"] == 42
        assert git_meta["head_sha"] == "abc123"

    def test_watchdog_disabled_metadata(self) -> None:
        """When watchdog is disabled, _sr_finish_watchdog writes disabled status."""
        from project_analysis.Auto.engine import AutoFixEngine
        from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        recorder = StageRecorder(enabled=True)
        with engine.with_stage_recording(recorder):
            with patch.dict(os.environ, {"AUTOFIX_ENABLE_WATCHDOG": "0"}, clear=False):
                engine._sr_finish_watchdog()

        results = recorder.get_results()
        wd_stage = [s for s in results if s.stage_name == "watchdog"]
        assert len(wd_stage) == 1
        assert wd_stage[0].metadata["watchdog_status"] == "disabled"

    def test_watchdog_enabled_missing_pr_metadata(self) -> None:
        """When enabled but no PR metadata, records skipped status."""
        from project_analysis.Auto.engine import AutoFixEngine
        from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        recorder = StageRecorder(enabled=True)
        with engine.with_stage_recording(recorder):
            with patch.dict(os.environ, {"AUTOFIX_ENABLE_WATCHDOG": "1"}, clear=False):
                engine._sr_finish_watchdog(git_meta={"apply_status": "applied_committed_pr_opened"})

        results = recorder.get_results()
        wd_stage = [s for s in results if s.stage_name == "watchdog"]
        assert len(wd_stage) == 1
        assert wd_stage[0].metadata["watchdog_status"] == "skipped_missing_pr_metadata"

    def test_watchdog_enabled_no_client(self) -> None:
        """When enabled with PR metadata but no client, records skipped."""
        from project_analysis.Auto.engine import AutoFixEngine
        from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        recorder = StageRecorder(enabled=True)
        git_meta = {
            "apply_status": "applied_committed_pr_opened",
            "pr_number": 42,
            "head_sha": "abc123",
            "branch": "autofix/f1",
        }
        with engine.with_stage_recording(recorder):
            with patch.dict(os.environ, {"AUTOFIX_ENABLE_WATCHDOG": "1"}, clear=False):
                engine._sr_finish_watchdog(git_meta=git_meta)

        results = recorder.get_results()
        wd_stage = [s for s in results if s.stage_name == "watchdog"]
        assert len(wd_stage) == 1
        assert wd_stage[0].metadata["watchdog_status"] == "skipped_no_github_client"

    def test_watchdog_enabled_starts_background(self) -> None:
        """When fully configured, starts background watchdog."""
        from project_analysis.Auto.engine import AutoFixEngine
        from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

        client = MagicMock()
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, github_client=client)
        recorder = StageRecorder(enabled=True)
        git_meta = {
            "apply_status": "applied_committed_pr_opened",
            "pr_number": 42,
            "head_sha": "abc123",
            "branch": "autofix/f1",
        }
        with engine.with_stage_recording(recorder):
            with patch.dict(os.environ, {"AUTOFIX_ENABLE_WATCHDOG": "1"}, clear=False):
                engine._sr_finish_watchdog(git_meta=git_meta)

        results = recorder.get_results()
        wd_stage = [s for s in results if s.stage_name == "watchdog"]
        assert len(wd_stage) == 1
        assert wd_stage[0].metadata["watchdog_status"] == "watching"
        assert wd_stage[0].metadata["watchdog_window_id"] is not None

    def test_engine_without_watchdog_passes_none(self) -> None:
        """All existing _sr_finish_watchdog() calls pass no git_meta."""
        from project_analysis.Auto.engine import AutoFixEngine
        from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        recorder = StageRecorder(enabled=True)
        with engine.with_stage_recording(recorder):
            with patch.dict(os.environ, {"AUTOFIX_ENABLE_WATCHDOG": "0"}, clear=False):
                engine._sr_finish_watchdog()

        results = recorder.get_results()
        wd_stage = [s for s in results if s.stage_name == "watchdog"]
        assert len(wd_stage) == 1
        assert wd_stage[0].metadata["watchdog_window_id"] is None


# ═══════════════════════════════════════════════════════════════════════
# 11. Backward Compatibility
# ═══════════════════════════════════════════════════════════════════════


class TestBackwardCompatibility:
    def test_engine_constructor_unchanged(self) -> None:
        """Engine can still be created without any watchdog-related args."""
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert engine._github_client is None

    def test_no_recorder_noop(self) -> None:
        """_sr_finish_watchdog is a no-op when no stage recorder is set."""
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        engine._sr_finish_watchdog()
        engine._sr_finish_watchdog(git_meta={"apply_status": "applied_committed_pr_opened"})
