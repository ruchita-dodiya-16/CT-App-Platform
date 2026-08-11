# ADR-012: Each external feed has its own MinIO cache layer

Status: Accepted (V1, week 1)

## Context

The 12 external public feeds (NVD, GHSA, MITRE, EPSS, CISA-KEV, OWASP,
NIST-SSDF, CIS, OSV) have rate limits, occasional outages, and frequent
update cadences that would have us re-pulling the same payloads on every
worker restart.

## Decision

- Each feed extractor caches the upstream raw payload to a per-feed bucket
  in MinIO: `brain-cache/<feed>/<yyyy>/<mm>/<dd>/<sha256>.json`.
- On startup, extractor reads the most recent cached payload as a "last
  known good" baseline.
- On 429 / 5xx, exponential backoff + serve cached.
- On 24h staleness, page on-call.

## Consequences

- Bus events are derived from the cached payload, so behavior is identical
  whether the upstream is up or down (within freshness budget).
- MinIO becomes a soft requirement; included in compose.

## Alternatives considered

- No cache: rejected — restart storms hit upstream feeds harder than
  steady-state.
