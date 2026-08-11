# ADR-003: Neo4j Community edition for V1; documented path to Aura/Enterprise

Status: Accepted (V1, week 1)

## Context

V1 ships on Docker Compose. We need a graph DB with mature Cypher, vector
indexes, full-text indexes, and easy local stand-up. Aura is hosted-only;
Enterprise needs a license.

## Decision

V1 uses **`neo4j:5-community`**. We stand it up via the docker-compose
overlay with bind-mounted volumes (no clustering, no causal-consistency).

## Consequences

- Single-instance write throughput; acceptable for V1's 100 QPS load test.
- No multi-DC; no read replicas. V2 graduates to Aura DS or self-hosted
  Enterprise; the migration is documented in `RUNBOOK.md`.
- Indexes (range, composite, vector HNSW, full-text) are written to
  `infra/neo4j/init.cypher` and applied on first bring-up. Same DDL works
  on Aura DS so the migration is a copy / restore, not a rewrite.

## Alternatives considered

- TigerGraph / KuzuDB: rejected — Cypher / vector ecosystem is thinner.
- Postgres + Apache AGE: rejected — vector index integration is immature.
- Neptune: rejected — AWS lock-in for a Compose deliverable.
