"""Smoke tests for readiness eval entrypoints."""

from __future__ import annotations

from calibration_eval import run as run_calibration
from precision_recall_eval import run as run_precision_recall


def test_precision_recall_eval_returns_bounded_metrics() -> None:
    result = run_precision_recall()
    assert 0.0 <= result.precision <= 1.0
    assert 0.0 <= result.recall <= 1.0


def test_calibration_eval_returns_ece() -> None:
    result = run_calibration()
    assert result.ece >= 0.0
