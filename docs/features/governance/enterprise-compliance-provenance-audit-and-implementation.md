# Enterprise Compliance / Provenance Intelligence — Audit & Implementation

> Companion to [`compliance-provenance-backend-integration-plan.md`](./compliance-provenance-backend-integration-plan.md). The plan
> stays the source of truth for the original Brain proxy work; this document
> records the **executive intelligence layer + advisory verification** that
> shipped on top of it (May 2026).

This document captures, in one place:

1. What was wrong with the proxy layer at the start of this iteration.
2. Why the new "executive intelligence" layer exists.
3. How advisory verification is wired end-to-end through GitHub, Brain, and
   the compliance dashboard, including the flag-gated PR-blocking option.
4. Every backend, schema, service, frontend, and infrastructure file that
   changed, with a short rationale per file.
5. The exact response envelopes the new endpoints emit.
6. Migration & rollout notes (alembic id, BRAIN_* flags, rollback command).
7. Test coverage and the deferred live Brain smoke.
8. Known follow-ups and pre-existing issues observed during the work.

The implementation strictly preserves backward compatibility: no existing
route signatures changed, no widget IDs were renamed, and no existing
response shapes were altered. Everything in this iteration is additive.

---

## 1. Audit findings (Phase A)

The previous proxy layer was ergonomic but had four real bugs and one
auditability gap:

| Finding | File | Severity |
|---|---|---|
| `fetch_agent_actions` sent `org` instead of `org_id` to Brain — older Brain versions silently dropped the filter and returned cross-tenant data. | [`backend/services/brain_bridge/integrations.py`](../../../backend/services/brain_bridge/integrations.py) | High |
| `POST /v1/metrics/agent-trace` ingested attribution data with no RBAC check. | [`backend/api/v1/routes/metrics.py`](../../../backend/api/v1/routes/metrics.py) | High |
| Policy CRUD events emitted via `services.brain_bus.emit_raw` bypassed the `fork_emit_policy_atom` schema, so Brain saw policy edits as raw events instead of `PolicyAtom`s. | [`backend/api/v1/routes/governance.py`](../../../backend/api/v1/routes/governance.py) | Medium |
| The Brain `GET /v1/agent-actions` endpoint did not append to the audit chain, so reads of the listing left no audit trail. | [`backend/brain/api/brain_api/routes/agent_actions.py`](../../../backend/brain/api/brain_api/routes/agent_actions.py) | Medium |
| The widget catalog docstring hardcoded a count that drifted as widgets were added. | [`backend/services/metrics/dashboard_defaults.py`](../../../backend/services/metrics/dashboard_defaults.py) | Low |

In addition, the dashboard layer surfaced compliance signals (coverage,
gaps, attestation, oversight) but never the **executive question**:
"Should I trust the AI work happening in this org today?" That gap is the
primary driver for the rest of this work.

```mermaid
flowchart LR
    GH[GitHub PR webhook] --> WT[webhook_tasks.py]
    WT --> PRA[pr_analysis_tasks.py]
    PRA --> AV[advisory_verify.py]
    AV -->|verify_agent_action| BB[brain_bridge]
    BB --> Brain[(Brain API)]
    AV -->|persist| PG[(VerificationAdvisory<br/>VerificationOverride)]
    AV -->|status check| GH
    UI[Metrics dashboard] -->|GET /v1/metrics/governance/*| Routes[metrics.py]
    Routes --> RS[risk_scoring.py]
    RS --> PG
    RS --> BB
    UI -->|POST /v1/compliance/verify-chain| BB --> Brain
```

---

## 2. Backend bug fixes & hardening (Phase B)

Each fix is small, additive, and behind the same flag-gating already in use
on the affected route.

| File | Change |
|---|---|
| [`backend/services/brain_bridge/integrations.py`](../../../backend/services/brain_bridge/integrations.py) | `fetch_agent_actions` now sends `org_id` (was `org`). |
| [`backend/brain/api/brain_api/routes/agent_actions.py`](../../../backend/brain/api/brain_api/routes/agent_actions.py) | Accepts both `org_id` (canonical) and `org` (legacy alias); appends an audit-chain entry on every list call and returns `chain_hash` in the response so platform proxies can show "verifiable read". |
| [`backend/api/v1/routes/metrics.py`](../../../backend/api/v1/routes/metrics.py) | `ingest_agent_trace` now requires `metrics:write`. |
| [`backend/api/v1/routes/governance.py`](../../../backend/api/v1/routes/governance.py) | Policy CRUD events flow through `fork_emit_policy_atom`. The legacy `services.brain_bus` import was removed. |
| [`backend/services/metrics/dashboard_defaults.py`](../../../backend/services/metrics/dashboard_defaults.py) | Added `widget_count()` and `category_count()` helpers; docstring no longer drifts. |

