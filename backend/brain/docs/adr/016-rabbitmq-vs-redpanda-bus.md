# ADR-016: Brain event bus stays on Redpanda; RabbitMQ + aio-pika rejected

Status: Accepted (supersedes the "Alternatives considered" block of ADR-004
for this specific proposal)

## Context

A proposal was raised to drop Redpanda for the Brain atom bus and reuse the
existing RabbitMQ instance (already used by Celery) with `aio-pika` for
async I/O. Stated benefits: zero new infra, async-friendly client, flexible
exchange routing, lower memory footprint. Stated trade-offs from the
proposer: no native event replay ("fine, we don't need it") and queue
growth degrades RabbitMQ ("we'll be careful").

We need a durable decision because this question will come up again.

## Decision

- **The Brain atom bus stays on Redpanda** (Kafka-compatible log,
  `aiokafka` client). See ADR-004 for the original choice.
- **RabbitMQ remains the Celery broker** in `backend/celery_app.py`. The
  two systems address two different abstractions and are deliberately kept
  separate.
- Long-form rationale, code references, and the team-facing summary live in
  `backend/brain/docs/bus-choice-redpanda-vs-rabbitmq.md`.

## Why RabbitMQ + aio-pika is wrong for this layer

1. **Multi-consumer-group fan-out with independent offsets.** Several
   linkers consume the same `atoms.*` topic with their own `group_id`s
   (e.g. `atoms.threat` is consumed by both `threat_linker` and
   `intel_overlay_linker`). Kafka gives this in one config line. RabbitMQ
   requires per-consumer queues + per-queue retention + per-queue DLQs.

2. **Per-partition ordering by `org_id` / `change_id`.** ADR-004 makes this
   a correctness requirement for `change_edge_linker` and
   `intel_overlay_linker`. Kafka guarantees per-partition order. RabbitMQ
   loses ordering as soon as a queue is consumed in parallel.

3. **Replay is actually required, not optional.** The bus is the recovery
   surface (rebuild Neo4j from `raw.*` + `atoms.*`), the backfill surface
   (new linkers replay history — see `tools/backfill_change_context_links.py`),
   the recompute surface (re-derive `readiness_score` per ADR-015), and the
   bitemporal audit surface (ADR-002 explicitly requires durable history
   for "what did we know on T"). A broker that deletes on ack cannot
   provide any of these.

4. **Backpressure for free.** Kafka pull semantics let slow consumers fall
   behind without breaking the broker. The proposal's own con ("queue
   depth degrades RabbitMQ — we'll make sure it doesn't grow") is exactly
   what Kafka does natively.

The marginal saving from removing Redpanda is approximately one container
(~150 MB RSS in dev-container mode). Not worth losing the four properties
above.

## Consequences

- Operators keep running two messaging systems (RabbitMQ for jobs,
  Redpanda for the atom log). This is intentional, not legacy.
- Contributors writing Brain code use the shared `aiokafka` producer in
  `extractors/_framework/producer.py` and the consumer base in
  `linkers/_base.py`. They do not need to learn Kafka internals — topic +
  partition key + `group_id` is the whole API.
- This ADR explicitly does **not** close the door on replacing Redpanda
  with another **log**: plain single-node Kafka, log-on-object-storage
  systems (WarpStream, Buf, etc.), or Postgres-as-event-log via logical
  replication are all on the table if their ops profile is better. Future
  ADRs may revisit *which* log we use; they should not revisit *whether*
  we use a log.

## Alternatives considered

- **RabbitMQ + aio-pika for the Brain bus**: rejected (this ADR).
- **One unified RabbitMQ for Celery and Brain**: rejected — collapses two
  different abstractions onto one tool that cannot serve both correctly.
- **Plain single-node Kafka instead of Redpanda**: deferred — same
  semantics, different ops profile. Worth revisiting at V2 HA planning.
