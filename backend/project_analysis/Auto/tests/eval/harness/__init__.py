"""Eval harness internals for AutoFix D2-T5."""

from .contracts import (
    EvalCase,
    EvalCaseResult,
    EvalMetrics,
    EvalReport,
    EvalRunConfig,
)
from .corpus import copy_case_repo_to_tmp, load_eval_cases, load_expected_baseline, load_finding
from .metrics import compute_metrics
from .runner import run_eval_case, run_eval_suite

__all__ = [
    "EvalCase",
    "EvalCaseResult",
    "EvalMetrics",
    "EvalReport",
    "EvalRunConfig",
    "load_eval_cases",
    "copy_case_repo_to_tmp",
    "load_finding",
    "load_expected_baseline",
    "compute_metrics",
    "run_eval_case",
    "run_eval_suite",
]
