# Context Brain V1 — Folder Structure

This document is the canonical map of the `brain/` tree. It explains **what
code lives where** and **what does not belong** in each folder, so contributors
know exactly which directory to touch when implementing a feature, fixing a
bug, or adding an integration.

The structure mirrors the 9-layer architecture in `ARCHITECTURE.md`. Each
top-level directory under `brain/` is either a **deployable service**
(its own Dockerfile + `pyproject.toml` / `package.json`) or a **shared
asset** (libraries, infra config, docs, tests, tooling).

---

## Top-level layout

```
brain/
├── README.md                  # 1-page intro + quickstart pointer
├── ARCHITECTURE.md            # 9 layers + 5 invariants spec
├── GETTING_STARTED.md         # First-run developer guide
├── INTEGRATIONS.md            # How external systems plug into Brain
├── RUNBOOK.md                 # Operational playbook (incidents, recovery)
├── USER_TESTING.md            # Manual test scenarios for V1 acceptance
├── FOLDER_STRUCTURE.md        # ← this file
├── .env.brain.example         # Template for .env.brain (copy to repo root)
├── docker-compose.brain.yml   # Compose overlay for all Brain services
│
├── core/                      # L4–L8 shared library: brain_core
├── api/                       # L6 service: Brain API (FastAPI)
├── assembler/                 # L5 service: Context Assembler
├── embedder/                  # L3 service: embedding microservice
├── extractors/                # L2 services: 24 extractor adapters
├── linkers/                   # L4 service: graph linkers
├── learning/                  # L7 service: continuous learning workers
├── mcp/                       # L9 service: Brain MCP server (TypeScript)
├── sdk_python/                # L9 client library: Python SDK
├── eval/                      # L7 evaluation harness + golden sets
├── infra/                     # L3 init scripts and config (Neo4j, PG, …)
├── tests/                     # Cross-service unit / integration / e2e tests
├── tools/                     # Operational scripts (smoke, seed, audit)
└── docs/                      # ADRs and design notes
```

---

## Per-folder details

### `core/` — `brain_core` shared library

Pure-Python primitives used by **every** Brain service. Has **no runtime
dependencies on infra** (no Neo4j, Redis, Kafka clients here).

```
core/
├── pyproject.toml             # Package: brain-core
├── mypy.ini
├── README.md
└── brain_core/
    ├── __init__.py
    ├── errors.py              # Shared exception hierarchy
    ├── atoms/                 # Frozen dataclasses for every atom type
    │   ├── base.py            # BaseAtom (immutable, bitemporal fields)
    │   ├── code.py            # CodeAtom, FunctionAtom, etc.
    │   ├── change.py          # ChangeAtom (the change spine)
    │   ├── decision.py        # DecisionAtom (PRs, design choices)
    │   ├── threat.py          # ThreatAtom, RiskAtom
    │   ├── governance.py      # PolicyAtom, AuditAtom
    │   ├── external.py        # ExternalIntelAtom (CVE, GHSA, EPSS, KEV)
    │   ├── verify.py          # VerifyAtom (advisory check results)
    │   ├── feedback.py        # FeedbackAtom (votes, accepts, rejects)
    │   ├── intent.py          # IntentAtom (secure_intent → change_id)
    │   ├── agent.py           # AgentActionAtom
    │   ├── person.py          # PersonAtom (RBAC subjects)
    │   ├── policy.py          # PolicyAtom (governance rules)
    │   └── types.py           # Atom literal unions, type aliases
    ├── edges/
    │   ├── contract.py        # Edge schema: (src, type, dst, props)
    │   └── types.py           # Edge type literals (HAS_DECISION, …)
    ├── time/
    │   └── bitemporal.py      # supersede(), valid-time helpers
    └── confidence/
        └── corroboration.py   # Multi-source confidence aggregation
```

**Belongs here:** atom schemas, edge schemas, bitemporal helpers, confidence
math, error types — anything imported by ≥2 services.
**Does NOT belong:** HTTP handlers, DB clients, business logic, LLM calls.

---

### `api/` — Brain API (FastAPI)

The **only** read path into the graph. Owns Neo4j read credentials. Publishes
all writes to Redpanda (extractors are the only graph writers).