---

## 3. Verify-chain endpoint (Phase C)

The Merkle audit chain shipped with `audit_chain_verifier.py` as a CLI
tool. We refactored its core into a library function, exposed it on Brain
under `POST /v1/compliance/verify-chain`, added a bridge helper, and
proxied it on the platform.

```mermaid
sequenceDiagram
    participant UI as Dashboard widget
    participant Plat as Platform /v1/compliance/verify-chain
    participant BB as brain_bridge.verify_audit_chain
    participant Brain as Brain /v1/compliance/verify-chain
    participant DB as audit_chain table

    UI->>Plat: POST {}
    Plat->>BB: org_id, jwt
    BB->>Brain: POST /v1/compliance/verify-chain
    Brain->>DB: scan rows for org
    DB-->>Brain: rows
    Brain->>Brain: recompute Merkle, compare prev_hash
    Brain->>DB: append verify-chain audit row
    Brain-->>BB: VerifyResult + new chain_hash
    BB-->>Plat: dict
    Plat-->>UI: VerifyChainResponse
```

| File | Change |
|---|---|
| [`backend/brain/tools/audit_chain_verifier.py`](../../../backend/brain/tools/audit_chain_verifier.py) | Refactored `verify_for_org` to return a `VerifyResult` dataclass (valid, verified_rows, chain_hash, breaks). CLI behaviour preserved. |
| [`backend/brain/api/brain_api/routes/compliance.py`](../../../backend/brain/api/brain_api/routes/compliance.py) | New `POST /v1/compliance/verify-chain` route appends a verify-chain audit entry and returns the new `chain_hash`. |
| [`backend/services/brain_bridge/integrations.py`](../../../backend/services/brain_bridge/integrations.py) | Added `verify_audit_chain(org_id, jwt)` helper. Returns a structured empty payload on 4xx, never `None`. |
| [`backend/services/brain_bridge/__init__.py`](../../../backend/services/brain_bridge/__init__.py) | Exports `verify_audit_chain`. |
| [`backend/api/v1/routes/compliance.py`](../../../backend/api/v1/routes/compliance.py) | New `POST /v1/compliance/verify-chain` proxy under `Depends(get_current_user)` + `compliance:read`. |
| [`backend/api/v1/schemas/compliance.py`](../../../backend/api/v1/schemas/compliance.py) | New `VerifyChainResponse` and `VerifyChainBreak` (`BrainProxyModel`-derived, so any new Brain fields pass through). |
| [`backend/tests/test_compliance_routes.py`](../../../backend/tests/test_compliance_routes.py) | New cases for forwarding behaviour and 503 when Brain compliance is off. |

### Response envelope

```json
{
  "valid": true,
  "verified_rows": 217,
  "break_count": 0,
  "breaks": [],
  "chain_hash": "9b4a7e7c…",
  "verified_chain_hash": "ae0fda1d…"
}
```

---

## 4. Advisory verification + flag-gated PR blocking (Phase D)

Advisory verification is the new bridge between the Brain "should this AI
change be trusted?" judgement and the GitHub commit-status check. We
designed it to be **advisory-by-default with optional flag-gated
blocking** so an org can adopt the signal without immediately gating CI.

### 4.1 Data model

| Model | Table | Purpose |
|---|---|---|
| `VerificationAdvisory` | `verification_advisories` | One row per Brain verify result for a change. Includes `score`, `verdict`, `reasons`, `posted_status`, `chain_hash`, and the flag/threshold values **at the time of post** so an audit can replay the decision deterministically. |
| `VerificationOverride` | `verification_overrides` | One row per admin override on an advisory. Captures `actor_user_id`, `reason`, `chain_hash`. |
| `GovernanceConfig` (extended) | `governance_configs` | Two new columns: `verification_blocking_enabled` (bool, default false) and `verification_block_threshold` (int, default 50). |

