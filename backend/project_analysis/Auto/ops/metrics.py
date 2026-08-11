"""Internal metrics helpers for AutoFix operations.

Thread-safe counters and duration observers with cardinality guards.
No external dependencies -- purely in-process.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

_MAX_LABEL_CARDINALITY = 50
_SAFE_LABEL_NAMES = frozenset(
    {
        "tier",
        "pattern_id",
        "stage",
        "status",
        "strategy",
        "project_id",
        "language",
        "monitor_name",
        "decision",
    }
)


@dataclass
class AutoFixMetrics:
    """Thread-safe in-process metrics store."""

    _counters: dict[str, float] = field(default_factory=dict)
    _durations: dict[str, list[float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _label_sets: dict[str, set[str]] = field(default_factory=dict)

    def increment_counter(self, name: str, value: float = 1.0, labels: dict[str, str] | None = None) -> None:
        """Increment a named counter by *value*."""
        key = self._make_key(name, labels)
        if key is None:
            return
        with self._lock:
            self._counters[key] = self._counters.get(key, 0.0) + value

    def observe_duration(self, name: str, duration_ms: float, labels: dict[str, str] | None = None) -> None:
        """Record a duration observation in milliseconds."""
        key = self._make_key(name, labels)
        if key is None:
            return
        with self._lock:
            self._durations.setdefault(key, []).append(duration_ms)

    def get_snapshot(self) -> dict[str, Any]:
        """Return a serializable snapshot of all metrics (no secrets)."""
        with self._lock:
            return {
                "counters": dict(self._counters),
                "durations": {k: _duration_stats(v) for k, v in self._durations.items()},
            }

    def reset(self) -> None:
        """Clear all metrics."""
        with self._lock:
            self._counters.clear()
            self._durations.clear()
            self._label_sets.clear()

    def _make_key(self, name: str, labels: dict[str, str] | None) -> str | None:
        if labels:
            for lk in labels:
                if lk not in _SAFE_LABEL_NAMES:
                    return None
            label_str = ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
            composite = f"{name}{{{label_str}}}"
            with self._lock:
                s = self._label_sets.setdefault(name, set())
                if len(s) >= _MAX_LABEL_CARDINALITY and composite not in s:
                    return None
                s.add(composite)
            return composite
        return name


def _duration_stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0}
    s = sorted(values)
    return {
        "count": len(s),
        "min_ms": round(s[0], 2),
        "max_ms": round(s[-1], 2),
        "mean_ms": round(sum(s) / len(s), 2),
        "p50_ms": round(s[len(s) // 2], 2),
        "p95_ms": round(s[int(len(s) * 0.95)], 2) if len(s) >= 2 else round(s[-1], 2),
    }


_metrics = AutoFixMetrics()


def get_metrics() -> AutoFixMetrics:
    """Return the module-level singleton metrics instance."""
    return _metrics


def record_metric(name: str, value: float = 1.0, labels: dict[str, str] | None = None) -> None:
    """Convenience: increment a counter on the global instance."""
    _metrics.increment_counter(name, value, labels)


def increment_counter(name: str, labels: dict[str, str] | None = None) -> None:
    """Convenience: increment by 1 on the global instance."""
    _metrics.increment_counter(name, 1.0, labels)


def observe_duration(name: str, duration_ms: float, labels: dict[str, str] | None = None) -> None:
    """Convenience: record a duration on the global instance."""
    _metrics.observe_duration(name, duration_ms, labels)


def get_metrics_snapshot() -> dict[str, Any]:
    """Convenience: get a snapshot from the global instance."""
    return _metrics.get_snapshot()