```
api/
├── pyproject.toml             # Package: brain-api
├── Dockerfile
├── README.md
└── brain_api/
    ├── __init__.py
    ├── app.py                 # FastAPI app factory + lifespan
    ├── config.py              # Pydantic settings (env-driven)
    ├── logging_config.py
    ├── metrics.py             # Prometheus exporters
    ├── neo4j_client.py        # Read-only driver wrapper
    ├── redis_client.py        # Hot-path cache client
    ├── redpanda_client.py     # Producer for write-fanout
    ├── auth/
    │   └── jwt.py             # JWT decode + org_id extraction
    ├── governance/
    │   ├── rbac.py            # Decorator: @requires_role(...)
    │   ├── pii.py             # Outbound PII redaction
    │   └── audit.py           # Merkle audit chain emitter
    └── routes/
        ├── health.py
        ├── atoms.py           # GET /v1/atoms (POST → bus, never DB)
        ├── query.py           # POST /v1/query (Cypher + vector hybrid)
        ├── context.py         # GET /v1/context (assembler proxy)
        ├── changes.py         # GET /v1/changes/{id}
        ├── decisions.py       # GET /v1/decisions
        ├── agent_actions.py   # POST /v1/agent-actions
        ├── verify.py          # POST /v1/verify
        ├── feedback.py        # POST /v1/feedback
        └── prewarm.py         # POST /v1/prewarm (assembler trigger)
```

**Belongs here:** route handlers, request/response models, auth, RBAC, PII
gating, audit, thin DB query helpers.
**Does NOT belong:** ranking logic, prompt templates, LLM calls, ingestion.

---

### `assembler/` — Context Assembler

Builds context bundles for downstream consumers via a 9-step pipeline and
seven strategies. Has Neo4j read access; calls LiteLLM for rerank/verify.

```
assembler/
├── pyproject.toml             # Package: brain-assembler
├── Dockerfile
└── brain_assembler/
    ├── __init__.py
    ├── service.py             # FastAPI entrypoint or worker loop
    ├── config.py
    ├── clients.py             # Neo4j, Redis, LiteLLM client wrappers
    ├── pipeline.py            # The 9-step assembly pipeline
    ├── budget.py              # Token / latency budget allocator
    ├── rerank.py              # Cross-encoder rerank via LiteLLM
    ├── prewarm.py             # Webhook-triggered cache warmers
    ├── types.py               # Bundle, Slice, Strategy types
    ├── cache/
    │   └── hotpath.py         # Redis read-through with stale-while-revalidate
    ├── quality/
    │   ├── gcr_loop.py        # Generate-Critique-Refine loop
    │   └── hallucination_verifier.py
    └── strategies/
        ├── pr_review.py       # Bundle for PR Analysis Agent
        ├── ide_guidance.py    # Inline editor hints
        ├── phase3_drift.py    # Phase-3 wrapper drift checks
        ├── governance.py      # Governance dashboard
        ├── slack_qa.py        # /ask-brain natural-language Q&A
        ├── change_view.py     # Change timeline UI
        └── agent_verify.py    # Pre-action context for agents
```

**Belongs here:** ranking, bundling, prompt templates, cache strategy,
strategy-per-consumer logic.
**Does NOT belong:** raw atom extraction, write paths, golden-set data.

---

### `embedder/` — Embedding microservice

Single-purpose service that turns atoms / queries into vectors for pgvector.
Isolated so the embedding model can be swapped without touching the API.

```
embedder/
├── pyproject.toml             # Package: brain-embedder
├── Dockerfile
└── brain_embedder/
    ├── __init__.py
    ├── app.py                 # FastAPI: POST /embed
    ├── backend.py             # Model adapter (sentence-transformers, OpenAI…)
    ├── batcher.py             # Request-coalescing batcher
    └── config.py
```

**Belongs here:** model loading, batching, dimension config, warm-up.
**Does NOT belong:** business logic, atom semantics.

---

### `extractors/` — 24 adapter services on `BaseExtractor`

All ingestion lives here. **Extractors are the only services with Neo4j
write credentials.** Three Dockerfiles for different runtime profiles:
realtime (webhooks), polling (schedulers), and generic (YAML-driven).