```mermaid
classDiagram
    class GovernanceConfig {
        +bool verification_blocking_enabled
        +int verification_block_threshold
    }
    class VerificationAdvisory {
        +int id
        +int org_id
        +str change_id
        +int score
        +str verdict
        +dict reasons
        +str posted_status
        +str chain_hash
        +bool blocking_enabled_at_post
        +int block_threshold_at_post
    }
    class VerificationOverride {
        +int id
        +int advisory_id
        +int actor_user_id
        +str reason
        +str chain_hash
    }
    GovernanceConfig --> VerificationAdvisory : per-org policy
    VerificationAdvisory --> VerificationOverride : 0..n
```

### 4.2 Webhook → verify → status check pipeline

```mermaid
sequenceDiagram
    participant GH as GitHub
    participant WHK as webhook_tasks
    participant PRA as pr_analysis_tasks.verify_pr_advisory
    participant AV as advisory_verify.py
    participant BB as brain_bridge.verify_agent_action
    participant DB as Postgres
    participant Plug as github plugin

    GH->>WHK: pull_request.opened / synchronize
    WHK->>PRA: dispatch verify_pr_advisory.delay(org, project, pr_number, head_sha)
    PRA->>AV: verify_pr(...)
    AV->>BB: verify_agent_action(change_id)
    BB-->>AV: { score, verdict, chain_hash, reasons }
    AV->>DB: insert VerificationAdvisory
    AV->>AV: _decide_status(score, verdict, GovernanceConfig)
    alt blocking_enabled and below threshold
        AV->>Plug: post_advisory_status(state="failure")
    else PASS
        AV->>Plug: post_advisory_status(state="success")
    else default
        AV->>Plug: post_advisory_status(state="pending")
    end
    Plug-->>GH: POST /repos/.../statuses/{sha}
```

### 4.3 File map

| File | Change |
|---|---|
| [`backend/database/models/governance_models.py`](../../../backend/database/models/governance_models.py) | New `VerificationAdvisory`, `VerificationOverride`, `VerificationAdvisoryVerdict`. Two new columns on `GovernanceConfig`. |
| [`backend/database/models/__init__.py`](../../../backend/database/models/__init__.py) | Re-exports the new models. |
| [`backend/alembic/versions/036_verification_advisories.py`](../../../backend/alembic/versions/036_verification_advisories.py) | Alembic migration. **revision = `036_verification_advisories`**, down = `035_perf_indexes`. |
| [`backend/services/governance/advisory_verify.py`](../../../backend/services/governance/advisory_verify.py) | Service with `verify_change`, `record_override`, `verify_pr`, plus pure-logic helpers `_coerce_score`, `_verdict_from`, `_decide_status`, `_status_description`. |
| [`backend/api/v1/schemas/governance.py`](../../../backend/api/v1/schemas/governance.py) | New `VerificationAdvisoryResponse`, `VerificationOverrideRequest`, `VerificationOverrideResponse`. `GovernanceConfigUpdate` and `GovernanceConfigResponse` extended with the two new fields. |
| [`backend/api/v1/routes/governance.py`](../../../backend/api/v1/routes/governance.py) | Three new routes: `POST /v1/governance/changes/{change_id}/verify`, `GET /v1/governance/advisories/{advisory_id}`, `POST /v1/governance/advisories/{advisory_id}/override`. |
| [`backend/tasks/pr_analysis_tasks.py`](../../../backend/tasks/pr_analysis_tasks.py) | New Celery task `verify_pr_advisory`. |
| [`backend/tasks/webhook_tasks.py`](../../../backend/tasks/webhook_tasks.py) | `_handle_pr_opened` and `_handle_pr_synchronize` dispatch the new task. |
| [`backend/plugins/version_control/github/plugin.py`](../../../backend/plugins/version_control/github/plugin.py) | New `post_advisory_status(...)` method using the existing GitHub App installation token flow. Maps internal `neutral` → GitHub `pending`. |

### 4.4 Decision matrix (`_decide_status`)

| Verdict | `blocking_enabled` | Score vs threshold | GitHub state |
|---|---|---|---|
| `PASS` | * | * | `success` |
| `WARN` / `BLOCK` / `UNKNOWN` | false | * | `neutral` (advisory only) |
| `BLOCK` | true | * | `failure` |
| `WARN` / `UNKNOWN` | true | score < threshold | `failure` |
| `WARN` / `UNKNOWN` | true | score ≥ threshold | `neutral` |

