---
tags: [brain, architecture, overview]
---

# Context Brain — Overview & Architecture

Context Brain ("Brain") is CognitivTrust's persistent knowledge-graph engine. It sits alongside the platform and continuously builds a **typed, bi-temporal graph** of every meaningful engineering event — commits, PRs, reviews, Slack discussions, CI runs, CVEs, governance decisions, and IDE agent actions — so that every platform feature can ask *"what is the full, traceable context around this change right now?"* without reconstructing context from scratch on each request.

---

## Why Brain exists

| Without Brain | With Brain |
|---|---|
| PR review pulls GitHub metadata at request time | Context assembled from pre-built graph in < 500 ms |
| IDE guidance has no history of prior decisions | IDE context bundle includes linked change history, CVEs, governance verdicts |
| Agent verify is a yes/no check | Agent verify returns a typed verdict with linked evidence atoms |
| Governance runs independently per request | Governance events are recorded as atoms, linked across changes |
| Threats discovered reactively | CVE/EPSS/KEV feeds ingested continuously; threats linked to file-level atoms |

---

## Architecture

### Network topology

All Brain containers run on the `appnet` Docker network alongside the platform. **No Brain service exposes a host port.** The only external entry point is the platform nginx proxy, which forwards `/brain-api/` requests to `brain-api:8080` (internal container address).

```
Internet / browser
      │
      ▼
 nginx proxy (platform)
      │ /brain-api/*
      ▼
 brain-api (container port 8080, internal only)
      │
      ├── brain-assembler (container port 8081, internal only)
      │         └── brain-embedder (container port 8000, internal only)
      │
      ├── neo4j-brain (bolt :7687, internal only)
      ├── postgres-brain (:5432, internal only)
      └── redpanda (:9092, internal only)
```

### Service inventory

| Container | Role | Internal address | External access |
|---|---|---|---|
| `brain-api` | FastAPI REST — the only read/write surface for clients | `brain-api:8080` | via nginx `/brain-api/` |
| `brain-assembler` | 9-step context retrieval pipeline | `brain-assembler:8081` | internal only |
| `brain-embedder` | Voyage/BGE embedding + reranking service | `brain-embedder:9100` | internal only |
| `brain-extractor-realtime` | Celery worker — real-time raw-event extraction | internal | internal only |
| `brain-extractor-stream` | Stream-mode Kafka consumer → typed atoms | internal | internal only |
| `brain-extractor-polling` | Cron pollers — NVD, GHSA, EPSS, CISA KEV, MITRE | internal | internal only |
| `brain-extractor-generic` | Generic connector framework | internal | internal only |
| `brain-linker-worker` | Celery batch linkers (ownership, materialized views) | internal | internal only |
| `brain-linker-runtime` | Real-time aiokafka linkers | internal | internal only |
| `brain-linker-beat` | Celery beat scheduler for batch linkers | internal | internal only |
| `brain-learning-worker` | Calibration, decay, active learning, finetune jobs | internal | internal only |
| `brain-learning-beat` | Learning scheduler | internal | internal only |
| `neo4j-brain` | Knowledge graph (atoms + edges) | `neo4j-brain:7687` bolt | internal only |
| `postgres-brain` | Embeddings (pgvector), audit log, feedback, review queue | `postgres-brain:5432` | internal only |
| `redpanda` | Kafka-compatible event bus | `redpanda:9092` | internal only |
| `minio` | Object storage — raw payloads, embedding caches, artifacts | `minio:9000` | internal only |

### Optional containers (profile-gated)

| Container | Profile | Purpose |
|---|---|---|
| `litellm-proxy` | `llm` | LLM router for narrative extraction (Anthropic / OpenAI) |
| `langfuse` | `observability` | LLM tracing UI |
| `brain-mcp` | `mcp` | MCP stdio server for Cursor/Claude Code |
| `neo4j-brain-fresh` | `neo4j-fresh` | Second Neo4j instance (no host ports) for data-reset experiments |

---

## End-to-end workflow

Brain has **two parallel ingestion paths** from the platform backend:

### Path A — Kafka hot path (real-time, < 1 s latency)

