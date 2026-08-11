# Brain ingestion envelope contract (producer side)

> Companion to the consumer-side
> [`BrainContextBundle`](../../core/brain_core/bundle/context_bundle.py).
>
> See the plan `brain-context-contract` §2.2 for rationale.

This document defines the **stable producer contract** every plugin must
honour when emitting events to a `raw.<topic>` Redpanda topic. The
contract is intentionally minimal — the extractors that consume each
topic add the semantic shape on top — so any new plugin (Jira, Linear,
Notion, Sentry, etc.) can start emitting today with zero per-feature
edits downstream.

A plugin only has to do three things:

1. Choose the right `raw.<topic>` (see the per-topic JSON schemas under
   [`schemas/`](./schemas)).
2. Build an envelope that validates against the **base envelope schema**
   below.
3. Call the matching `fork_emit_raw_*` helper in
   [`services.brain_bridge.fork_emit`](../../../services/brain_bridge/fork_emit.py).

No further wiring is required. The Change Correlator, Outcome Linker,
Readiness scorer, and the seven Brain-fed features will all pick up the
new atoms automatically.

## 1. Base envelope schema

Every `raw.<topic>` envelope MUST carry the following top-level fields:

| Field        | Type                | Required | Notes                                                                                                  |
|--------------|---------------------|----------|--------------------------------------------------------------------------------------------------------|
| `org_id`     | `integer` (≥ 1)     | **yes**  | Multi-tenant scope. Used as the Kafka key for ordering and as the RBAC discriminator on every read.    |
| `kind`       | `string`            | **yes**  | The event subtype within the topic (e.g. `pr_open`, `ticket_created`, `deployment_status`, …).         |
| `event_time` | `string` (ISO-8601) | **yes**  | Wall-clock time of the world event. Used for bi-temporal queries; ingest_time is stamped by the framework. |
| `actor`      | `string`            | **yes**  | Source-native handle of who/what generated the event (`user.login`, `service_account:...`, etc.).      |
| `repo`       | `string`            | **yes¹** | Repo identifier (`org/repo`) when applicable. Set to `""` for org-wide events with no repo context.    |
| `payload`    | `object`            | **yes**  | Topic-specific event body. Validated by the per-topic schema; see [`schemas/`](./schemas).             |

¹ `repo` is structurally required so the platform can route + RBAC every
envelope uniformly, even when the value is empty for org-wide events
(e.g. `raw.customer` health-score updates). Per-topic schemas may
override the empty-string default with a stricter rule.

Optional, but strongly encouraged fields:

| Field          | Type             | Notes                                                                                       |
|----------------|------------------|---------------------------------------------------------------------------------------------|
| `change_id`    | `string`         | If the producer can mint or recognise a `chg_*` ULID, set it here so the correlator can skip lookup. |
| `source`       | `string`         | Plugin identifier (e.g. `github`, `salesforce`, `pagerduty`). Defaults to the topic name.   |
| `external_id`  | `string`         | Source-native primary key (PR number, ticket id, ...). Enables idempotent re-emit.          |
| `request_id`   | `string`         | Plumbed into the extractor context for tracing.                                             |
| `raw`          | `object`         | The original webhook body for replay / debugging. Stripped before atom persistence.         |

## 2. Validation contract

The extractor framework runs **schema validation before parse**. A
malformed envelope:

- raises a structured error (extractor metrics: `validation_failed`),
- emits one DLQ row tagged `reason=schema_violation` with the offending
  fields,
- **never** crashes the consume loop. The next message is processed.