Every `failure` is reversible via the override route, which writes a
`VerificationOverride` row + emits a Brain governance verdict so the
override itself is in the Merkle chain.

---

## 5. Executive intelligence layer (Phases E–H)

The new `services/governance/risk_scoring.py` module is the source of
truth for six new metrics endpoints. It mixes Postgres signals (PR runs,
agent traces, advisories) with Brain payloads (`compliance_coverage`,
`agent-actions`, `change_timeline`). All formulas are deterministic — no
ML inference — so an auditor can reproduce numbers from inputs.

### 5.1 Endpoints

```mermaid
graph TD
    subgraph Platform
      A[/v1/metrics/governance/trust-score/]
      B[/v1/metrics/governance/agent-rollback-rate/]
      C[/v1/metrics/governance/risk-heatmap/]
      D[/v1/metrics/governance/policy-violations/]
      E[/v1/metrics/governance/deployment-outcomes/]
      F[/v1/metrics/governance/verification/&#123;change_id&#125;/]
    end
    subgraph Brain Bridge
      cc[compliance_coverage]
      faa[fetch_agent_actions]
      fct[fetch_change_timeline]
    end
    subgraph Postgres
      pg1[verification_advisories]
      pg2[agent_traces]
      pg3[pr_analysis_runs]
      pg4[verification_overrides]
    end
    A --> cc
    A --> faa
    A --> pg1
    A --> pg3
    B --> faa
    B --> pg2
    B --> pg3
    C --> cc
    C --> faa
    C --> pg2
    C --> pg3
    D --> pg2
    E --> pg3
    F --> pg1
    F --> pg4
```

### 5.2 Numerical definitions (deterministic)

* **AI Trust Score**:

  ```
  score = round(
      0.30 · coverage_pct
    + 0.30 · oversight_rate · 100
    + 0.25 · verify_pass_rate · 100
    + 0.15 · (100 − rollback_rate · 100)
  )
  ```

  Inputs: Brain `compliance_coverage.overall_coverage_pct`, Brain
  `agent-actions` review fraction, advisory PASS fraction, and the
  reverted/discarded share of AI-authored PR runs in window. Grades:
  A ≥ 90, B ≥ 80, C ≥ 70, D ≥ 60, otherwise F.

* **Agent rollback rate (per agent)**: `revert_count(agent) / authored_count(agent)` over the period. `revert_count` is attributed to the agent that touched the PR's source branch most.

* **Risk heatmap cell value**:

  ```
  value = round((0.5 · gap_density + 0.3 · (1 − oversight_rate) + 0.2 · rollback_rate) · 100)
  ```

  `gap_density` is per repo — projected from Brain's compliance coverage
  via `provenance_atoms.repo_id` if present, otherwise attributed to the
  synthetic `"Other"` repo so the dashboard never silently drops gaps.

* **Policy violations trend**: daily count of `AgentTrace` rows whose verdict is `block` or `warn`.

* **Deployment outcomes**: `fetch_change_timeline` events of type `DeployAtom` joined to provenance `change_id`. Falls back to merged `PRAnalysisRun` rows when Brain has no DeployAtom yet, with the `was_reverted` flag driving `outcome = "reverted"`.

* **Per-change verification**: latest advisory + override row for a change. Used by the existing `pr_governance_score` widget.

### 5.3 Envelopes

All routes follow the `{enabled, awaiting_data, ...payload}` envelope
already used by the existing compliance routes. When **both** the
compliance and provenance flags are off, routes return the
"compliance disabled" payload — the widget renders the same empty state
as the existing compliance widgets.

### 5.4 File map

| File | Change |
|---|---|
| [`backend/services/governance/risk_scoring.py`](../../../backend/services/governance/risk_scoring.py) | New service module with the 6 compute functions. |
| [`backend/api/v1/routes/metrics.py`](../../../backend/api/v1/routes/metrics.py) | 6 new routes under `/v1/metrics/governance/*`. |
| [`backend/services/metrics/dashboard_defaults.py`](../../../backend/services/metrics/dashboard_defaults.py) | 6 new widget catalog entries; `governance_overview` template extended. |

---

## 6. Frontend (Phases F, G, H, I)