```
Platform backend
    │ fork_emit_raw_git / fork_emit_raw_chat / fork_emit_raw_ide / …
    ▼
Redpanda raw.* topics
    │
    ▼ (extracted by brain-extractor-stream / realtime / polling)
Redpanda atoms.* topics
    │ (typed Atom Pydantic models)
    ▼
brain-linker-runtime
    │ writes edges, refreshes readiness_score
    ▼
Neo4j knowledge graph
    │
    ▼
brain-api  ─────────────────────────────────►  frontend /app/brain/*
                                               platform PR enrichment
                                               IDE context bundles
                                               agent verify verdicts
```

**When it is used:** GitHub PRs, Azure DevOps PRs, Slack messages, IDE prompts, governance verdicts, project-analysis atoms, CVE feeds. The `fork_emit_*` call is fire-and-forget; the platform continues regardless of Brain state.

### Path B — HTTP ingest path (reliable outbox, async)

```
Platform backend
    │ create_outbox_entry()   [brain_bridge_tasks Celery queue]
    ▼
POST /v1/ingest/events  →  brain-api  →  brain_raw_events table (postgres-brain)
```

**When it is used:** Webhook events from the plugins route, cases where Kafka is unavailable. The outbox guarantees at-least-once delivery with retry and retention cleanup.

!!! warning "Path B staging gap"
    Events received at `/v1/ingest/events` are persisted to `brain_raw_events` in Postgres as artifacts. They are **not** automatically re-published to Redpanda in V1. Downstream extractor pipelines only process events from Redpanda. Use Path A (fork-emit) for events that must reach the graph in real time.

### Context assembly (read path)

```
Client request (frontend / platform backend)
    │  GET /v1/changes/{id}/timeline
    │  POST /v1/context  strategy=ide_guidance
    ▼
brain-api  →  POST brain-assembler:8081/assemble
                  │
                  ├── 1. resolve       anchor node from strategy input
                  ├── 2. expand-graph  Neo4j neighborhood (parallel, timeout-bounded)
                  ├── 3. expand-vector kNN via brain-embedder (parallel)
                  ├── 4. expand-time   recent similar events (parallel)
                  ├── 5. merge         deduplicate by atom_id, corroboration confidence
                  ├── 6. rank          type weights, recency half-life, source priors
                  ├── 7. rerank        cross-encoder via brain-embedder /rerank
                  ├── 8. budget        tiktoken trim to token budget
                  └── 9. provenance    citation list on ContextBundle
                  │
                  └── ContextBundle (atoms + edges + narrative + citations)
```

Assembly is parallel at steps 2–4; `degraded=true` is returned on partial timeout rather than failing.

---

## Assembler strategies

| Strategy | Triggered by | Purpose |
|---|---|---|
| `pr_review` | `POST /v1/context` | Full PR context: code, threats, policies, CVEs, governance spine |
| `ide_guidance` | `POST /v1/context` | IDE hook bundle (rules, similar code, open findings) — ~500 ms budget |
| `phase3_drift` | `POST /v1/context` | Baseline vs current threat-set for Phase 3 drift detection |
| `governance` | `POST /v1/context` | Governance trace roll-up (filter by repo/verdict/since) |
| `slack_qa` | `POST /v1/context` | Natural-language Q&A over the knowledge graph via LLM loop |
| `change_view` | `GET /v1/changes/{id}/timeline` | Full change timeline + readiness band (cache target for prewarm) |
| `agent_verify` | `POST /v1/changes/{id}/verify` | Deterministic verify + optional explain; emits verification + provenance atoms |
| `compliance_evidence` | `POST /v1/compliance/evidence`, `ask` | SOC2/ISO/EU AI Act control-scoped evidence bundles |

---

## Data model

Brain stores everything as **Atoms** — typed, immutable, bi-temporal facts with `valid_time` (when the event occurred) and `transaction_time` (when Brain learned about it).

### Core atom types

