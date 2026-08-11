# ADR-009: BaseExtractor is the only sanctioned extractor pattern; PII gate is mandatory

Status: Accepted (V1, week 1)

## Context

We are building 24 extractors. Without a shared framework we will recreate
retry/DLQ/PII/metrics logic 24 different ways and the worst implementation
becomes our security posture.

## Decision

- **Every extractor inherits `BaseExtractor`** in
  `brain/extractors/_framework/base.py`.
- Lifecycle is fixed: `parse → validate → pii_gate → batch → emit`.
- **`pii_gate` is mandatory pre-emit.** Presidio analyzer + Trufflehog secret
  scan + per-source field allowlist. Skipping it requires a code review and
  a written exception.
- Retries: 3, exponential backoff. Failed events → DLQ topic.
- Metrics: per-extractor histograms (latency, batch size) and counters
  (events_in, atoms_out, dlq).
- New extractor types require schema review in PR template and a new entry
  in the extractor registry.

## Consequences

- One PR review template covers every new source.
- One bug fix in retry logic propagates to all 24.
- The PII-gate gate slows greenfield extractors slightly; this is the point.

## Alternatives considered

- Free-form per-extractor: rejected — see "without a shared framework" above.