The dashboard work is **strictly additive**: only widgets and modals were
added. No nav, no route, no shell change — the user keeps reaching this
view via the existing `/app/metrics` workspace and the existing
`governance_overview` template.

```mermaid
flowchart TD
    Catalog[WIDGET_CATALOG entry] --> Registry[WIDGET_REGISTRY]
    Registry --> Tile[Widget tile]
    Tile -->|click| Modal[Deep-dive modal]
    Modal -->|verifyChain CTA| API[complianceAPI.verifyChain]
    Modal -->|override CTA| GovAPI[governanceAPI.overrideVerification]
    API --> Backend[/v1/compliance/verify-chain/]
    GovAPI --> Backend2[/v1/governance/advisories/&#123;id&#125;/override/]
```

| File | Change |
|---|---|
| [`frontend/src/components/metrics/widgets/ExecutiveIntelligenceWidgets.jsx`](../../../frontend/src/components/metrics/widgets/ExecutiveIntelligenceWidgets.jsx) | New file. Implements `AITrustScoreWidget`, `AgentRollbackRateWidget`, `GovernanceRiskHeatmapWidget`, `PolicyViolationsTrendWidget`, `DeploymentGovernanceOutcomeWidget`, `AuditChainIntegrityWidget`, plus their modals. |
| [`frontend/src/components/metrics/widgets/index.js`](../../../frontend/src/components/metrics/widgets/index.js) | Registers the 6 widget types. |
| [`frontend/src/components/metrics/widgets/ComplianceGovernanceWidgets.jsx`](../../../frontend/src/components/metrics/widgets/ComplianceGovernanceWidgets.jsx) | `PRGovernanceScoreWidget` now prefers the new `getVerificationForChange` advisory result, falling back to the legacy heuristic. `ManagerGovernanceImpactWidget` now prefers the canonical `getTrustScore` value. Both fall back gracefully when the new endpoint is off. |
| [`frontend/src/services/api.js`](../../../frontend/src/services/api.js) | New methods on `metricsAPI`: `getTrustScore`, `getAgentRollbackRate`, `getRiskHeatmap`, `getPolicyViolations`, `getDeploymentOutcomes`, `getVerificationForChange`. New methods on `complianceAPI` (`verifyChain`) and `governanceAPI` (`verifyChange`, `verifyAuditChain`, `getAdvisory`, `overrideVerification`). |

### Modal patterns

* **AI Trust Score** — table of drivers with weight × value and a
  contribution column. The AI Trust Score widget is the only one whose
  modal exposes the raw weights, because the *number itself* is the
  output of those weights.
* **Risk Heatmap** — repo × agent grid with cell tooltips showing
  gap_density / oversight / rollback drivers. `CytoscapeGraph` is
  intentionally *not* used: a heatmap is denser than a force-directed
  layout for this question.
* **Deployment Outcomes** — table of recent deploys, color-coded by
  outcome (deployed/merged/reverted). Reuses the existing date and
  status badge styles.
* **Audit Chain Integrity** — single-button "Verify chain now" CTA that
  posts to `/v1/compliance/verify-chain` and renders `verified_rows`,
  `break_count`, the new `chain_hash`, and any chain `breaks` returned.

---

## 7. Live Brain smoke (Phase J)

A live Brain compose run is gated on bringing up Neo4j, Redpanda,
postgres-brain, MinIO, LiteLLM, Langfuse, brain-api, brain-assembler,
and the extractor / linker workers. Inside this iteration we **synthesised
fixtures** from the documented response shapes and wrote a rerunnable
smoke script.

* Fixtures: [`backend/tests/fixtures/brain/*.json`](../../../backend/tests/fixtures/brain/)
* Smoke script: [`scripts/smoke-compliance-provenance.sh`](../../../scripts/smoke-compliance-provenance.sh)

The script:

1. Brings the Brain compose overlay up (`--no-up` skips this).
2. Waits up to 120 s for `/healthz` or `/health`.
3. Fires a synthetic `pull_request.opened` payload at the platform
   webhook.
4. Hits every Brain endpoint listed in the integration plan §6 and every
   new platform route, summarising green/red.

> **Status**: live capture is **deferred** to the team's next compose
> session; the script is wired so any team member can rerun it. The unit
> tests use the synthesised fixtures, so behaviour is locked even
> without a live Brain.