| Category | Atom types |
|---|---|
| Code | `CodeAtom`, `FunctionAtom`, `ImportAtom`, `RepoAtom`, `DependencyAtom`, `ServiceAtom`, `DataStoreAtom`, `TrustBoundaryAtom`, `ArchitectureRuleAtom` |
| Threat | `ThreatAtom`, `CWEAtom`, `MitreTechniqueAtom`, `AttackPatternAtom`, `AdversarialAIAtom`, `DefensiveTechniqueAtom`, `ExploitabilityAtom`, `KnownExploitedAtom` |
| Decision | `DecisionAtom`, `ReviewAtom`, `MergeAtom` |
| Governance | `GovernanceTraceAtom`, `PolicyAtom`, `ComplianceFrameworkAtom` |
| Intent | `IntentAtom`, `IDEPromptAtom`, `DiscussionAtom`, `IncidentAtom` |
| People | `PersonAtom`, `TeamAtom`, `AgentAtom` |
| Change | `ChangeAtom` (with `ReadinessComponents`) |
| Feedback | `FeedbackAtom` |
| Provenance | `ProvenanceAtom`, `ComplianceEvidenceAtom`, `VerificationAtom` |
| Intel | `ExternalIntelAtom` |

### Edge types

Atoms are connected by typed edges including `ADDRESSES`, `DETECTED_IN`, `MAPS_TO`, `TRIGGERS`, `HAS_REVIEW`, `HAS_THREAT`, `HAS_DECISION`, `INTRODUCES_RISK`, `INCLUDES_DEPENDENCY`, `PRODUCED_BY_AGENT`, `CITES_POLICY`, `EVIDENCE_FOR`, `REPLACED_BY`, `OWNED_BY`, and others.

### Storage

| Store | What it holds |
|---|---|
| Neo4j | All atoms (as nodes) and edges; vector index for semantic search; full-text index; readiness scores |
| postgres-brain | Embeddings (pgvector 1024-dim), audit chain hashes, review queue, feedback, generic connector configs |
| Redpanda | In-flight events; 37 `atoms.*` topics + 14 `raw.*` topics; 7-day default retention, 30–90 days for security feeds |
| MinIO | Raw event payloads, MinIO cache fallback for external intel feeds, embedding cache |

---

## Extractors

Brain extracts typed atoms from raw events across two modes:

### Stream extractors (consume from Redpanda `raw.*`)

| Extractor | Source topic | Atoms produced |
|---|---|---|
| `github_extractor` | `raw.git` | `DecisionAtom`, `ReviewAtom`, `DependencyAtom`, `ThreatAtom` |
| `code_extractor` | `raw.git`, `raw.ado` | `CodeAtom`, `FunctionAtom`, `ImportAtom`, `RepoAtom` |
| `azure_devops_extractor` | `raw.ado` | `DecisionAtom`, `ReviewAtom` |
| `ide_extractor` | `raw.ide` | `IDEPromptAtom`, `AgentAtom` |
| `slack_extractor` | `raw.chat` | `DiscussionAtom`, `IntentAtom`, `IncidentAtom` |
| `governance_extractor` | `raw.governance`, `raw.ide` | `PolicyAtom`, `GovernanceTraceAtom`, `DecisionAtom` |
| `project_analysis_extractor` | `raw.pa` | `ServiceAtom`, `DataStoreAtom`, `ThreatAtom`, architecture atoms |
| `change_correlator` | `raw.ide`, `raw.git`, `raw.ado`, `raw.runtime`, `raw.generic` | `ChangeAtom`, `IntentAtom`; propagates `change_id` spine |
| `verification_extractor` | `atoms.verification` | Neo4j write-back + linkage |
| `provenance_extractor` | `atoms.provenance` | Provenance nodes + edges |
| `outcome_linker` | `atoms.merge`, `atoms.incident`, `atoms.change` | Supersedes `ProvenanceAtom` with outcomes |

### Polling extractors (scheduled, `raw.intel` → `atoms.*`, `org_id=0` global)

| Feed | Atom type | Source |
|---|---|---|
| NVD, GHSA, OSV | `ThreatAtom` | CVE databases |
| EPSS | `ExploitabilityAtom` | Exploit prediction scores |
| CISA KEV | `KnownExploitedAtom` | Known-exploited vulnerability list |
| MITRE ATT&CK | `MitreTechniqueAtom` | Adversarial tactics/techniques |
| MITRE CAPEC | `AttackPatternAtom` | Attack patterns |
| MITRE CWE | `CWEAtom` | Common weakness enumeration |
| MITRE ATLAS | `AdversarialAIAtom` | AI-specific adversarial techniques |
| MITRE D3FEND | `DefensiveTechniqueAtom` | Defensive countermeasures |
| OWASP, NIST, CIS | `ComplianceFrameworkAtom` | Compliance baselines |