```
extractors/
├── pyproject.toml
├── Dockerfile.realtime        # github, slack, ide, azure_devops
├── Dockerfile.polling         # external feeds, project_analysis, governance
├── Dockerfile.generic         # generic YAML connector
└── extractors/
    ├── __init__.py
    ├── _framework/            # The shared BaseExtractor framework
    │   ├── base.py            # BaseExtractor (lifecycle, retries)
    │   ├── batch_writer.py    # Atom batch → Neo4j + Redpanda
    │   ├── neo4j_writer.py
    │   ├── producer.py        # Redpanda producer
    │   ├── pii_gate.py        # Inbound PII redaction
    │   ├── cache.py           # Idempotency cache
    │   ├── dlq.py             # Dead-letter queue helpers
    │   ├── celery_app.py      # Celery for polling extractors
    │   ├── stream_runner.py   # Long-running consumer loop
    │   ├── metrics.py
    │   └── config.py
    │
    ├── github_extractor/      # PRs, commits, reviews, files
    ├── azure_devops_extractor/
    ├── slack_extractor/       # Channel messages, /ask-brain inbound
    ├── ide_extractor/         # IDE telemetry from cursor extension
    ├── code_extractor/        # AST, symbols, ownership from repos
    ├── governance_extractor/  # Policy decisions from policy_engine
    ├── project_analysis_extractor/  # PR Analysis verdicts → atoms
    ├── verification_extractor/      # Verify check results → atoms
    ├── change_correlator/     # PR-body chg_<ulid> → ChangeAtom stamping
    │   ├── correlator.py
    │   ├── id_minter.py
    │   ├── similarity_match.py
    │   └── incident_backlink.py
    ├── external/              # 12 external threat-intel feeds
    │   ├── _common.py
    │   ├── nvd/               # CVEs
    │   ├── ghsa/              # GitHub Security Advisories
    │   ├── osv/               # OSV vulnerabilities
    │   ├── epss/              # Exploit Prediction Scoring System
    │   ├── cisa_kev/          # Known Exploited Vulnerabilities
    │   ├── mitre_attack/
    │   ├── mitre_atlas/
    │   ├── mitre_capec/
    │   ├── mitre_cwe/
    │   ├── mitre_d3fend/
    │   ├── nist_cis/
    │   └── owasp/
    └── generic/               # YAML-configured connector (no code per source)
        ├── config_store.py
        ├── jsonpath_mapper.py
        ├── polling_handler.py
        ├── webhook_handler.py
        ├── schema_validator.py
        ├── tasks.py
        └── configs/
            ├── _schemas/      # JSON Schemas for connector configs
            └── _examples/     # Reference YAMLs (Jira, Linear, …)
```

**Belongs here:** all `raw.*` → atom transformation, source-specific parsing,
idempotent batch writes, PII gating at the source.
**Does NOT belong:** read paths, ranking, cross-source linking (that is
`linkers/`).

---

### `linkers/` — Graph link computers

Consume `atoms.*` topics and write **edges** + denormalized counts. Each
linker is a focused, restartable Celery / Faust worker.

```
linkers/
├── pyproject.toml
├── Dockerfile
└── linkers/
    ├── __init__.py
    ├── _base.py
    ├── runtime.py             # Worker bootstrap
    ├── celery_app.py
    ├── neo4j_client.py
    ├── config.py
    ├── metrics.py
    ├── ast_linker.py          # Code symbol resolution → CALLS / IMPORTS
    ├── threat_linker.py       # ThreatAtom ↔ CodeAtom mapping
    ├── decision_linker.py     # DecisionAtom ↔ change_id ↔ files
    ├── intel_overlay_linker.py    # DependencyAtom ↔ ExternalIntelAtom (CVE)
    ├── change_edge_linker.py  # (:ChangeAtom)-[:HAS_*]->(*)
    ├── similarity_linker.py   # Vector-similarity based proposed edges
    ├── ownership_linker.py    # PersonAtom ↔ files via blame
    ├── policy_match_linker.py # PolicyAtom ↔ DecisionAtom (compliance)
    ├── readiness_scorer.py    # Recompute change readiness_score
    └── materialized_view_builder.py  # Refresh denorm projections
```

