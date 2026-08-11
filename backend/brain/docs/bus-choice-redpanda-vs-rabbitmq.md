# Why Brain uses Redpanda (not RabbitMQ + aio-pika)

- RabbitMQ is a **message broker** — good for jobs. We use it for Celery. ✅
- Redpanda is a **Kafka-compatible log** — good for facts. We use it for the Brain atom bus. ✅
- Swapping the Brain bus to RabbitMQ would silently break four things we depend on. Don't do it.

---

## 1. The proposal we evaluated

The proposal was:

> Use RabbitMQ + aio-pika for the Brain event bus. We already run RabbitMQ for
> Celery, so this is "zero operational overhead." We don't need event replay
> ("once a message is acknowledged, it's gone — fine"), and we'll be careful
> not to let queues grow too large.

It's a reasonable instinct. It's also wrong for this specific layer of Brain.

---

## 2. The two systems do different jobs

Most teams conflate "broker" and "log." They are different abstractions:

| | **RabbitMQ (broker)** | **Redpanda / Kafka (log)** |
|---|---|---|
| Mental model | A post office. Once delivered, the letter is gone. | A ledger. Every entry stays for N days, anyone can read from any point. |
| Best for | Jobs / work-items: "run this task once" | Facts / events: "this happened, multiple systems care" |
| Consumption | Push to a queue, one consumer wins | Pull from a topic, every consumer group keeps its own bookmark |
| Replay | No (message is acked, gone) | Yes (rewind to any offset within retention) |
| Ordering | Per-queue, lost when you parallelize | Per-partition, guaranteed |
| If a consumer is slow | Queue grows on disk, broker degrades | Log just sits there, consumer catches up at its own pace |

Brain has **both kinds of workload**, so we use **both tools**:

```
RabbitMQ   →  Celery jobs              (backend/celery_app.py)
              "send this email", "flush these traces"
              transient work, no replay needed

Redpanda   →  Brain atom bus           (backend/brain/...)
              "this CodeAtom now exists", "this ThreatAtom was found"
              durable facts, multiple consumers, replay matters
```

That split is **intentional**, not legacy. Don't try to unify it.

---

## 3. What the Brain bus actually does (read the code, not the diagram)

If the bus were just "extractor produces, one linker consumes, done," RabbitMQ would be fine. It's not. The bus does three things RabbitMQ can't do well.

### Job 1 — Fan-out: many linkers, one topic

Same atom topic, multiple independent consumers. Look at what's wired up today:

| Topic | Consumed by |
|---|---|
| `atoms.threat` | `threat_linker` **and** `intel_overlay_linker` |
| `atoms.decision` | `change_edge_linker` **and** `decision_linker` |
| `atoms.code` | `policy_match_linker` **and** others |
| `atoms.feedback` | every learning worker in `learning/` |

Each linker has its own `group_id`, so each keeps its own progress bookmark on the same topic:

```36:43:backend/brain/linkers/linkers/_base.py
        consumer = AIOKafkaConsumer(
            *self.consume_topics,
            bootstrap_servers=self._settings.REDPANDA_BOOTSTRAP,
            group_id=f"brain-linker.{self.name}",
            value_deserializer=lambda v: json.loads(v.decode("utf-8")),
            auto_offset_reset="latest",
            enable_auto_commit=True,
        )
```

In RabbitMQ you'd model this with a fanout/topic exchange + one queue per consumer. It works, but:

