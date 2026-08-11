# ADR-005: pgvector on a SEPARATE `postgres-brain` instance

Status: Accepted (V1, week 1)

## Context

The existing platform runs Postgres for application data. Adding a vector
extension and embedding workload to that instance increases blast radius
(a runaway embedder query stalls the whole platform), couples deployment
schedules, and complicates upgrade paths.

## Decision

Stand up a **separate `postgres-brain`** Postgres 16 instance with the
`pgvector` extension. It hosts:

- `embeddings(id, org_id, atom_id, vector(1024), model_version, created_at)`
- `audit_log(id, org_id, prev_hash, payload_hash, signature, created_at)`
- `feedback(id, org_id, atom_id, change_id, actor, verdict, weight, comment, created_at)`

All three tables include `org_id`; every query enforces it (RBAC ADR).

## Consequences

- Two Postgres instances in Compose; mitigated by named volume separation.
- Brain is portable independently of the platform's own Postgres upgrades.
- Cross-Postgres joins are not possible; not needed because the Brain is the
  authoritative store for atom-derived data.

## Alternatives considered

- One Postgres, two databases: still couples version + extension churn.
- Use Neo4j vector index only: rejected — pgvector gives us flexible metadata
  filters and a separate fail domain from Neo4j.