**Belongs here:** edge inference, similarity edges, score recomputation.
**Does NOT belong:** new atom creation (extractors do that).

---

### `learning/` — Continuous learning workers

Bounded learning loops (calibration, decay, finetune). Driven by
`FeedbackAtom`s. All learning is opt-in and auditable.

```
learning/
├── pyproject.toml
├── Dockerfile
└── learning/
    ├── __init__.py
    ├── celery_app.py
    ├── config.py
    ├── _db.py                 # Postgres-brain feedback store
    ├── feedback/              # Sources of truth
    │   ├── _emit.py
    │   ├── frontend_votes.py
    │   ├── pr_review_votes.py
    │   ├── slack_reactions.py
    │   └── ide_accept_reject.py
    ├── calibration/           # Confidence calibration
    │   ├── platt_scaling.py
    │   └── temperature_scaling.py
    ├── decay/                 # Stale / false-positive decay
    │   ├── stale_atom_decay.py
    │   └── false_positive_decay.py
    ├── active_learning/       # Uncertainty-driven review queue
    │   ├── uncertainty_sampler.py
    │   └── review_queue.py
    └── finetune/              # Reranker finetuning loop
        ├── data_prep.py
        ├── reranker_finetune.py
        └── reranker_eval.py
```

**Belongs here:** offline / scheduled jobs that improve quality over time.
**Does NOT belong:** online inference (assembler does that).

---

### `mcp/` — Brain MCP server (TypeScript)

Model Context Protocol server that wraps Brain API for AI-IDE clients
(Cursor, Claude). The **only** TypeScript service in `brain/`.

```
mcp/
├── package.json
├── tsconfig.json
├── Dockerfile
└── src/
    ├── server.ts              # MCP stdio / HTTP server
    ├── env.ts
    ├── httpClient.ts          # Brain API client
    └── tools/
        ├── index.ts
        ├── types.ts
        ├── queryTool.ts
        ├── contextTool.ts
        ├── atomsListTool.ts
        ├── changeTimelineTool.ts
        └── changeVerifyTool.ts
```

**Belongs here:** MCP tool definitions, schema bridging, IDE-shaped wrappers.
**Does NOT belong:** business logic — every tool delegates to Brain API.

---

### `sdk_python/` — Python SDK

Thin client for downstream Python services (existing platform backend,
agents, scripts). Mirrors the Brain API surface 1:1.

```
sdk_python/
├── pyproject.toml             # Package: brain-sdk
└── brain_sdk/
    ├── __init__.py
    ├── client.py              # BrainClient class
    ├── _http.py               # httpx wrapper, retries, auth
    ├── models.py              # Pydantic mirrors of API schemas
    └── errors.py
```

**Belongs here:** typed client wrappers, pagination helpers, error mapping.
**Does NOT belong:** caching, business logic, framework code.

---

### `eval/` — Evaluation harness + golden sets

The CI quality gate. Runs nightly and on PRs that touch retrieval, prompts,
or linkers.

```
eval/
├── pyproject.toml
├── Dockerfile
├── promptfoo.yaml             # Promptfoo config (assembler suites)
├── brain_eval/
│   ├── __init__.py
│   ├── _io.py
│   ├── golden_set_curator.py  # Promote / retire golden examples
│   ├── champion_challenger.py # A/B prompt or model evals
│   ├── correlation_coverage_report.py
│   └── runners/
│       ├── retrieval_eval.py      # precision@k, MRR
│       ├── hallucination_eval.py  # support-rate, citation accuracy
│       └── calibration_eval.py    # ECE on FeedbackAtoms
└── golden_set/                # Versioned eval data
    ├── README.md
    ├── pr_context/            # PR review bundles
    ├── change_spine/          # Correlated change timelines
    ├── verify/                # Verify-check expectations
    ├── ownership/             # Owner attribution
    ├── readiness/             # Readiness-score expectations
    ├── threat_classify/       # Threat tagging
    └── hallucination/         # Negative-fact tests
```

**Belongs here:** runners, golden examples, scoring logic.
**Does NOT belong:** product code, ad-hoc notebooks.

---

### `infra/` — Storage init + config

Declarative bootstrap for stateful services. Mounted by `docker-compose.brain.yml`.