- You need to declare and manage N queues per topic.
- Each queue has its own retention budget you have to tune.
- Each queue needs its own DLQ wiring.
- Adding a new linker = declare new queue, bind it, decide whether it starts from "now" or from history (and history isn't there).

With Kafka semantics this is one line of config (`group_id=...`).

### Job 2 — Ordering: same Change, same partition

`change_edge_linker` builds the timeline of a Change by stitching atoms together. If the atoms arrive out of order, the timeline is wrong and `readiness_score` is wrong.

ADR-004 pins this down:

```21:24:backend/brain/docs/adr/004-redpanda-single-broker.md
- Partition keys: extractors key by `org_id` to keep tenant ordering and to
  keep all atoms for one Change on the same partition for the change_edge_linker.
- Retention 7 days for raw topics; 30 days for `atoms.*`. Adjust later when
  storage profile is known.
```

Kafka gives **per-partition ordering** as a hard guarantee. You pick a partition key (we use `org_id`), and every message with that key lands on the same partition, in order, forever.

RabbitMQ has **no equivalent**. The moment you have more than one consumer reading a queue in parallel for throughput, ordering is lost. You'd have to single-thread every consumer per tenant — which kills throughput — or build a custom sharding layer on top.

### Job 3 — Replay: the log *is* the recovery and audit surface

This is the load-bearing reason. The proposal said "we don't need replay." We do, in at least four places:

**(a) Rebuild Neo4j from the bus.** If the graph is corrupted or lost, the recovery story is: re-stream `raw.*` (7 days) and `atoms.*` (30 days) and let extractors and linkers rebuild. With RabbitMQ, the bus is empty as soon as messages are acked. Recovery has to come from somewhere else, which we don't have.

```5:9:backend/brain/infra/redpanda/topics.yaml
# Defaults: partitions=3, replication=1 (dev). Overridden per-topic where
# higher partition count buys ordering / fan-out.
# Retention: raw.* = 7d (replay-from-bus possible within a week);
# atoms.*    = 30d  (linkers can rebuild within a month).
```

**(b) Backfill a new linker.** When we ship a new linker, it has to catch up on existing atoms. That's a literal "replay from earliest" operation. We already have tooling for it:

```17:22:backend/brain/tools/backfill_change_context_links.py
async def _atoms_to_replay(org_id: int | None, limit: int) -> list[dict[str, Any]]:
    where = [
```

And the consumer is configured this way by default for fresh consumer groups:

```26:29:backend/brain/extractors/extractors/_framework/config.py
    # WebhookExtractor.consume_loop: earliest replays on fresh group (local dev);
    # set to `latest` in prod if you want only new bus traffic after deploy.
```

**(c) Recompute scores when the algorithm changes.** When `readiness_score` logic changes (ADR-015), we replay `atoms.*` through the new code. RabbitMQ can't do this.

**(d) Bitemporal audit.** Brain claims you can ask "what did we know on date T?" — a core selling point. ADR-002 is explicit about why this matters:

```7:10:backend/brain/docs/adr/002-bitemporal-model.md
Conflating them makes "what did we know on T" un-answerable, breaks any
backfill, and makes audit forensically untrustworthy.
```

A 30-day append-only log on `atoms.*` *is* the foundation of that guarantee. A broker that deletes on ack isn't.



## 4. What the proposal got right

- **For Celery, RabbitMQ is correct.** Tasks are work-items, not facts. Once `flush_governance_traces` runs, you don't replay it. We already do this — see `backend/celery_app.py`:

  ```34:42:backend/celery_app.py
  RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://ct_user:ct_pass@localhost:5672/ct_vhost")
  REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
  RABBITMQ_CONSUMER_TIMEOUT_MS = int(os.getenv("RABBITMQ_CONSUMER_TIMEOUT_MS", "3600000"))
  RABBITMQ_HEARTBEAT_SEC = int(os.getenv("RABBITMQ_HEARTBEAT_SEC", "300"))

  celery = Celery(
      "ct_tasks",
      broker=RABBITMQ_URL,
  ```

- **aio-pika is a great async library.** No argument there. But `aiokafka` (what we use) is equally async-native and already wired into FastAPI's event loop in `extractors/`, `linkers/`, `api/`, `assembler/`, and `learning/`. There's no ergonomics gap to close.

- **Resource savings are real, but small.** Redpanda single-broker dev mode is ~150 MB RSS, one container. The savings from removing it are real but minor — and we'd be paying that cost to *lose* the four properties above.


---

## 5. Trade-offs we accept by choosing Redpanda

We're not pretending this is free. The honest costs are:

- **One extra container** in `docker-compose.brain.yml`. We accept this.
- **Dev mode is not HA** (single broker, replication=1). ADR-004 calls this out; HA is a V2 problem.
- **Two messaging systems to operate** (RabbitMQ + Redpanda). This is the right complexity because they do different jobs — collapsing them would make the architecture worse, not simpler.
- **Kafka-shaped client code** (aiokafka producers/consumers, partition keys, consumer groups). The team needs to be comfortable with these primitives. The good news: they're already standardized in `extractors/_framework/producer.py` and `linkers/_base.py`, so most contributors just pick a topic and write a handler.

---

## 6. When we'd actually revisit this

Switching the Brain bus is on the table if **all** of these become true:

1. We've decided we don't need Neo4j rebuild from the bus (we have another recovery path, e.g. snapshots).
2. We've decided we don't need to backfill new linkers (or we'll always backfill from Postgres/MinIO instead).
3. We've decided bitemporal audit doesn't need a durable event log behind it.
4. We're willing to add custom sharding to recover per-Change ordering.

If you can convince the team of all four, RabbitMQ is on the table. Until then, the answer is no.

What's **actually** worth revisiting if we want to reduce ops cost is **what kind of log** we use — e.g.:

- Plain single-node Kafka vs. Redpanda (similar semantics, different ops profile)
- Log-on-object-storage options (WarpStream, Buf, etc.)
- Postgres-as-event-log via logical replication, for a really small footprint

All of those preserve the log abstraction. None of them are RabbitMQ.

---
