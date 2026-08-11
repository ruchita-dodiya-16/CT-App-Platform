# ADR-004: Redpanda single-broker dev mode; topic partitioning strategy for scale

Status: Accepted (V1, week 1)

## Context

V1 needs a Kafka-compatible bus that runs in one container with low memory
overhead. ZooKeeper-based Kafka is overweight for a Compose deliverable.

## Decision

- **`redpandadata/redpanda:latest`** as the bus, single broker, `--mode dev-container`.
- Topic plan in `infra/redpanda/topics.yaml`:
  - `raw.git`, `raw.ado`, `raw.ide`, `raw.pa`, `raw.chat`, `raw.ticket`,
    `raw.docs`, `raw.runtime`, `raw.scan`, `raw.intel`, `raw.generic`
  - `atoms.<type>` per atom type for consumer linkers
  - `atoms.verification` (addendum §1.4)
- Default partitions=3, replication=1 (dev). V2 raises both.

## Consequences

- Single-broker dev mode is not HA. Acceptable for V1; HA is V2.
- Partition keys: extractors key by `org_id` to keep tenant ordering and to
  keep all atoms for one Change on the same partition for the change_edge_linker.
- Retention 7 days for raw topics; 30 days for `atoms.*`. Adjust later when
  storage profile is known.

## Alternatives considered

- NATS / RabbitMQ streams: rejected — Kafka-shaped consumers across the
  Brain are simpler with Kafka semantics.
- Pulsar: rejected — heavier ops; Redpanda Console is sufficient for V1.
- RabbitMQ + aio-pika (re-raised post-V1): rejected. See ADR-016 and
  `backend/brain/docs/bus-choice-redpanda-vs-rabbitmq.md` for the full
  rationale and team-facing summary.