All polling feeds use MinIO as a cache fallback on network failure.

---

## Linkers

Linkers read atoms from `atoms.*` topics and write typed edges into Neo4j.

### Real-time linkers (brain-linker-runtime)

| Linker | Edges created |
|---|---|
| `ast_linker` | `DEFINES` (file→function), `IMPORTS` |
| `threat_linker` | `DETECTED_IN` (threat→code), `MAPS_TO` (threat→CWE) |
| `decision_linker` | `ADDRESSES` (decision→code), `CITES_POLICY`, `CITES_RISK`, `PRODUCED_BY_AGENT` |
| `policy_match_linker` | `APPLIES_TO` (policy→code; requires Neo4j APOC) |
| `intel_overlay_linker` | `INTRODUCES_RISK`, `MAPS_TO`, `HAS_EXTERNAL_CONTEXT` (change→global intel) |
| `change_edge_linker` | Full change spine: `HAS_REVIEW`, `HAS_THREAT`, `HAS_DECISION`, `INCLUDES_DEPENDENCY`, `RATED_BY`, `CAUSED_INCIDENT`; refreshes readiness score |

### Batch linkers (brain-linker-worker, Celery)

| Task | Schedule | Purpose |
|---|---|---|
| `run_ownership` | Nightly 03:45 | Creates `OWNED_BY` edges from commit history; sets `ChangeAtom.primary_owner` |
| `refresh_materialized_views` | Nightly 03:15 | Runs `materialized_views.cypher` for performance-critical graph patterns |

---

## Learning subsystem

The learning subsystem continuously improves atom confidence over time.

| Loop | Schedule | Behavior |
|---|---|---|
| Calibration | Weekly Mon 04:00 | Per-org/per-atom-type temperature scaling and Platt scaling |
| False-positive decay | Hourly | Down-ranks confidence based on negative feedback |
| Stale decay | Nightly 02:00 | Age-based confidence decay for unreferenced atoms |
| Active learning | Every 15 min | Enqueues mid-confidence atoms to `review_queue` for human review |
| Reranker finetune | Monthly, 1st 05:00 | LoRA reranker fine-tune (eval-gated; may no-op below data threshold) |

---

## Current implementation status

| Area | Status | Notes |
|---|---|---|
| brain-api REST surface | ✅ Complete | 25+ endpoints across health, atoms, changes, decisions, verify, feedback, query, context, compliance, provenance, admin |
| Assembler + 9-step pipeline | ✅ Complete | 8 strategies; parallel fan-out; degraded-mode on timeout |
| Extractors (VCS/chat/governance) | ✅ Complete | GitHub, Azure DevOps, Slack, IDE, governance, project-analysis |
| External intel feeds | ✅ Complete | 12 feeds with MinIO cache fallback |
| Real-time linkers | ✅ Complete | 6 linkers + readiness scorer |
| Embedder | ✅ Complete | Voyage/BGE with stub fallback (no API key needed for dev) |
| Platform bridge — fork-emit | ✅ Complete | GitHub, ADO, Slack, IDE, governance, PA all fork-emit to Redpanda |
| Platform bridge — HTTP ingest | ✅ Complete | Outbox → retry → `/v1/ingest/events` with JWT + HMAC |
| Feature flags | ✅ Complete | 10 granular `BRAIN_*` flags on platform side |
| Compliance API | ✅ Complete | SOC2/ISO/EU AI Act evidence, NL query, coverage report, signed export |
| Learning scheduler | ✅ Complete | 5 loops; finetune data-dependent |
| Generic connectors | ⚠️ Partial | Admin API + polling works; webhook route not mounted on brain-api |
| Similarity linker | ⚠️ Partial | Code exists (`pgvector kNN`); not on Celery beat schedule |
| Streaming context responses | ⚠️ Partial | Accepted but not wire-streamed in V1; 60 s timeout on assembler |
| Frontend Brain UI | ⚠️ Partial | Changes list, graph view, review queue implemented; verify-agent badge depends on PR surface |

---

## Known gaps and limitations

### Infrastructure

1. **Missing Redpanda topics** — `raw.governance`, `brain.prewarm`, and `atoms.provenance` are used in code but absent from `infra/redpanda/topics.yaml`. They must be created manually with `rpk topic create` or by extending the seed script, or `init_stack.sh` will not create them automatically.

