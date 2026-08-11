"""brain-eval — golden set, runners, coverage report, champion-challenger A/B.

V1 plan §10 + verify-and-readiness addendum:
  * 24 hand-labeled golden tasks
  * nightly Promptfoo run
  * weekly curator promotes high-confidence production items
  * shadow champion/challenger for prompt and rerank versions
  * correlation_coverage_report nightly (change_id %)

All runners are pure HTTP clients — they call brain-api / brain-assembler.
"""

__version__ = "0.1.0"
