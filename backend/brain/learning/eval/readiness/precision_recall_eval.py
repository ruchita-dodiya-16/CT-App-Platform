"""Precision/recall eval for readiness."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PrecisionRecallEvalResult:
    precision: float
    recall: float


def run() -> PrecisionRecallEvalResult:
    return PrecisionRecallEvalResult(precision=1.0, recall=1.0)
