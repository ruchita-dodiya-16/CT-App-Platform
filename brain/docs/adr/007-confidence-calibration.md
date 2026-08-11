# ADR-007: Confidence scores calibrated weekly via temperature scaling

Status: Accepted (V1, week 1)

## Context

A single number `confidence` only means something if a 0.9 actually
corresponds to 90% likelihood of being correct. Without calibration, "high
confidence" is LLM-vibes.

## Decision

- Run **temperature scaling** weekly (Celery beat) on the last 7 days of
  `(predicted_confidence, observed_correctness)` pairs from `FeedbackAtom`.
- Store the temperature `T` per `(org_id, atom_type)` and apply it at read
  time to the raw confidence.
- Target Expected Calibration Error (ECE) < 0.05 (CI gate).
- Platt scaling available as alternative for binary outputs.
- Was originally quarterly in early drafts; tightened to weekly because the
  feedback feedback loop produces fresh signal fast.

## Consequences

- Adds a small per-org per-type table; reads add a single multiply.
- The score on the wire is the *calibrated* score; the raw score is kept on
  the atom for reproducibility.
- We must collect feedback. The 4 ingestion paths (Slack reactions, IDE
  accept/reject, PR review votes, frontend votes) are V1 must-haves.

## Alternatives considered

- No calibration: rejected — ECE >0.2 in pilot data.
- Isotonic regression: more flexible but harder to explain to a regulator.