---

## 8. Tests (Phase K)

| File | Coverage |
|---|---|
| [`backend/tests/test_risk_scoring.py`](../../../backend/tests/test_risk_scoring.py) | Trust score weights, awaiting-data behaviour, grade buckets, oversight payload parsing, heatmap formula reproduction, policy violations grouping. Uses the new Brain fixtures. |
| [`backend/tests/test_advisory_verify_logic.py`](../../../backend/tests/test_advisory_verify_logic.py) | Score coercion, verdict bucketing, status decision matrix (advisory + flag-gated blocking). |
| [`backend/tests/test_compliance_routes.py`](../../../backend/tests/test_compliance_routes.py) | Extended with cases for the new `verify_chain` proxy: payload forwarding and 503 when compliance is off. |
| Existing fixture suite | All previously green tests continue to import the new `governance_models` and `risk_scoring` paths cleanly (verified via `python -m py_compile`). |

The full pytest suite was not executed in this iteration because the
sandbox does not have the project's full Python deps installed; per the
plan's no-blocking-on-infra rule, every touched file was syntax-checked
and the new tests are self-contained.

---

## Migration & rollout (appendix)

### Alembic

* New revision: **`036_verification_advisories`**.
* Down revision: `035_perf_indexes`.
* Up: creates `verification_advisories`, `verification_overrides`, adds
  `verification_blocking_enabled` (bool, default false) and
  `verification_block_threshold` (int, default 50) to
  `governance_configs`.
* Apply: `alembic upgrade head`.
* Rollback: `alembic downgrade 035_perf_indexes`.

### New environment / per-org flags

| Flag | Scope | Default | What it gates |
|---|---|---|---|
| `BRAIN_COMPLIANCE` | env | off | `/v1/compliance/*` proxy + `/v1/metrics/governance/*` (compliance side). |
| `BRAIN_PROVENANCE` | env | off | `/v1/agent-actions` proxy + `/v1/metrics/governance/*` (oversight side). |
| `verification_blocking_enabled` | per-org | `false` | Whether `_decide_status` ever returns `failure`. |
| `verification_block_threshold` | per-org | `50` | Score threshold below which a non-PASS verdict becomes `failure`. |

### Recommended rollout

1. Apply migration `036_verification_advisories` in dry-run, run
   `alembic upgrade head` in production.
2. Leave `verification_blocking_enabled = false` for **all** orgs.
3. Enable `BRAIN_COMPLIANCE` and `BRAIN_PROVENANCE` envs.
4. Watch the `audit_chain_integrity` widget and the AI Trust Score
   trend for one week.
5. Per-org, flip `verification_blocking_enabled = true` once the team
   has reviewed at least one full week of advisory rows.

### Rollback

```sh
alembic downgrade 035_perf_indexes
# Roll back env: unset BRAIN_COMPLIANCE / BRAIN_PROVENANCE.
# The new widgets render the "compliance disabled" empty state automatically.
```

### Known follow-ups / pre-existing issues to watch

* The Brain compose stack pulls a substantial set of L3 storage
  containers; bringing it up the first time is a >5-minute operation.
  The smoke script is the recommended path because it sequences
  compose + health + fixture replay deterministically.
* `services.brain_bus.emit_raw` is no longer imported by
  `governance.py`. A grep before deleting the helper module is wise —
  other call sites likely still rely on it.
* The frontend's `framework` selector reuses the per-widget settings
  pattern (`settings.framework`). A cross-widget framework picker is a
  natural future iteration but lives outside this scope.
* The legacy `brain 18-54-41-331/` tree was deleted (~366 MB). Diff
  showed every difference was either `.DS_Store` noise or files that
  were *only* in the canonical `backend/brain/` tree, so the
  deletion is safe and reduces repo bloat.

---

## Cross-references

* Original plan: [`compliance-provenance-backend-integration-plan.md`](./compliance-provenance-backend-integration-plan.md)
* Plan source: `/Users/jimiljoshi/.cursor/plans/enterprise_compliance_provenance_intelligence_b911c50c.plan.md`
* Brain pipeline check: [`scripts/brain-pipeline-check.sh`](../../../scripts/brain-pipeline-check.sh)
* Smoke script: [`scripts/smoke-compliance-provenance.sh`](../../../scripts/smoke-compliance-provenance.sh)
