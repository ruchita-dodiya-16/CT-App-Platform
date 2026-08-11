from __future__ import annotations

from linkers.ast_linker import _safe_event_time as ast_safe_event_time
from linkers.change_edge_linker import _safe_event_time as change_safe_event_time
from linkers.decision_linker import _safe_event_time as decision_safe_event_time
from linkers.intel_overlay_linker import _safe_event_time as intel_safe_event_time
from linkers.policy_match_linker import _safe_event_time as policy_safe_event_time
from linkers.threat_linker import _safe_event_time as threat_safe_event_time


def test_safe_event_time_converts_epoch_millis_to_iso8601() -> None:
    event_ms = 1779182040813

    values = [
        change_safe_event_time(event_ms),
        threat_safe_event_time(event_ms),
        policy_safe_event_time(event_ms),
        decision_safe_event_time(event_ms),
        intel_safe_event_time(event_ms),
        ast_safe_event_time(event_ms),
    ]

    for value in values:
        assert value.startswith("2026-05-19T")
        assert value.endswith("+00:00")