Schemas live under [`schemas/raw.<topic>.json`](./schemas) and follow
[JSON Schema Draft-07](https://json-schema.org/specification-links.html#draft-7).
Each topic schema starts from the base envelope contract above and
adds a `payload` schema that captures the events that topic accepts.

## 3. Topic catalogue

| Topic             | Producers (today / future)                                  | Primary atom outputs                                                                  |
|-------------------|-------------------------------------------------------------|---------------------------------------------------------------------------------------|
| `raw.git`         | GitHub plugin (existing), GitLab plugin (future)            | `CodeAtom`, `FunctionAtom`, `DecisionAtom`, `ReviewAtom`, `MergeAtom`, `DependencyAtom`, `ThreatAtom`, **`CiRunAtom`**, **`BuildArtifactAtom`**, **`DeployAtom`**, **`ReleaseAtom`**, **`RollbackAtom`** |
| `raw.ado`         | Azure DevOps plugin                                         | `DecisionAtom`, `ReviewAtom`                                                          |
| `raw.ide`         | Cursor / Claude Code / Antigravity sidecar                  | `IDEPromptAtom`, `AgentAtom`, `IntentAtom`                                            |
| `raw.pa`          | Project Analysis pipeline                                   | `ServiceAtom`, `DataStoreAtom`, `TrustBoundaryAtom`, `ThreatAtom`                     |
| `raw.chat`        | Slack plugin (existing), Discord/Teams (future)             | `DiscussionAtom`, `IncidentAtom`, `MeetingDecisionAtom`                               |
| `raw.ticket`      | Jira / Linear / Asana / GitHub-issues (future)              | `TicketAtom`, `EpicAtom`, `SprintAtom`, `OkrAtom`, `RoadmapItemAtom`                  |
| `raw.docs`        | Confluence / Notion / repo-docs (future)                    | `DocumentAtom`, `RfcAtom`, `AdrAtom`, `PatternAtom`, `AntipatternAtom`, `LibraryRecommendationAtom` |
| `raw.runtime`     | Sentry / PagerDuty / Datadog / OpsGenie (future)            | `IncidentAtom`, `RuntimeErrorAtom`, `AlertAtom`, `PerformanceAtom`, `SloBudgetAtom`, `OnCallAtom` |
| `raw.scan`        | Snyk / Semgrep / GitGuardian / Trivy (future)               | `ThreatAtom`, `SecretLeakAtom`, `LicenseAtom`, `SbomAtom`                             |
| `raw.governance`  | Platform governance routes (existing)                       | `GovernanceTraceAtom`, `PolicyAtom`, `DecisionAtom`                                   |
| `raw.customer`    | Salesforce / HubSpot / Zendesk (future)                     | `CustomerAtom`, `CustomerImpactAtom`, `CommitmentAtom`, `BusinessMetricAtom`          |
| `raw.cloud_audit` | CloudTrail / GCP audit / Azure activity logs (future)       | `AccessGrantAtom`, `JitAccessAtom`, `PermissionRequestAtom`                           |
| `raw.infra`       | Terraform / Pulumi / Crossplane / k8s controllers (future)  | `ServiceAtom`, `DataStoreAtom`, `TrustBoundaryAtom`, `CapacityAtom`, `FeatureFlagAtom`|
| `raw.intel`       | NVD / GHSA / KEV / EPSS / MITRE poller (existing)           | `ExternalIntelAtom`, `ExploitabilityAtom`, `KnownExploitedAtom`, MITRE family         |
| `raw.generic`     | Generic connector framework (existing)                      | varies per config                                                                     |

The full per-topic JSON Schemas live alongside this file under
[`schemas/`](./schemas). Adding a new topic requires:

1. Append a new entry to `topics.yaml`.
2. Add `schemas/raw.<topic>.json` here.
3. Update this table.
4. Add a thin `fork_emit_raw_<topic>` helper.
5. Add a skeleton extractor under `extractors/<topic>_extractor/`.

That is the entire enterprise "new source onboarding" checklist.

## 4. Versioning

The envelope schema version is implicit in the per-topic schema's
`$id` field. We do not currently break the base envelope — any change
to the fields in §1 must follow the standard ADR process. Per-topic
schemas may evolve more freely; the extractors are responsible for
back-compat handling.

## 5. Examples

A minimal valid `raw.ticket` envelope:

```json
{
  "org_id": 7,
  "kind": "ticket_created",
  "event_time": "2026-05-27T07:31:14.123Z",
  "actor": "alice",
  "repo": "",
  "source": "jira",
  "external_id": "ENG-1234",
  "payload": {
    "title": "Fix login redirect",
    "status": "open",
    "assignee": "alice",
    "labels": ["frontend", "auth"]
  }
}
```

A minimal valid `raw.governance` envelope:

```json
{
  "org_id": 7,
  "kind": "verdict",
  "event_time": "2026-05-27T07:31:14.123Z",
  "actor": "alice@example.com",
  "repo": "",
  "trace_id": "trc_01HZ...",
  "payload": {
    "verdict": "allow",
    "surface": "ide_hook",
    "summary": "Action permitted"
  }
}
```