2. **HTTP ingest path does not feed the graph** — Events received at `/v1/ingest/events` are staged in `brain_raw_events` (Postgres) and not re-published to Redpanda in V1. Only events sent via `fork_emit_*` (Path A) flow through extractors and reach Neo4j.

3. **APOC dependency** — `policy_match_linker` uses Neo4j APOC procedures for inverse-path matching. The `neo4j-brain` image includes APOC, but Community Edition without APOC will fail this linker silently.

### Schema drift

4. **`EdgeType` enum gaps** — `HAS_EXTERNAL_CONTEXT` and `SIMILAR_TO` are written to Neo4j by linkers but not declared in `brain_core/edges/types.py`. `CALLS` is in `EdgeType` but not written by the current `ast_linker`.

5. **Atom model gaps** — `mitre_capec`, `mitre_atlas`, `mitre_d3fend`, `architecture_rule`, and `compliance_evidence` types have no dedicated Pydantic subclasses; external feeds emit dict-shaped atoms validated loosely.

### Functional limitations

6. **Similarity linker is not scheduled** — `similarity_linker.py` creates `SIMILAR_TO` / `SIMILAR_CHANGE` edges via pgvector, but it has no Celery beat entry. Semantic similarity edges are absent until the linker is registered.

7. **LLM-gated paths degrade gracefully** — `slack_qa`, `phase3_drift`, and the GCR narrative/hallucination-verifier loops require a configured LLM key (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY` in `.env.brain` + `llm` profile). Without one, those strategies return a reduced bundle without a narrative.

8. **Reranker finetune may no-op** — The monthly finetune loop is eval-gated and requires sufficient labelled feedback data. On new deployments it runs but produces no model update.

9. **Generic connector webhooks** — The webhook handler for generic connectors (`/v1/brain/ingest/{config_id}`) is implemented in `extractors/generic/webhook_handler.py` but not mounted on the brain-api FastAPI app. Generic data sources must use the polling path or the admin `POST /v1/admin/connectors` + promote flow.

10. **Streaming context** — `/v1/context` and `/v1/changes/{id}/timeline` do not stream results in V1. A 504 from the assembler means the assembly exceeded the timeout; the client should retry with `--skip-seed` or increase `BRAIN_ASSEMBLER_PR_TIMEOUT_MS`.

---

## Source layout

```
backend/brain/
├── api/            FastAPI application + REST routes (25+ endpoints)
├── assembler/      Context assembly pipeline (9 steps, 8 strategies)
├── core/           Shared Pydantic schemas, atom/edge types, confidence, bi-temporal
├── embedder/       Voyage/BGE/stub embedding service + reranker
├── extractors/     Raw-event → typed-atom workers
│   ├── _framework/ Celery + aiokafka runner infrastructure, PII gate, DLQ
│   ├── github/     Git / PR / review extraction
│   ├── azure_devops/ ADO PR + commit extraction
│   ├── slack/      Slack message extraction (LLM-enriched paths)
│   ├── ide/        IDE prompt + agent action extraction
│   ├── governance/ Governance verdict + policy extraction
│   ├── nvd/        CVE polling (NVD, GHSA, EPSS, CISA KEV)
│   ├── mitre/      MITRE ATT&CK / CAPEC / CWE / ATLAS / D3FEND
│   └── generic/    Connector-framework extractors + polling
├── linkers/        Atom → edge creators (real-time + batch)
├── learning/       Calibration, decay, active learning, finetune scheduler
├── mcp/            TypeScript MCP server for Cursor/Claude Code
├── infra/
│   ├── neo4j/      init.cypher + materialized_views.cypher
│   ├── postgres/   SQL migrations (embeddings, audit_log, review_queue, …)
│   ├── redpanda/   topics.yaml  ← see gap note above
│   └── litellm/    litellm_config.yaml
└── tools/          init_stack.sh · smoke.sh · print_dev_jwt.sh · seed scripts
```

---

## Related docs

- [Deployment Guide](deployment.md) — how to bring Brain up on a new host
- [Developer Guide](developer-guide.md) — how to work on Brain, workflows, ingestion paths
- [User Guide](user-guide.md) — how to use the Brain UI and REST API
- [Operations](operations.md) — monitoring, troubleshooting, scaling
