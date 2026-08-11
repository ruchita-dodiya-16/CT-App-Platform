"""
Phase 3 — Context Graph Drift + Continuous Security Signals.

Extends Phase 1 (policy distillation + rules engine) and Phase 2 (IDE hooks)
with continuous security drift detection, risk-aware PR feedback, and
executive-level alerting. Wraps existing project analysis and PR analysis
outputs without modifying their internals.

Usage::

    from phase3.orchestrators.phase3_orchestrator import run_phase3_pipeline

    result = run_phase3_pipeline(
        project_id=123,
        repo_name="org/repo",
        pr_number=42,
        pr_url="https://github.com/org/repo/pull/42",
    )

Individual components are also callable independently::

    from phase3.wrappers.baseline_wrapper import load_baseline
    from phase3.wrappers.pr_wrapper import load_pr_analysis
    from phase3.drift.drift_engine import compute_drift
    from phase3.drift.recommendation_engine import generate_recommendation
    from phase3.reporting.pr_comment_generator import generate_pr_comment
    from phase3.reporting.slack_alert_generator import generate_slack_alert
"""