```
infra/
├── neo4j/
│   ├── init.cypher                  # Constraints, indexes, seed roles
│   └── materialized_views.cypher    # Denorm projection definitions
├── postgres/
│   └── migrations/                  # postgres-brain (pgvector + audit)
│       ├── 0001_init.sql
│       └── 0002_learning.sql
├── redpanda/
│   └── topics.yaml                  # raw.* and atoms.* topic spec
├── minio/
│   └── buckets.json                 # Bucket layout for raw artifacts
└── litellm/
    └── litellm_config.yaml          # Single LLM ingress (only proxy with keys)
```

**Belongs here:** schemas, constraints, topic configs, bucket policies.
**Does NOT belong:** application code, secrets (those go in `.env.brain`).

---

### `tests/` — Cross-service tests

Service-local unit tests live in each service's package. Tests **here** cross
service boundaries or run against the full compose stack.

```
tests/
├── pyproject.toml
├── conftest.py
├── unit/                  # Library-level (core, framework, math)
├── integration/           # Two services + a real datastore
├── security/              # Cross-tenant, PII, audit-chain tamper tests
├── e2e/                   # Full pipeline (webhook → graph → bundle)
└── fixtures/              # Shared atom factories, sample payloads
```

**Belongs here:** anything that needs ≥2 services running.
**Does NOT belong:** single-module unit tests (keep those in the service).

---

### `tools/` — Operational scripts

CLI utilities for operators and demos. Designed to be run from the repo root
or inside the compose network.

```
tools/
├── __init__.py
├── init_stack.sh              # One-shot: compose up + migrations + topics
├── smoke.sh                   # Health-check every Brain service
├── seed_demo_change.py        # Inject a synthetic change for demos
├── audit_chain_verifier.py    # Verify Merkle audit chain integrity
└── golden_set_generator.py    # Synthesize golden examples from prod traces
```

**Belongs here:** one-shot scripts, operator utilities, demo seeders.
**Does NOT belong:** library code that other services import.

---

### `docs/` — Architecture decision records

Long-lived design context. ADRs are append-only — supersede with a new
numbered file rather than editing.

```
docs/
└── adr/
    ├── 001-rich-edges-supersession.md
    ├── 002-bitemporal-model.md
    ├── 003-neo4j-community.md
    ├── 004-redpanda-single-broker.md
    ├── 005-pgvector-separate-instance.md
    ├── 006-ulid-atom-ids.md
    ├── 007-confidence-calibration.md
    ├── 008-litellm-only-llm-calls.md
    ├── 009-base-extractor-framework.md
    ├── 010-bounded-continuous-learning.md
    ├── 011-generic-connector-yaml.md
    ├── 012-external-feed-minio-cache.md
    ├── 013-change-as-primitive.md
    ├── 014-verify-is-advisory.md
    └── 015-readiness-deterministic.md
```

**Belongs here:** ADRs, design notes, architecture diagrams.
**Does NOT belong:** runbooks (`RUNBOOK.md`), how-to guides (`GETTING_STARTED.md`).

---

## Cross-cutting rules (the 5 invariants, mapped to folders)

| # | Invariant | Enforced in |
|---|-----------|-------------|
| 1 | Atoms immutable; only supersession | `core/brain_core/atoms/base.py` (`frozen=True`), `core/brain_core/time/bitemporal.py` |
| 2 | All writes through Redpanda | Only `extractors/` images carry Neo4j write creds; `api/` publishes to bus |
| 3 | All reads through Brain API | Neo4j read creds limited to `api/` and `assembler/` |
| 4 | Multi-tenant by `org_id` | `api/brain_api/auth/jwt.py` + `governance/rbac.py` decorate every route |
| 5 | No service talks to an LLM directly | `infra/litellm/` is the only proxy; `LITELLM_BASE_URL` is the only LLM endpoint |

If you find yourself wanting to violate one of these, write an ADR in
`docs/adr/` first.

---

## Adding a new service

1. Create `brain/<service>/` with `pyproject.toml` + `Dockerfile`.
2. Add the service block to `docker-compose.brain.yml`.
3. Add a section to this file describing what does / does not belong.
4. Add an ADR in `docs/adr/` if it changes architecture.
5. Add at least one integration test in `tests/integration/`.
