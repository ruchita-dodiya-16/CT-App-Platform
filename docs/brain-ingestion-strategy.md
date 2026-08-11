# Brain Data Ingestion Strategy
## The complete plan to make Brain behave like a coworker who knows the org

> This is the final ingestion plan. It answers three questions:
>
> 1. **What atoms do we ingest from where**, so Brain has the full picture?
> 2. **For each feature layer**, which atoms surface, delivered how, and what creates a day-1 wow moment?
> 3. **How do layers fuse** so the answer is always richer than any single source?
>
> Sections marked **(NEW)** are additions beyond the original 7-layer plan, closing the gaps that prevent Brain from acting as an organizational coworker.

---

## Mental model: the Brain as a bi-temporal knowledge graph

The Brain stores immutable, time-stamped **atoms** linked by typed edges in Neo4j.
Every atom carries `org_id`, `change_id`, `event_time`, and `valid_from/valid_to` (bi-temporal).
The atoms fall into seven tiers:

| Tier | Atoms | What they encode |
|------|-------|-----------------|
| **Identity & expertise** | `PersonAtom`, `TeamAtom`, `ExpertiseAtom` *(new)* | Who owns/touches what; who knows what best |
| **Code & architecture** | `CodeAtom`, `FunctionAtom`, `RepoAtom`, `ServiceAtom`, `DataStoreAtom`, `TrustBoundaryAtom`, `ArchitectureRuleAtom`, `DependencyAtom`, `TestAtom`, `SbomAtom` *(new)*, `LicenseAtom` *(new)*, `FeatureFlagAtom` *(new)* | The shape of the system |
| **Change & decision** | `ChangeAtom`, `DecisionAtom`, `ReviewAtom`, `MergeAtom`, `VerificationAtom`, `AgentAtom`, `IdePromptAtom`, `IntentAtom` | What happened, why, who verified |
| **Risk & compliance** | `ThreatAtom`, `PolicyAtom`, `GovernanceTraceAtom`, `ProvenanceAtom`, `ComplianceEvidenceAtom`, `ExternalIntelAtom`, `KnownExploitedAtom`, `ExploitabilityAtom`, `CweAtom`, `MitreTechniqueAtom`, `MitreCapecAtom`, `MitreAtlasAtom`, `DefensiveTechniqueAtom`, `AttackPatternAtom`, `AdversarialAiAtom`, `ComplianceFrameworkAtom`, `SecretLeakAtom` *(new)*, `DataClassificationAtom` *(new)*, `PolicyExceptionAtom` *(new)*, `CommitmentAtom` *(new)* | Risks, policies, evidence, defenses, contractual obligations |
| **Operations** | `IncidentAtom`, `PostmortemAtom` *(new)*, `RuntimeErrorAtom` *(new)*, `AlertAtom` *(new)*, `SloBudgetAtom` *(new)*, `PerformanceAtom` *(new)*, `CiRunAtom` *(new)*, `DeployAtom` *(new)*, `ReleaseAtom` *(new)*, `RollbackAtom` *(new)*, `CanaryAtom` *(new)*, `CapacityAtom` *(new)*, `BuildArtifactAtom` *(new)*, `CostAtom` *(new)* | What ran, broke, recovered, what it cost |
| **Business & process** | `TicketAtom` *(new)*, `EpicAtom` *(new)*, `SprintAtom` *(new)*, `OkrAtom` *(new)*, `RoadmapItemAtom` *(new)*, `CustomerAtom` *(new)*, `CustomerImpactAtom` *(new)*, `BusinessMetricAtom` *(new)*, `OnCallAtom` *(new)*, `TimeWindowAtom` *(new)* | Why this work matters, when it can ship, who it affects |
| **Knowledge & discussion** | `DiscussionAtom`, `FeedbackAtom`, `DocumentAtom` *(new)*, `RfcAtom` *(new)*, `AdrAtom` *(new)*, `RunbookAtom` *(new)*, `MeetingDecisionAtom` *(new)*, `PatternAtom` *(new)*, `AntipatternAtom` *(new)*, `LibraryRecommendationAtom` *(new)* | Institutional memory of design, decisions, idioms |
| **Access & presence** | `AccessGrantAtom` *(new)*, `JitAccessAtom` *(new)*, `PermissionRequestAtom` *(new)*, `LiveActivityAtom` *(new)*, `PresenceAtom` *(new)* | Who has access, who's actively working where |

A **delivery budget** sits on every Brain query (see `integrations.py`):

| Use case | Budget | Flag |
|----------|--------|------|
| IDE hook enrichment | 500 ms | `ide_guidance` |
| Agent verification | 600 ms–2 s | `verify_agent` |
| PR review bundle | 850 ms | `pr_analysis` |
| Provenance fetch | 3 s | `provenance` |
| Ask the Brain | 1.5 s warm / 3 s cold | `brain_ask` |
| Proactive notification *(new)* | 100 ms publish, async render | `proactive_brain` |

Everything below respects these budgets. Heavier queries are pre-warmed or async.

---

## (NEW) Ingestion audit: what we ingest today vs. what we must ingest

The 7 layers below describe what to do with atoms. **But many of those atoms never get created today**, because the source connectors don't exist. This is the silent gap that makes Brain feel like a partial product instead of a coworker.

### What's working today

| Source | Plugin | Extractor | Atoms produced |
|--------|--------|-----------|----------------|
| GitHub (PRs, pushes, reviews, releases, workflow_run, check_run, deployment) | `github` | `github_extractor` (partial) | `ChangeAtom`, `DecisionAtom`, `ReviewAtom`, `MergeAtom` — but `CiRunAtom`/`DeployAtom`/`ReleaseAtom`/`RollbackAtom` not yet materialized |
| Azure DevOps | `azure_devops` | `azure_devops_extractor` | Same as GitHub, parity in progress |
| Slack | `chat/slack` | `slack_extractor` | `DiscussionAtom`, `FeedbackAtom` (reactions wired but not called) |
| Cursor / Claude Code / Antigravity IDEs | `ide/*` | `ide_extractor` | `IdePromptAtom`, `AgentAtom` (sparse — fork-emit payload is broken; Phase A in `brain-sdlc-moat` fixes) |
| Internal project-analysis pipeline | n/a | `project_analysis_extractor` | `ThreatAtom`, `DecisionAtom` (FP/AR triage) |
| Internal governance enforcement | n/a | `governance_extractor` | `PolicyAtom`, `GovernanceTraceAtom` (delete event never consumed — Phase I fixes) |
| Internal verification engine | n/a | `verification_extractor` | `VerificationAtom`, `ProvenanceAtom` |
| Code structure (CodeQL-style AST walker) | n/a | `code_extractor` | `CodeAtom`, `FunctionAtom`, `RepoAtom` |
| External intel — 12 feeds | n/a | `external/{nvd,ghsa,osv,epss,cisa_kev,mitre_attack,mitre_capec,mitre_cwe,mitre_atlas,mitre_d3fend,nist_cis,owasp}` | `ExternalIntelAtom`, `KnownExploitedAtom`, `ExploitabilityAtom`, `CweAtom`, MITRE atoms, `ComplianceFrameworkAtom`, `DefensiveTechniqueAtom` |

### What's MISSING — topics provisioned, no producer / no extractor

| Topic | Plugin status | Extractor status | Atoms that never get created | Layers that suffer |
|-------|---------------|------------------|-------------------------------|--------------------|
| `raw.ticket` | `jira` plugin is a **stub** (`NotImplementedError`); no Linear/Asana/Shortcut | None | `TicketAtom`, `EpicAtom`, `SprintAtom`, `OkrAtom`, `RoadmapItemAtom` | Every layer's "why does this matter?" |
| `raw.runtime` | None — no Sentry/PagerDuty/Datadog/New Relic/Grafana plugins | None | `IncidentAtom` (real prod data), `RuntimeErrorAtom`, `AlertAtom`, `SloBudgetAtom`, `PerformanceAtom` | Layer 2 precedent_safety, Layer 6 incident bot, Layer 7 "why slow?" |
| `raw.scan` | None — no Snyk/SonarQube/Semgrep/Trivy/CodeQL/GitGuardian plugins | None | Multi-source `ThreatAtom` enrichment, `SecretLeakAtom`, `LicenseAtom`, `SbomAtom` | Layer 3 second-opinion findings; Layer 5 license/secret policies |
| `raw.docs` | None — no Confluence/Notion/Google Docs plugins | None | `DocumentAtom`, `RfcAtom`, `AdrAtom`, `RunbookAtom` | Every layer's "why was this designed this way?" |
| `raw.generic` | Polling and webhook handler exist (`extractors/generic/*`) but per-source canonicalization is missing | Partial | Cloud audit logs, registries, k8s admission, etc. | Long-tail enterprise sources |
| `atoms.ticket` / `atoms.deploy` / `atoms.release` / `atoms.rollback` / `atoms.ci_run` / `atoms.runbook` / `atoms.adr` / etc. | — | — | The topics themselves are missing from `topics.yaml` | Schema gap |

### What we must add — ingestion roadmap

The ingestion layer additions, in priority order:

1. **Jira (real) + Linear + Asana** → `raw.ticket` extractor → `TicketAtom`, `EpicAtom`, `SprintAtom`, `OkrAtom`, `RoadmapItemAtom`. Edge: `IMPLEMENTS` from `ChangeAtom → TicketAtom`. (Closes the business-context gap for all 7 layers.)
2. **Sentry + PagerDuty + Datadog (free tier) + Grafana** → `raw.runtime` extractor → `IncidentAtom`, `RuntimeErrorAtom`, `AlertAtom`, `SloBudgetAtom`, `PerformanceAtom`. Edge: `CAUSED_INCIDENT` from `ChangeAtom → IncidentAtom`, `MEASURED_BY` from `ServiceAtom → SloBudgetAtom`. (Unlocks Layer 2's `precedent_safety` and Layer 6's incident bot.)
3. **Snyk + Semgrep + Trivy + CodeQL + GitGuardian + Truffhog** → `raw.scan` extractor → multi-source `ThreatAtom` enrichment + `SecretLeakAtom`, `LicenseAtom`, `SbomAtom`. Edge: `CONFIRMED_BY` between `ThreatAtom`s from different scanners. (Multi-source confidence raises trust.)
4. **Confluence + Notion + Google Docs + repo-local `/docs`** → `raw.docs` extractor → `DocumentAtom`, `RfcAtom`, `AdrAtom`, `RunbookAtom`. Edge: `MOTIVATES` from `DocumentAtom → ChangeAtom` (link decisions to design docs). (Brain finally remembers *why*.)
5. **Calendar + freeze-window config + on-call rota (PagerDuty/OpsGenie schedule)** → emits `TimeWindowAtom`, `OnCallAtom`. (Unlocks "don't ship now" answers.)
6. **GitHub deployment + workflow_run + check_run + release** → extend `github_extractor` to materialize `CiRunAtom`, `DeployAtom`, `ReleaseAtom`, `RollbackAtom` (Phase G of `brain-sdlc-moat`).
7. **Customer data (Salesforce / HubSpot / Zendesk)** → `raw.customer` (new topic) → `CustomerAtom`, `CustomerImpactAtom`, `CommitmentAtom`. (Brain knows which customers care.)
8. **Cloud audit logs (AWS CloudTrail / GCP Audit Logs / Azure Activity)** → `raw.cloud_audit` (new topic) via `generic` framework → `InfraChangeAtom`, `AccessGrantAtom`, `JitAccessAtom`. (Layer 4 + Layer 1 evidence.)
9. **Container registries + Terraform Cloud + Argo CD + k8s admission** → `raw.infra` (new topic) → `BuildArtifactAtom`, `CapacityAtom`, infra-side `DeployAtom`. (Closes the "what shipped where?" gap below the GitHub layer.)

Plugins 1–4 are the highest leverage. Without them, Layers 1–7 below stay at "useful product" instead of "coworker."

---

## (NEW) Atom vocabulary additions required

The current `AtomType` enum (`backend/brain/core/brain_core/atoms/types.py`) has ~35 entries. To realize the wow moments below, we add these. Each entry lists the **producer** (ingestion source) and the **consumer** (which strategy queries it).

### Operations (consumed by Layer 2, 3, 6)

| Atom | Producer | Key fields | Consumer |
|------|----------|------------|----------|
| `IncidentAtom` (real) | PagerDuty / Sentry / Slack `#incidents` | `severity`, `summary`, `affected_services`, `started_at`, `resolved_at`, `change_id` | `precedent_safety`, slack_qa "what just broke" |
| `PostmortemAtom` | Confluence / Notion / repo `/postmortems` | `incident_id`, `root_cause`, `lessons`, `action_items` | `recent_incidents` signal in `ide_guidance` |
| `RuntimeErrorAtom` | Sentry | `error_class`, `stack_top`, `count_24h`, `affected_users`, `service` | `change_view`, IDE hot-file warnings |
| `AlertAtom` | PagerDuty / Datadog / Grafana | `severity`, `metric`, `threshold`, `current_value`, `service` | Layer 6 proactive bot |
| `SloBudgetAtom` | Datadog SLOs / custom | `service`, `target`, `consumed`, `remaining`, `window` | Layer 2 readiness — "SLO budget gone, don't ship" |
| `PerformanceAtom` | Datadog / NewRelic / k6 load tests | `endpoint`, `p50`, `p95`, `p99`, `as_of`, `change_id` | PR bundle ("perf delta of this change") |
| `CiRunAtom` | GitHub workflow_run / GitLab pipeline / Jenkins | `status`, `conclusion`, `duration_s`, `cost_usd`, `change_id` | CI/CD layer + readiness |
| `DeployAtom` | GitHub deployment / Argo CD / Terraform Cloud | `environment`, `sha`, `state`, `started_at`, `finished_at`, `change_id` | Layer 2 `compute_deployment_outcomes` (replaces `PRAnalysisRun` fallback) |
| `ReleaseAtom` | GitHub release / semantic-release | `tag`, `prerelease`, `changelog`, `artifacts` | Compliance evidence trail |
| `RollbackAtom` | Argo rollback / manual revert PR | `from_sha`, `to_sha`, `reason`, `change_id`, `incident_id` | Readiness "did the last 3 similar changes get rolled back?" |
| `CanaryAtom` | Argo Rollouts / LaunchDarkly / Flagsmith | `change_id`, `weight_pct`, `metrics`, `decision` | Layer 2 — block deploy when canary failing |
| `CapacityAtom` | k8s metrics / cloud quota APIs | `service`, `cpu_used_pct`, `mem_used_pct`, `headroom` | Readiness gate ("not enough capacity for this change") |
| `BuildArtifactAtom` | Container registry / npm / PyPI registry | `digest`, `size_mb`, `sbom_id`, `signature`, `change_id` | Provenance + compliance evidence |
| `CostAtom` | Cloud billing API / CI minutes | `cost_usd`, `scope` (service / change / PR), `period` | Executive dashboard, PR comment "this PR costs $X/mo extra" |

### Business & process (consumed by every layer for context)

| Atom | Producer | Key fields | Consumer |
|------|----------|------------|----------|
| `TicketAtom` | Jira / Linear / Asana / Shortcut | `key`, `type` (story/bug/epic), `priority`, `status`, `summary`, `acceptance_criteria`, `assignee`, `linked_changes` | Every layer — "what's the business goal of this PR?" |
| `EpicAtom` | Jira / Linear | `key`, `summary`, `target_release`, `child_tickets` | Roadmap context for executive widgets |
| `SprintAtom` | Jira sprint / Linear cycle | `name`, `start`, `end`, `ticket_ids`, `velocity` | Readiness ("we're in sprint final 2 days — risk band += 1") |
| `OkrAtom` | OKR tool (Mooncamp / WorkBoard / repo YAML) | `objective`, `key_results`, `quarter`, `progress_pct`, `owner` | Layer 7 "are we on track for Q1 goals?" |
| `RoadmapItemAtom` | Productboard / Aha! / repo YAML | `feature`, `quarter`, `committed_customers`, `status` | Manager's "what's slowing down auth-service?" |
| `CustomerAtom` | Salesforce / HubSpot | `name`, `tier`, `arr`, `health`, `csm_owner` | Layer 7 — "which customers does this PR affect?" |
| `CustomerImpactAtom` | Zendesk / Intercom / Slack `#customer-` channels | `customer_id`, `issue`, `severity`, `ticket_url`, `linked_change_id`, `linked_incident_id` | Layer 2 "customer X is asking for this fix — bump priority" |
| `BusinessMetricAtom` | Internal metrics / Mixpanel / Amplitude | `metric` (revenue, signups, NPS), `value`, `as_of` | Executive dashboard, "ship/no-ship" tradeoff |
| `OnCallAtom` | PagerDuty schedule / OpsGenie | `service`, `person`, `from`, `to`, `escalation_chain` | Layer 2 deploy gate — "no on-call coverage right now" |
| `TimeWindowAtom` | Calendar / freeze config / change-management tool | `kind` (freeze/maintenance/release), `from`, `to`, `services`, `rationale` | Layer 2 + Layer 3 — "code freeze active" |

### Knowledge & discussion (consumed by every layer for the "why")

| Atom | Producer | Key fields | Consumer |
|------|----------|------------|----------|
| `DocumentAtom` | Confluence / Notion / Google Docs / repo `/docs` | `title`, `body`, `path`, `last_edited_by`, `linked_changes`, `kind` | Every layer for context |
| `RfcAtom` | Repo `/docs/rfc/*.md` / Confluence RFC | `title`, `status` (draft/accepted/rejected), `decision`, `alternatives_considered`, `linked_change_ids` | PR bundle, IDE guidance |
| `AdrAtom` | Repo `/docs/adr/*.md` | `title`, `status`, `context`, `decision`, `consequences`, `superseded_by`, `linked_files_glob` | Layer 5 — "ADR-23 forbids raw SQL in PII paths" |
| `RunbookAtom` | Confluence / repo `/runbooks/*.md` | `service`, `scenario`, `steps`, `last_used_at`, `last_used_by` | Layer 6 incident bot — auto-attach runbook |
| `MeetingDecisionAtom` | Zoom transcripts / Granola / Otter / Fireflies | `meeting`, `participants`, `decision`, `rationale`, `action_items` | Layer 7 "who decided X and why?" |
| `PatternAtom` | Curated repo / `PolicyAtom` payload | `name`, `description`, `good_example`, `bad_example`, `applies_to_globs` | Layer 5 — "use this pattern", IDE inline suggestion |
| `AntipatternAtom` | Curated + auto-mined from rejected PRs | `name`, `description`, `bad_example`, `why`, `severity` | Layer 5 — "stop doing this" |
| `LibraryRecommendationAtom` | Curated org standards + dependency mining | `domain`, `recommended` (httpx), `deprecated` (requests), `migration_link` | Layer 5 — "we switched to httpx 6 months ago" |

### Risk & compliance (extensions)

| Atom | Producer | Key fields | Consumer |
|------|----------|------------|----------|
| `SecretLeakAtom` | GitGuardian / Trufflehog / CodeQL secrets | `pattern`, `file`, `line`, `confidence`, `rotated_at`, `change_id` | Layer 3 CI block, Layer 5 IDE pre-commit |
| `LicenseAtom` | License scanner (FOSSA / Snyk / pip-licenses) | `package`, `license` (SPDX), `permission` (allow/deny by policy), `change_id` | Layer 3 + Layer 5 — "this license is incompatible with customer DPA" |
| `SbomAtom` | CycloneDX / SPDX from CI | `artifact_id`, `components[]`, `vulnerabilities[]`, `linked_release` | Compliance evidence + Layer 7 dependency queries |
| `DataClassificationAtom` | Curated + auto-mined (Macie / Bigeye / manual) | `path`, `classifications` (PII / PHI / PCI), `legal_basis`, `retention` | Layer 1 compliance, Layer 5 IDE policy |
| `PolicyExceptionAtom` | Governance UI | `policy_id`, `scope`, `expires_at`, `approver`, `business_justification` | Layer 5 — "exception expires next Friday, re-validate" |
| `CommitmentAtom` | DPA / MSA / customer security questionnaires | `customer_id`, `commitment` (encryption-at-rest, 99.9% SLA), `expires_at`, `verification_url` | Layer 1 + Layer 2 — "this PR would breach a commitment to Acme" |
| `FeatureFlagAtom` | LaunchDarkly / Flagsmith / Split | `name`, `state`, `rollout_pct`, `rollout_strategy`, `change_id`, `expires_at` | Layer 2 readiness — "ship dark, ramp later" |

### Access & presence (consumed by Layer 4 + Layer 1)

| Atom | Producer | Key fields | Consumer |
|------|----------|------------|----------|
| `AccessGrantAtom` | Platform ACL writes | `granted_by`, `grantee`, `scope` (repo/service), `granted_at`, `permission` | Layer 4 audit, Layer 1 SOC2 access review |
| `JitAccessAtom` | Just-in-time elevation (sudo / break-glass) | `actor`, `scope`, `granted_at`, `expires_at`, `business_justification` | Layer 4 audit |
| `PermissionRequestAtom` | Self-serve request UI | `requester`, `scope`, `state` (pending/approved/denied), `approver` | Layer 4 + Slack notification |
| `LiveActivityAtom` *(ephemeral, 30-min TTL)* | IDE plugin presence ping | `actor`, `repo`, `file`, `last_seen_at` | Layer 5 — "Sarah is also in this file right now" |
| `PresenceAtom` *(ephemeral)* | Slack presence / calendar busy | `person`, `status`, `until` | Layer 2 — "owner is on PTO, escalate to deputy" |

### Identity & expertise (extensions)

| Atom | Producer | Key fields | Consumer |
|------|----------|------------|----------|
| `ExpertiseAtom` | Derived nightly from PersonAtom + DecisionAtom + DiscussionAtom density | `person`, `domain`, `confidence`, `evidence_atom_ids[]` | Layer 7 "who knows OAuth?", Layer 6 auto-assign reviewer |

---

## Layer 1 — Compliance & Provenance

### Users
Compliance officers, security engineers, auditors, CTOs preparing for SOC2/ISO27001/EU AI Act reviews.

### The pain today
Evidence gathering is manual. A compliance officer spends weeks pulling PRs, Jira tickets,
and Slack threads to prove a control is covered. There is no tamper-evident chain.

### Brain atoms to ingest

| Atom | Fields that matter | Why |
|------|-------------------|-----|
| `ComplianceEvidenceAtom` | `framework`, `control_id`, `attestation_type`, `verified_by`, `evidence_uri` | Each is a machine-verifiable proof of a control being met |
| `ProvenanceAtom` | `agent_kind`, `trigger`, `oversight_model`, `human_verdict`, `outcome`, `policy_ids_active`, `context_atom_ids` | Full lineage: who/what acted, which policies, was a human in the loop, what happened after |
| `ChangeAtom` | `readiness_score`, `readiness_band`, `readiness_components`, `status`, `primary_owner`, `affected_services` | Links every piece of evidence to a deployable unit of work |
| `DecisionAtom` | `actor`, `kind`, `repo`, `pr_number`, `files`, `rationale` | The artifact decisions that create evidence (PR approvals, design reviews) |
| `ReviewAtom` | `reviewer`, `verdict`, `review_depth`, `is_human`, `rubber_stamp_risk` | Human oversight proof for AI governance frameworks |
| `GovernanceTraceAtom` | `verdict`, `violation_details`, `hook_latency_ms`, `override` | Policy-enforcement audit trail |
| `PolicyAtom` | `title`, `enforcement`, `framework_ids`, `scope_path_glob`, `version`, `superseded_by` | Which policies governed each decision, with version history |
| `AgentAtom` | `agent_name`, `action`, `outcome`, `cost_usd`, `model_id` | AI action transparency required by EU AI Act Annex IV |
| `ThreatAtom` | `severity`, `cwe_id`, `affected_path`, `suggested_remediation` | Unmitigated risks mapped back to open controls |
| **(NEW)** `CommitmentAtom` | `customer_id`, `commitment`, `expires_at`, `verification_url` | Contractual obligations (DPA encryption, 99.9% SLA) become first-class compliance subjects |
| **(NEW)** `DataClassificationAtom` | `path`, `classifications` (PII/PHI/PCI), `legal_basis`, `retention` | Auditors ask "show me everywhere PII flows" — this answers it |
| **(NEW)** `AccessGrantAtom` + `JitAccessAtom` | `granted_by`, `grantee`, `scope`, `permission`, `granted_at`, `expires_at` | SOC2 CC6 access reviews become automatic |
| **(NEW)** `DeployAtom`, `ReleaseAtom`, `BuildArtifactAtom`, `SbomAtom` | `sha`, `environment`, `signature`, `components` | Chain of custody from code → release → deploy artifact for FedRAMP/NIST SSDF |
| **(NEW)** `PolicyExceptionAtom` | `policy_id`, `scope`, `expires_at`, `approver`, `business_justification` | "Show me every active exception with expiry" — required for ISO 27001 Annex A |
| **(NEW)** `IncidentAtom` (real) + `PostmortemAtom` | `severity`, `affected_services`, `linked_change_id`, `root_cause`, `lessons` | EU AI Act incident reporting + ISO 27001 nonconformity records |

### Delivery mechanism

```
Pull (on-demand, ≤3 s budget):
  POST /v1/compliance/evidence          → ComplianceEvidenceAtom[]
  POST /v1/compliance/coverage          → per-control coverage %
  POST /v1/compliance/gaps-detail       → ThreatAtom[] with no evidence link
  POST /v1/compliance/verify-chain      → Merkle chain hash + breaks[]
  GET  /v1/provenance/{change_id}       → ProvenanceAtom[] for a change
  POST /v1/compliance/commitments       → (NEW) CommitmentAtom[] grouped by customer
  POST /v1/compliance/access-review     → (NEW) AccessGrantAtom[] + JitAccessAtom[] for the period
  POST /v1/compliance/exceptions        → (NEW) PolicyExceptionAtom[] sorted by expiry

Push (async background, Redpanda consumer):
  raw.governance events → refresh coverage widget when a verdict is issued
  raw.pa events         → refresh gaps widget when new threats are detected
  raw.runtime events    → (NEW) IncidentAtom flows into nonconformity report
  raw.ticket events     → (NEW) compliance ticket auto-close when evidence atom lands
```

### Where it surfaces

**Compliance dashboard** (`/compliance`):
- **Control coverage heat-map** — coloured by `attestation_type` count from `ComplianceEvidenceAtom`. Drills into specific `DecisionAtom`/`ProvenanceAtom` evidence.
- **Human-oversight panel** — `ReviewAtom.review_depth` and `rubber_stamp_risk` flags.
- **AI action transparency table** — `AgentAtom` rows grouped by model, trigger, oversight_model (EU AI Act Annex IV).
- **Audit chain widget** — `verify_audit_chain` result with downloadable signed bundle.
- **(NEW) Customer commitment grid** — rows = `CustomerAtom`, columns = `CommitmentAtom`, each cell coloured by current evidence status. Click → drill to the open `ChangeAtom`/`ThreatAtom` that's putting it at risk.
- **(NEW) Active exception register** — `PolicyExceptionAtom[]` sorted by `expires_at`, with the policy text, approver, and "re-validate" CTA.
- **(NEW) PII / PHI data-flow map** — `DataClassificationAtom` nodes overlaid on the service graph. Auditor question "where does PHI live?" gets a clickable answer in seconds.
- **(NEW) Access review tile** — last 90 days of `AccessGrantAtom`/`JitAccessAtom` with "unused for 60 days → revoke" actions.

**Provenance page** (`/provenance/{change_id}`):
- Lineage graph: `ChangeAtom → DecisionAtom → ProvenanceAtom → ComplianceEvidenceAtom`.
- Override trail: `GovernanceTraceAtom` rows where `override=true`.
- **(NEW)** Outcome strip: `DeployAtom → ReleaseAtom → IncidentAtom?` — every change has its post-deploy story.

### Day-1 sticky hook
Compliance officer opens the dashboard. Without touching anything they see:
> "87% SOC2 coverage. 3 controls have gaps — CC6.1, CC7.2, CC8.1.
> 12 PRs with AI involvement in auth-service had human approval (review depth: full_review).
> Audit chain: ✓ verified.
> **NEW:** 2 customer commitments at risk — Acme DPA 'encrypted-at-rest for PII' is breached by CT-2847 (raw S3 path in `payment.py`). Globex 99.9% SLA at 99.83% this month (INC-1847, MTTR 4h). Click 'remediation plan' for both.
> **NEW:** 4 active policy exceptions; 1 expires Friday — re-validate `crypto-legacy-allowance` for `legacy-billing/*`.
> Download signed PDF."

**No manual evidence gathering. The gap list is automatically actionable. Customer commitments and exceptions are first-class.**

---

## Layer 2 — Release Readiness

### Users
Engineering leads, platform engineers, release managers, on-call engineers, and SREs.

### The pain today
The deploy decision is subjective. Engineers argue about severity, reviewers disagree on coverage.
Post-deployment surprises are frequent. There is no single source of truth for "why blocked."

### Brain atoms to ingest

| Atom | Fields that matter | Why |
|------|-------------------|-----|
| `ChangeAtom` | `readiness_score`, `readiness_band`, `readiness_components` (4), `status`, `affected_services`, `risk_count_critical` | The deterministic verdict |
| `ThreatAtom` | `severity`, `cwe_id`, `affected_path`, `suggested_remediation`, `mitre_technique_id` | Risk_score explanation |
| `ReviewAtom` | `reviewer`, `verdict`, `review_depth`, `rubber_stamp_risk`, `review_duration_ms` | Human_review_coverage |
| `DecisionAtom` | `kind`, `rationale`, `files` | Plan_check_pass_rate |
| `IncidentAtom` | `severity`, `summary`, `affected_services` (backlinked via `SIMILAR_CHANGE`) | Precedent_safety |
| `ExternalIntelAtom` | `cve_id`, `epss_score`, `percentile`, `date_added` (KEV), `ransomware_use` | KEV upgrades risk_score |
| `AgentAtom` | `action`, `outcome`, `reasoning` | Unverified AI actions |
| `VerificationAtom` | `verify_reason`, `outcome` | How many plan checks passed |
| **(NEW)** `DeployAtom` + `RollbackAtom` | `environment`, `state`, `linked_change_id`, `rollback_reason` | True deployment outcomes (replaces `PRAnalysisRun` fallback) |
| **(NEW)** `CanaryAtom` | `weight_pct`, `metrics`, `decision` | Block deploy if canary unhealthy |
| **(NEW)** `SloBudgetAtom` | `service`, `target`, `remaining` | "Don't ship — SLO budget exhausted" |
| **(NEW)** `PerformanceAtom` | `endpoint`, `p99`, `change_id` | Perf delta of this change |
| **(NEW)** `CapacityAtom` | `service`, `cpu_used_pct`, `headroom` | "Not enough capacity to absorb this change" |
| **(NEW)** `FeatureFlagAtom` | `name`, `state`, `rollout_pct`, `change_id` | "Ship dark, ramp later" pattern recognition |
| **(NEW)** `TimeWindowAtom` | `kind` (freeze/maintenance), `from`, `to`, `services` | Code freeze + maintenance windows are deploy blockers |
| **(NEW)** `OnCallAtom` | `service`, `person`, `from`, `to` | No on-call coverage = block |
| **(NEW)** `TicketAtom` + `CustomerImpactAtom` | `priority`, `customer_id`, `severity` | "This change has 3 customers waiting" raises ship priority |
| **(NEW)** `CommitmentAtom` | `customer_id`, `commitment` | Block if this change breaches an SLA commitment |

### Delivery mechanism

```
Pull (pre-warmed before deploy page loads):
  GET  /v1/changes/{change_id}          → ChangeAtom with all readiness fields
  GET  /v1/changes/{change_id}/timeline → ordered atom list for drill-down
  POST /v1/context  (strategy=change_view) → context bundle for NL explanation
  GET  /v1/changes/{change_id}/readiness-gate → (NEW) consolidated yes/no + reasons
  GET  /v1/changes/{change_id}/perf-delta     → (NEW) PerformanceAtom delta
  GET  /v1/changes/{change_id}/operating-window → (NEW) TimeWindow + OnCall + Capacity check

Push (Redpanda → WebSocket to UI):
  raw.git pr_merge events  → re-score readiness immediately on new merge
  raw.pa threat events     → update risk_score widget in real time
  raw.runtime alert/incident → (NEW) auto-downgrade readiness if affected service alerting
  raw.ticket events        → (NEW) bump priority if a P0 ticket links to this change
```

### Where it surfaces

**Release readiness page** (`/changes/{change_id}/readiness`):
- **Traffic light header** — `readiness_band` red/amber/green with `readiness_score` (0.0–1.0).
- **4-component breakdown bar** — plan checks (40%), risk (25%), human review (20%), precedents (15%).
- **Blocker list** — `ThreatAtom[severity=critical]`, `ReviewAtom[rubber_stamp_risk=true]`, unverified `AgentAtom`.
- **Precedent rail** — `SIMILAR_CHANGE` → "3 similar changes: 2 deployed safely, 1 caused incident (CT-1847)."
- **KEV/EPSS badge** — red banner if any `ExternalIntelAtom` is KEV-listed.
- **(NEW) Operating window panel** — current `TimeWindowAtom` status (✓ open / ✗ freeze), `OnCallAtom` for affected services (with avatar + escalation), `CapacityAtom` headroom %. Each is its own gate.
- **(NEW) Customer impact rail** — `CustomerImpactAtom[]` waiting on this change with tier × ARR. Engineering lead sees "3 enterprise customers ($420k ARR) waiting" so de-prioritisation has a price tag.
- **(NEW) Commitment guardrail** — if this change touches a `CommitmentAtom` scope, surface the commitment text and "would this breach it?" inline.
- **(NEW) Performance delta strip** — `PerformanceAtom` p99 before/after, sparkline of the last 7d, "expected impact in production: +18 ms".
- **(NEW) Canary status** — when a canary is running, real-time `CanaryAtom` metrics with auto-rollback recommendation.
- **(NEW) Flag-gated suggestion** — if the change is risky, surface `FeatureFlagAtom` recommendation: "ship dark behind `new_auth_flow`, ramp 1% → 10% over 48h."
- **Deploy gate** — `readiness_band == blocked` prevents the deploy button **and** returns HTTP 422 from the deploy API.

### Day-1 sticky hook
Engineering lead is about to click "Deploy." They see:
> "BLOCKED: 0.54
> • 1 critical threat unmitigated (CWE-89 in auth.py)
> • 0 humans reviewed 3 AI-generated migration files
> **NEW:** • Code freeze active for `payment-service` until Monday (release calendar)
> **NEW:** • On-call is Sarah, on PTO from 5 pm today — no escalation chain coverage tomorrow
> **NEW:** • SLO budget for `auth-service` is at 12% (last 30d) — one more incident exhausts budget
> **NEW:** • Similar PR #234 caused INC-1847 (4h MTTR, breached Acme DPA)
> **Recommended:** wait, parameterize SQL, ship behind `new_payment_flow` flag at 5% on Monday with Mike as backup on-call."

**The first time this prevents a real incident, the team never deploys without checking again.**

---

## Layer 3 — CI/CD

### Users
Every developer who opens a PR. Platform engineers who own the CI pipeline. Security champions.

### The pain today
CI is a binary pass/fail gate with no context. Security findings arrive late. The same CWE-89 pattern recurs PR after PR because there is no feedback.

### Brain atoms to ingest

| Atom | Fields that matter | Why |
|------|-------------------|-----|
| `ChangeAtom` | `readiness_score`, `readiness_band`, `readiness_components` | Single CI check reflecting all intelligence |
| `ThreatAtom` | `severity`, `cwe_id`, `affected_path`, `suggested_remediation`, `mitre_technique_id` | Annotate diff with actionable findings |
| `PolicyAtom` | `title`, `enforcement`, `scope_path_glob`, `body`, `framework_ids` | Which policies apply, do they pass |
| `DecisionAtom` | `kind=pr_merge`, `repo`, `pr_number`, `files` | "3 PRs touching this file had similar findings" |
| `ExternalIntelAtom` | `cve_id`, `epss_score`, `date_added`, `ransomware_use` | Enrich new dependency additions with live intel |
| `ReviewAtom` | `rubber_stamp_risk`, `review_depth`, `review_duration_ms` | Flag rushed reviews |
| `AgentAtom` | `action`, `outcome`, `reasoning`, `cost_usd` | Transparency on PR-analysis agent activity |
| `ProvenanceAtom` | `context_atom_ids`, `policy_ids_active`, `human_verdict` | Chain-of-custody for the CI verdict itself |
| **(NEW)** `SecretLeakAtom` | `pattern`, `file`, `line`, `confidence` | GitGuardian/Trufflehog hits inline in PR comment |
| **(NEW)** `LicenseAtom` | `package`, `license`, `policy_verdict` | Reject GPL in customer-licensed code |
| **(NEW)** `SbomAtom` | `components[]`, `vulnerabilities[]` | Full BOM attached to the PR |
| **(NEW)** `TestAtom` + `TestResultAtom` *(derived)* | `pass/fail`, `flake_rate_30d`, `covers[]` | "This file is 32% flake — fix before merge" |
| **(NEW)** `CiRunAtom` | `cost_usd`, `duration_s` | "This PR costs $2.30/run × 14 runs/day = $32/day in CI" |
| **(NEW)** `BuildArtifactAtom` | `digest`, `size_mb`, `signature` | Reproducibility + supply-chain provenance |
| **(NEW)** `PerformanceAtom` | `endpoint`, `p99_delta` | Auto-perf regression check |
| **(NEW)** `DocumentAtom` / `AdrAtom` | `title`, `linked_files_glob` | "ADR-23 forbids this pattern — see PR comment" |
| **(NEW)** `TicketAtom` | `key`, `acceptance_criteria` | "PR claims to fix BUG-432 but doesn't touch acceptance-criteria file" |

### Delivery mechanism

```
Pre-warm (fire-and-forget on pr_open webhook, budget unlimited):
  POST /v1/prewarm/pr/{pr_id}           → assembler caches bundle before CI job starts

Pull (800 ms budget inside CI job):
  POST /v1/context (strategy=pr_review) → context bundle
  POST /v1/query  (atoms=ExternalIntel) → CVE intel for new deps
  POST /v1/query  (atoms=Adr,Rfc,Document) → (NEW) relevant design docs
  POST /v1/query  (atoms=License,SecretLeak,Sbom) → (NEW) supply-chain layer

Push (fork-emit from CI job → raw.pa / raw.scan):
  Threat atoms discovered during analysis → Brain ingests → readiness_score updates
  raw.scan events → multi-source ThreatAtom confirmation → confidence boost
```

### Where it surfaces

**GitHub PR comment** (posted by the CI bot after `pr_analysis_tasks.py`):
```
Brain Trust Score: 0.72 (⚠ warn)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Plan checks:    ██████░░░░  0.64  (9/14 passing)
Risk score:     ███████░░░  0.71  (2 medium threats)
Human review:   ██████████  1.00  ✓
Precedent:      ██████████  0.95  ✓ (similar changes deployed safely)

Linked work:
  ✓ Implements BUG-432 (acceptance criteria checked)
  ⚠ Blocks Sprint Q1-12 if not merged by Friday

Threats found:
  ⚠ [CWE-89] auth.py:142 — raw string interpolation in SQL query
    Suggested fix: use parameterized queries (pattern from PR #234)
    ADR-23 forbids raw SQL in PII paths — see /docs/adr/023-pii-data-access.md
  ⚠ [CWE-502] serializer.py:88 — unsafe deserialization of user input

Supply chain:
  🔴 jwt-decode@3.0.0 — CVE-2024-12345 (EPSS 94th, KEV-listed). Upgrade to 4.0.1
  🔴 Secret detected: aws_access_key_id in .env.example:14 (Trufflehog + GitGuardian agree)
  ⚠ License: pydantic-cli is AGPL-3.0 — blocked by org policy POL-licenses

Tests:
  ⚠ tests/test_auth.py:test_login flakes 32% (last 30d) — fix or quarantine
  ✓ Coverage delta: +1.8%

Policy checks:
  ✓ no-raw-sql (warn) — triggered, acknowledged in PR description
  ✗ third-party-dep-review (block) — new dep jwt-decode not in approved list

Performance:
  ⚠ /api/login p99 +18 ms expected (based on similar diffs)

Cost note:
  this PR adds 2 dependencies (+12 MB image), CI minutes +$0.40/run

Design context:
  RFC-014 (status: accepted) governs auth-service changes — confirm alignment
```

**GitHub check run** — "Brain Trust Score" check: green/yellow/red.

**CI deploy gate action** (composite GitHub Action):
- Calls Platform `POST /v1/changes/{change_id}/readiness-gate`
- Returns 0 (pass) or 1 (fail) based on `readiness_band`

### Day-1 sticky hook
Developer opens a PR. Brain comment appears within 2 minutes:
> "You've introduced CWE-89 in auth.py:142. PR #234 had the same pattern and was fixed with parameterized queries — here's the exact pattern. ADR-23 forbids raw SQL in PII paths. Also: new dep jwt-decode is KEV-listed (upgrade required). Test test_login flakes 32% — fix before merge. Trust score: 0.72 (warn)."

**The first time the Brain shows an exact fix from institutional memory + cites an ADR + finds a secret, they start looking for the comment before asking a colleague.**

---

## Layer 4 — Repo RBAC

### Users
Platform engineers, security engineers, org admins. Developers who should see only their repos.

### The pain today
All org repos are visible to all members. Threat intel, policy violations, and compliance evidence for repos a developer doesn't touch is noise at best and a data-leak risk at worst.

### Brain atoms to ingest

| Atom | Fields that matter | Why |
|------|-------------------|-----|
| `PersonAtom` | `handle`, `email`, `ownership_tags`, `expertise_domains`, `teams` | Primary source for repo entitlements |
| `TeamAtom` | `name`, `members`, `responsibilities` | Team-owned repo access |
| `RepoAtom` | `repo_name`, `primary_language`, `services` | The access-control object |
| `DecisionAtom` | `actor`, `repo`, `files` | Contribution signal → suggest access |
| `ChangeAtom` | `primary_owner`, `affected_services` | Change owner always gets access |
| `GovernanceTraceAtom` | `actor`, `org_id`, `repo`, `event_time` | Access audit log |
| **(NEW)** `AccessGrantAtom` | `granted_by`, `grantee`, `scope`, `permission`, `granted_at` | First-class ACL ledger (replaces Postgres-only audit) |
| **(NEW)** `JitAccessAtom` | `actor`, `scope`, `expires_at`, `business_justification` | Break-glass / sudo events become atoms |
| **(NEW)** `PermissionRequestAtom` | `requester`, `scope`, `state`, `approver` | Pending requests visible in graph |
| **(NEW)** `ExpertiseAtom` | `person`, `domain`, `confidence`, `evidence_atom_ids` | "Suggest access" UI uses real history, not just team membership |

### Delivery mechanism

```
Pull (at JWT mint time, ≤200 ms):
  GET /v1/persons/{handle}/repos        → PersonAtom.ownership_tags → repo_scopes claim
  GET /v1/teams/{team_id}/repos         → TeamAtom.members → repo_scopes for team
  GET /v1/persons/{handle}/suggested    → (NEW) Suggested access from DecisionAtom + ExpertiseAtom

Push (Redpanda consumer → JWT cache invalidation):
  PersonAtom UPDATE → invalidate cached repo_scopes for that user
  TeamAtom UPDATE   → invalidate for all team members
  AccessGrantAtom INSERT/UPDATE → (NEW) immediate cache flush
  JitAccessAtom expires_at → (NEW) scheduled revoke

Enforcement (every Brain Cypher query):
  MATCH (a:Atom) WHERE a.org_id = $org_id AND a.repo IN $repo_scopes
```

### Where it surfaces

**JWT `repo_scopes` claim** — minted by Platform using `PersonAtom.ownership_tags` + `AccessGrantAtom`.
Brain Cypher extractor enforces `a.repo IN jwt.repo_scopes` on every atom read.

**MCP gateway** (`brainFetch.ts`) — `brainAuthHeaders()` extended to include `repo_scopes` from JWT.

**Platform nav sidebar** — repos not in `repo_scopes` hidden from picker. "Request access" button emits a `PermissionRequestAtom`.

**Brain Q&A citations** — `Ask the Brain` responses filter citation atoms to allowed repos only.

**Audit trail widget** (`/admin/brain-access-log`):
- `GovernanceTraceAtom` + `AccessGrantAtom` rows filtered by repo
- **(NEW)** "Unused access" report — `AccessGrantAtom`s with no `DecisionAtom` activity in 60 days → suggest revoke (SOC2 LP requirement)
- **(NEW)** "Suggested access" panel — `ExpertiseAtom`-driven suggestions ("Sarah has reviewed 12 OAuth PRs but lacks access to identity-service")

### Day-1 sticky hook
Developer logs in. Instead of 200 repos they see 12. Brain's findings, threats, and compliance data are scoped to only their repos. Every response is relevant.
> "**NEW:** You've been suggested for read access to identity-service (you reviewed 12 OAuth PRs in payment-service). Click to request. Two existing grants to `legacy-billing` haven't been used in 90 days — auto-revoke on Friday unless extended."

**When the security team shows the auditor an immutable access ledger with break-glass events and least-privilege automation, they never go back to org-wide open access.**

---

## Layer 5 — Policy Enforcement

### Users
Individual developers in their IDE (Cursor, VS Code). Security champions reviewing policies. Security engineers who write policies and need to see them being enforced.

### The pain today
Policies are enforced at PR review time — too late. The developer has already written the code. The same violations recur because there is no feedback loop.

### Brain atoms to ingest

| Atom | Fields that matter | Why |
|------|-------------------|-----|
| `PolicyAtom` | `title`, `enforcement`, `body`, `scope_path_glob`, `framework_ids`, `references` | The live policy set |
| `GovernanceTraceAtom` | `verdict`, `violation_details`, `override`, `hook_latency_ms`, `actor` | Historical verdicts — shows recurrence |
| `ThreatAtom` | `cwe_id`, `mitre_technique_id`, `severity`, `summary`, `suggested_remediation` | WHY the policy exists |
| `DecisionAtom` | `rationale`, `files`, `kind` | Precedent decisions in the same files |
| `ArchitectureRuleAtom` | `rule`, `violated_by`, `severity` | Architecture constraints (currently unused) |
| `ChangeAtom` | `readiness_band`, `risk_count_critical` | Current change context |
| `VerificationAtom` | `verify_reason`, `outcome` | Which verification checks pass |
| `IdePromptAtom` | `guidance_bundle`, `context_atom_ids` | Pre-assembled guidance (500 ms budget) |
| `DefensiveTechniqueAtom` (D3FEND) | `name`, `description`, `linked_threat_ids` | The DEFENSE, not just the attack |
| **(NEW)** `PatternAtom` | `name`, `description`, `good_example`, `applies_to_globs` | "Use this exact code" |
| **(NEW)** `AntipatternAtom` | `name`, `description`, `bad_example`, `why` | "Stop doing this" |
| **(NEW)** `LibraryRecommendationAtom` | `domain`, `recommended`, `deprecated`, `migration_link` | "We switched from `requests` to `httpx` 6mo ago" |
| **(NEW)** `AdrAtom` | `title`, `status`, `decision`, `linked_files_glob` | "ADR-23 forbids raw SQL in PII paths" |
| **(NEW)** `RfcAtom` | `title`, `status`, `decision` | Active RFCs that govern the current file |
| **(NEW)** `DataClassificationAtom` | `path`, `classifications`, `legal_basis` | "This file handles PHI — extra rules apply" |
| **(NEW)** `PolicyExceptionAtom` | `policy_id`, `scope`, `expires_at`, `approver`, `business_justification` | "Exception active for this path, expires Friday" |
| **(NEW)** `SecretLeakAtom` | `pattern`, `file`, `line` | Inline IDE warning before commit |
| **(NEW)** `LiveActivityAtom` | `actor`, `repo`, `file`, `last_seen_at` | "Sarah is also in this file right now" |
| **(NEW)** `OnCallAtom` | `service`, `person` | "On-call rota — surface their preferred patterns first" |
| **(NEW)** `CommitmentAtom` | `customer_id`, `commitment` | "This change touches an Acme commitment area" |

### Delivery mechanism

```
Pull (500 ms budget, ide_guidance flag, on every secure_intent / plan_check / diff_review):
  POST /v1/context (strategy=ide_guidance, files=[], query=intent)
  → IdePromptAtom + classified atoms

Push (fork-emit from IDE hook → raw.ide):
  Every verdict (block/warn/allow) → GovernanceTraceAtom (recurrence detection)
  Every override → DecisionAtom (rationale captured)
  Every active session → LiveActivityAtom (30-min TTL) (NEW)

Real-time (NEW, WebSocket):
  When a new ThreatAtom/PolicyAtom/AdrAtom lands that affects a file open in any IDE session,
  push a notification to the sidecar within 1 s.
```

### Where it surfaces

**`secure_intent` MCP tool** (on session start):
- Returns `PolicyAtom[]` applicable to the workspace files
- Returns `ThreatAtom[]` for known risks
- Returns `DecisionAtom[]` showing how the team handled similar situations
- Returns `GovernanceTraceAtom[]` recurrence — "this CWE-89 pattern blocked 5 times in auth.py this month"
- **(NEW)** Returns `AdrAtom[]` + `RfcAtom[]` that govern the workspace files
- **(NEW)** Returns `LibraryRecommendationAtom[]` for the imports detected
- **(NEW)** Returns `DataClassificationAtom[]` so the agent knows PII/PHI scope
- **(NEW)** Returns `CommitmentAtom[]` if the workspace touches a customer-committed scope

**`secure_plan_check` MCP tool** (on plan submission):
- Returns `ArchitectureRuleAtom[]` violations in the proposed plan
- Returns `ChangeAtom.readiness_band` for context
- Returns precedent `DecisionAtom[]`
- **(NEW)** Returns `PatternAtom[]` (good examples) and `AntipatternAtom[]` (bad examples) to copy from
- **(NEW)** Returns `OnCallAtom` if the change affects a service whose on-call is unavailable — recommends a different approach

**`secure_diff_review` MCP tool** (on diff submission):
- Returns `PolicyAtom` matches per file
- Returns `ThreatAtom` for each matched pattern with `suggested_remediation`
- Returns `ExternalIntelAtom` for KEV-listed deps
- Returns `DefensiveTechniqueAtom[]` (D3FEND) — shows the DEFENSE not just attack
- **(NEW)** Returns `SecretLeakAtom[]` from real-time secret scan
- **(NEW)** Returns `LicenseAtom` for any new dep — block if incompatible
- **(NEW)** Returns `PolicyExceptionAtom` if one is active for the path (shows expiry)
- **(NEW)** Returns `LiveActivityAtom` — "Sarah is editing the same file in branch foo/bar"

**Settings / Governance Documents page** (`/settings/policies`):
- Reads `PolicyAtom[]` from Brain (Phase I of `brain-sdlc-moat`).
- Per-policy violation count (from `GovernanceTraceAtom`), recurrence heatmap.
- **(NEW)** Pattern library (`PatternAtom` + `AntipatternAtom` + `LibraryRecommendationAtom`) editable in the same UI.
- **(NEW)** Active exception register with countdown to `expires_at` and "re-validate" CTA.

### Day-1 sticky hook
Developer writes a raw SQL query in Cursor. The IDE hook fires:
> "Policy 'no-raw-sql' (CWE-89) — enforcement: block.
> This exact pattern was blocked 5 times in auth.py this month.
> ADR-23 ('PII data access') forbids raw SQL in this path.
> Team precedent from PR #234: 'use parameterized queries with SQLAlchemy text()' — rationale: 'PCI DSS Req 6.3'.
> Defense: D3-HBPI (host-based input validation).
> **NEW:** This file handles PHI (data-classification atom) — HIPAA Safeguard §164.312(a) also applies.
> **NEW:** Acme DPA 'encrypted-at-rest for PII' is active on this scope.
> **NEW:** Sarah is also editing `auth.py` in branch `feat/oauth` — coordinate before commit.
> Suggested fix: [code snippet from `PatternAtom.good_example`]."

**The developer fixes it before they even finish the function. The violation never reaches PR. After the first week, they stop writing raw SQL entirely.**

---

## Layer 6 — Slack Ingestion

### Users
All engineering team members, managers, on-call engineers, security champions.

### The pain today
Slack discussions are ephemeral. A decision in a thread is lost. The on-call engineer who needs to know "what changed in auth-service this week" context-switches to GitHub, Jira, and the security dashboard. `/ask-brain` is broken.

### Brain atoms to ingest

| Atom | Fields that matter | Why |
|------|-------------------|-----|
| `ChangeAtom` | `title`, `status`, `readiness_band`, `readiness_score`, `primary_owner`, `affected_services` | Most common question |
| `PersonAtom` | `handle`, `email`, `ownership_tags`, `expertise_domains`, `teams` | Slack user ID → PersonAtom |
| `ThreatAtom` | `severity`, `cwe_id`, `affected_path`, `summary`, `suggested_remediation` | "Open findings for repo X?" |
| `IncidentAtom` | `severity`, `summary`, `affected_services`, `change_id` | Auto-alert when linked to a recent ChangeAtom |
| `DiscussionAtom` | `channel`, `thread_ts`, `participants`, `summary`, `linked_change_id` | Capture Slack decisions |
| `DecisionAtom` | `actor`, `rationale`, `files`, `kind` | "Who decided X and why?" |
| `FeedbackAtom` | `signal`, `atom_id`, `user_id` | Reaction feedback for calibration |
| `ReviewAtom` | `reviewer`, `verdict`, `review_depth` | "Has anyone reviewed the PR?" |
| **(NEW)** `RuntimeErrorAtom` + `AlertAtom` | `error_class`, `service`, `count_24h` | Live error context for on-call |
| **(NEW)** `SloBudgetAtom` | `service`, `remaining` | "/ask-brain SLO status" |
| **(NEW)** `RunbookAtom` | `service`, `scenario`, `steps` | Auto-attach to incident channels |
| **(NEW)** `OnCallAtom` | `service`, `person`, `from`, `to` | "Who's on call right now?" |
| **(NEW)** `TicketAtom` + `EpicAtom` + `SprintAtom` | `key`, `status`, `assignee`, `linked_changes` | Business-context answers |
| **(NEW)** `CustomerImpactAtom` | `customer_id`, `issue`, `linked_change_id` | "Which customers care about this PR?" |
| **(NEW)** `MeetingDecisionAtom` | `meeting`, `decision`, `rationale` | "What did we decide in the Friday architecture meeting?" |
| **(NEW)** `AdrAtom` + `RfcAtom` + `DocumentAtom` | `title`, `body`, `decision`, `linked_files_glob` | "Why does our auth use OAuth2?" |
| **(NEW)** `ExpertiseAtom` | `person`, `domain`, `confidence` | "Who knows about OAuth?" — far better than @here |

### Delivery mechanism

```
Pull (on /ask-brain command, ≤3 s budget):
  POST /v1/context (strategy=change_view)    → ChangeAtom + timeline
  POST /v1/context (strategy=slack_qa)       → ownership, findings, similar changes
  POST /v1/compliance/ask (NL question)      → compliance evidence answer
  POST /v1/brain/ask (NL question)           → (NEW) unified intent router (Phase K)

Push (Slack Events API → fork_emit_raw_chat → raw.chat → Brain DiscussionAtom):
  message in opted-in channel → DiscussionAtom (linked to ChangeAtom)
  thread reply → DiscussionAtom.thread_ts linkage
  reaction (👍/👎 on Brain bot message) → FeedbackAtom

Push (Brain → Slack, async alert):
  ThreatAtom[severity=critical] ingest → notify channel for affected_services owner
  IncidentAtom ingest → (NEW) auto-create #incident-<id> channel, post timeline + runbook + on-call
  ChangeAtom[readiness_band=blocked] → notify PR author with specific blockers
  TicketAtom[priority=P0] referencing a recent ChangeAtom → (NEW) notify owner immediately
  AlertAtom severity=critical → (NEW) post to #alerts with related change history
  PolicyAtom UPDATE → (NEW) notify owners of open PRs that the policy now affects
```

### Where it surfaces

**`/ask-brain` slash command** (fixed form-encoded parser):
```
/ask-brain why <change_id>            → readiness explanation
/ask-brain status <service>           → active ChangeAtom[] + readiness + owners
/ask-brain risks <repo>               → ThreatAtom[] grouped by severity
/ask-brain who owns <path>            → PersonAtom + TeamAtom
/ask-brain similar <topic>            → DecisionAtom[] semantic search
/ask-brain compliance <fw> <control>  → ComplianceEvidenceAtom[]

(NEW) /ask-brain expert <topic>        → ExpertiseAtom[]: "Sarah (12 PRs), Mike (8 PRs), Alex (RFC author)"
(NEW) /ask-brain runbook <service>     → RunbookAtom for the most relevant scenario
(NEW) /ask-brain why slow <service>    → RuntimeError + Performance + linked ChangeAtom timeline
(NEW) /ask-brain customer <name>       → CustomerAtom + CustomerImpactAtom + CommitmentAtom
(NEW) /ask-brain sprint                → active SprintAtom + ticket completion + at-risk items
(NEW) /ask-brain freeze                → active TimeWindowAtom + which services blocked
(NEW) /ask-brain oncall <service>      → OnCallAtom + escalation chain + their last activity
(NEW) /ask-brain decision <topic>      → DecisionAtom + MeetingDecisionAtom for that topic
```

**Proactive Brain bot notifications**:
- `ThreatAtom[severity=critical]` ingest → DM to `PersonAtom` matching `affected_repo` ownership.
- `IncidentAtom` ingest → **(NEW)** auto-create `#incident-<id>` channel, post:
  - Timeline (DeployAtom + ChangeAtom + AlertAtom + RuntimeErrorAtom in order)
  - Linked RunbookAtom contents
  - On-call rota for affected services
  - PersonAtom of the PR author of the most-likely-cause change
  - Suggested first 3 actions (from PostmortemAtom of similar past incidents)
- `readiness_band` flips blocked → ready → notify PR author "Ready to deploy."
- **(NEW)** `TicketAtom[priority=P0]` linked to an open PR → poke PR author
- **(NEW)** `CommitmentAtom` near expiry → DM to the customer success owner + engineering lead
- **(NEW)** `PolicyAtom` updated → notify owners of open PRs in scope

**Slack thread → DiscussionAtom + MeetingDecisionAtom capture**:
- `/ask-brain capture` stores `DiscussionAtom` linked to the detected ChangeAtom.
- **(NEW)** `/ask-brain decision <summary>` explicitly marks the thread as a `MeetingDecisionAtom` for future Q&A.

**Reaction feedback loop**:
- 👍/👎 → `FeedbackAtom` for model calibration.

### Day-1 sticky hook
On-call engineer paged at 2am. Types:
> `/ask-brain why slow auth-service`

Response in 3 seconds:
> "auth-service p99 latency rose 240ms at 23:47 UTC (Datadog).
> Recent deploys: CT-2847 by @mike at 23:32 — adds new jwt-decode call in login path.
> Linked RuntimeErrorAtom: 4,213 timeouts on /api/login in last hour (Sentry).
> Linked AlertAtom: PagerDuty P2 fired at 23:55.
> SLO budget consumed: 47% in last hour, 91% for the month.
> Runbook: 'auth-service latency spike' (last used 6 weeks ago by @sarah — playbook attached).
> On-call backup is @sarah (00:00–08:00 UTC).
> Suggested first action: rollback CT-2847 (`gh pr revert 2847`), then investigate jwt-decode change with @mike at 08:00.
> 3 similar incidents in last 12 months: 2 root-caused to dep version, 1 to config.
> Already created #incident-RUN-1138 with full timeline."

**The first time the on-call engineer gets the full picture in Slack at 2am without opening 4 tools — and an auto-created incident channel with a runbook — they never go back.**

---

## Layer 7 — Ask the Brain

### Users
Every role. Developer "why was this blocked?", compliance officer "do we cover CC6.1?", manager "what's slowing down auth-service?", security engineer "which repos have KEV-listed CVEs?", finance "what's our top CI-cost PR this month?"

### The pain today
There is no unified Q&A API. `compliance_ask` and `slack_qa` are separate strategy-specific paths.
There is no `repo_scopes` enforcement on Q&A. Citations leak across repos. There is no chain_hash receipt.

### Brain atoms to ingest (query-time, any combination)

| Query intent | Atoms pulled | Example question |
|-------------|-------------|-----------------|
| Change status | `ChangeAtom`, `DecisionAtom`, `ReviewAtom` | "Why is CT-2847 blocked?" |
| Risk landscape | `ThreatAtom`, `ExternalIntelAtom`, `KnownExploitedAtom`, `SecretLeakAtom`, `LicenseAtom` | "Which files have the most CWE-89 findings?" |
| Compliance evidence | `ComplianceEvidenceAtom`, `PolicyAtom`, `ProvenanceAtom`, `CommitmentAtom`, `DataClassificationAtom` | "Show me evidence for SOC2 CC6.1" |
| Ownership | `PersonAtom`, `TeamAtom`, `CodeAtom`, `ExpertiseAtom` | "Who owns the auth module?" |
| Incident history | `IncidentAtom`, `PostmortemAtom`, `RuntimeErrorAtom`, `ChangeAtom` (SIMILAR_CHANGE) | "What changes preceded the last auth incident?" |
| Precedent lookup | `DecisionAtom`, `MeetingDecisionAtom`, `RfcAtom`, `AdrAtom` | "Has anyone solved rate limiting here before?" |
| Policy explanation | `PolicyAtom`, `ThreatAtom`, `GovernanceTraceAtom`, `AdrAtom` | "Why does no-raw-sql exist?" |
| Readiness explanation | `ChangeAtom.readiness_components`, `ThreatAtom`, `ReviewAtom`, `SloBudgetAtom`, `OnCallAtom`, `TimeWindowAtom` | "What's blocking the payment release?" |
| Expertise lookup | `PersonAtom.expertise_domains`, `ExpertiseAtom`, `DecisionAtom`, `MeetingDecisionAtom` | "Who on the team has worked on OAuth?" |
| Agent activity | `AgentAtom`, `ProvenanceAtom` | "What did the CI agent do to CT-2847?" |
| **(NEW)** Business context | `TicketAtom`, `EpicAtom`, `OkrAtom`, `RoadmapItemAtom`, `CustomerAtom`, `CustomerImpactAtom` | "What's the Q1 OKR progress on the auth rewrite?" |
| **(NEW)** Operations | `DeployAtom`, `RollbackAtom`, `CanaryAtom`, `PerformanceAtom`, `AlertAtom`, `SloBudgetAtom` | "What was the last deploy to payment-service?" |
| **(NEW)** Cost | `CostAtom`, `CiRunAtom`, `BuildArtifactAtom` | "What's our highest-cost CI workflow this month?" |
| **(NEW)** Design history | `RfcAtom`, `AdrAtom`, `DocumentAtom`, `MeetingDecisionAtom` | "Why did we choose OAuth2 over OIDC?" |
| **(NEW)** Customer impact | `CustomerAtom`, `CustomerImpactAtom`, `CommitmentAtom`, `BusinessMetricAtom` | "Which customers care about the auth release?" |
| **(NEW)** Operating constraints | `TimeWindowAtom`, `OnCallAtom`, `CapacityAtom` | "Can we deploy now? Who's on call?" |

### Delivery mechanism

```
Single Platform endpoint (Phase K of brain-sdlc-moat):
  POST /v1/brain/ask
  Body: { question, intent?, context: {repo, pr, change_id, channel, thread_id}, budget_tokens, explain }

  Platform auto-routes by detected intent (see Phase K matrix).
  Adds (NEW): business / operations / cost / customer / operating-constraints intents that
  route to a new `org_context` strategy querying the 4 new atom families.

  Response envelope (unified):
  {
    "answer": "...",
    "strategy_used": "...",
    "intent": "...",
    "citations": [{ "atom_id", "headline", "url" }],
    "confidence": 0.87,
    "chain_hash": "sha256:...",
    "intent_detected": "change",
    "repo_scopes_applied": ["auth-service", "payment-service"],
    "fallback_path": ["change_view", "brain.query"]
  }

  All citations filtered to repo_scopes from JWT.
  PII gate applied before response.
```

### Where it surfaces

**Web chat widget** (`/ask`) — text box, any question, instant answer with cited atoms.

**MCP `brain.ask` tool** — Claude agents call `POST /v1/brain/ask`.

**Slack `/ask-brain <any question>`** — free-form question mode.

**CI job NL debug** — when a CI job fails, query `/v1/brain/ask` with `"Why did the trust score drop?"` and get a human-readable explanation.

**(NEW) IDE inline ask** — Cursor sidecar registers a `brain.ask` MCP tool; agent can ask Brain mid-edit and get back grounded answers without leaving the editor.

**(NEW) Executive dashboard widgets** — `/v1/brain/ask` with pre-canned questions:
- "Top 5 in-flight changes by revenue at risk"
- "OKR progress for engineering Q1 goals"
- "Compliance gaps by framework, weighted by customer commitments"
- "Which teams are blocked on dependencies from other teams?"

**Chain hash receipt**:
Every `POST /v1/brain/ask` response includes a `chain_hash` (Merkle link to cited atoms).
The caller can POST `chain_hash` to `/v1/compliance/verify-chain` to prove grounding.

### Day-1 sticky hook
Manager asks: `"Why is the auth-service release delayed?"`

Response:
> "Change CT-2847 (auth-service) has been blocked for 2 days. readiness_score: 0.54.
> Blocking reasons:
> 1. jwt-decode@3.0.0 has CVE-2024-12345 (CVSS 9.8, KEV-listed). Upgrade required by 2024-12-15.
> 2. 3 AI-generated migration files have 0 human reviews.
> **NEW:** 3. SLO budget for auth-service at 12% (last 30d). One more incident exhausts budget.
> **NEW:** 4. Code freeze for payment-service (shared infra) until Monday.
>
> **NEW:** Linked work:
> • Epic EP-117 (Auth Rewrite Q1) — 7 of 10 stories done, this is the last critical one
> • Customer impact: Acme (ARR $180k) and Globex ($240k) both have open tickets waiting on this
> • Acme DPA 'encrypted-at-rest for PII' is at risk if shipped without parameterization fix
>
> Owner: @sarah (last active 14h ago).
> Resolution time: ~4h based on 3 similar incidents.
> Suggested unblock: parameterize SQL (PR #234 pattern), ship Monday post-freeze, on-call is Mike.
> chain_hash: sha256:a3f9..."

**The first time a non-technical manager gets a complete, sourced, auditable answer with customer context and revenue at risk — without filing a ticket or pinging an engineer — they start using it daily.**

---

## (NEW) Cross-layer context fusion — the wow moments

Brain becomes a coworker when **layers cite each other's atoms** in a single answer. Below are the fusion queries that turn the system from "7 useful tools" into "1 colleague who knows everything."

### Fusion 1 — "Should I ship this now?" (IDE × Readiness × Operations × Business)

Triggered: developer types `git push` on a branch with an open PR.
Query: `POST /v1/brain/ask intent=ship_now context={pr_id}`.
Fuses:
- `ChangeAtom.readiness_band` (Layer 2)
- `TimeWindowAtom` + `OnCallAtom` + `CapacityAtom` (operations)
- `SloBudgetAtom` (operations)
- `CommitmentAtom` + `CustomerImpactAtom` (business)
- `TicketAtom.priority` + `EpicAtom.target_release` (business)
- `IncidentAtom[SIMILAR_CHANGE]` (operations)
Output: a 5-line ship/don't-ship verdict that no single layer could produce.

### Fusion 2 — "Why does this code look this way?" (IDE × Knowledge × Discussion)

Triggered: developer hovers a function in Cursor.
Query: assembler `ide_guidance` extended with `_expand_design_history`.
Fuses:
- `DecisionAtom` touching the file (existing)
- `AdrAtom` + `RfcAtom` whose `linked_files_glob` matches (NEW)
- `MeetingDecisionAtom` mentioning the function name (NEW)
- `DiscussionAtom` from Slack threads citing the file (existing)
- `PatternAtom` / `AntipatternAtom` for the file's domain (NEW)
Output: a "design lineage" tooltip — "This function exists because RFC-014 chose JWT over sessions; ADR-23 forbids raw SQL here; team decided in 2024-09-12 architecture review to standardise on this pattern. See thread #auth-rewrite."

### Fusion 3 — "Who do I talk to about X?" (Identity × Expertise × Presence × Knowledge)

Query: `/ask-brain expert OAuth`.
Fuses:
- `ExpertiseAtom` ranked by confidence (NEW)
- `DecisionAtom` density per person on OAuth-tagged files (existing)
- `RfcAtom.author` + `AdrAtom.author` on OAuth topics (NEW)
- `MeetingDecisionAtom.participants` for OAuth meetings (NEW)
- `PresenceAtom` to surface who's available right now (NEW)
- `OnCallAtom` so on-call experts get a flag (NEW)
Output: ranked, available, contactable experts with evidence.

### Fusion 4 — "What just broke and what's the blast radius?" (Operations × Change × Business × Compliance)

Triggered: PagerDuty incident webhook.
Fuses:
- `IncidentAtom` (new — real data, not just seeded)
- Most-recent `DeployAtom` / `ChangeAtom` to affected services
- `RuntimeErrorAtom` stack-top file → maps to `CodeAtom` → maps back to the PR
- `CustomerImpactAtom` for any customer whose `affected_services` overlap (NEW)
- `CommitmentAtom` at risk (NEW)
- `SloBudgetAtom` remaining (NEW)
- `RunbookAtom` for the scenario (NEW)
- `PostmortemAtom` of the 3 most-similar past incidents (NEW)
Output: incident-channel header pre-filled with timeline, blast radius (customer + revenue + SLO), runbook, suggested first actions.

### Fusion 5 — "Are we on track for the quarter?" (Business × Change × Operations × Risk)

Query: executive dashboard auto-refresh.
Fuses:
- `OkrAtom` + `EpicAtom` + `TicketAtom` (NEW)
- `ChangeAtom` linked to each ticket (existing)
- `IncidentAtom` time-lost per epic (NEW)
- `ThreatAtom` blocking epics (existing)
- `CommitmentAtom` linked to OKR-promised features (NEW)
- `BusinessMetricAtom` actual vs target (NEW)
Output: per-OKR scorecard with the engineering reality (open changes, threats, incidents, time-to-ship trend) overlaid.

### Fusion 6 — "Is this PR safe AND useful?" (CI × Business × Knowledge)

Triggered: PR open.
Fuses:
- Existing CI/CD layer (Layer 3) outputs
- `TicketAtom` it claims to implement — checks acceptance criteria coverage (NEW)
- `RfcAtom` / `AdrAtom` for the affected files — checks alignment (NEW)
- `CustomerImpactAtom` waiting on the parent ticket — adds urgency (NEW)
- `CostAtom` delta — CI minutes, image size, expected runtime cost (NEW)
- `PerformanceAtom` p99 delta (NEW)
Output: a PR comment that combines security, design alignment, business priority, and cost.

---

## (NEW) Real-time and proactive surfaces

Today the strategy is pull-on-request + push-to-channel. To behave as a coworker, Brain needs three more surfaces:

### Surface A — Streaming IDE context

When a new `ThreatAtom`, `PolicyAtom`, `AdrAtom`, `IncidentAtom`, or `CommitmentAtom` lands that affects a file open in any active IDE session:

```
Push (Brain → Platform WebSocket → sidecar):
  match(LiveActivityAtom)-[:OPEN_FILE]->(CodeAtom)
  WHERE CodeAtom.path matches new atom's scope
  → send notification, sidecar renders an inline diff or tooltip
```

Latency target: ≤1 s end-to-end.

### Surface B — Presence and coordination

`PresenceAtom` (from Slack presence + calendar busy) + `LiveActivityAtom` (from IDE sidecar) create a real-time "who's working where right now" map.

Use cases:
- "Sarah is in the same file — coordinate before commit"
- "Owner is in a meeting — wait or escalate to deputy"
- "Reviewer is online and idle — request review now, they'll see it"

### Surface C — Anticipatory notifications

Brain proactively notifies based on rules over the graph, not just direct hits:

| Trigger | Notification |
|---------|--------------|
| New `KnownExploitedAtom` lands for a dep used in a `DependencyAtom` → DM the author of the PR that added it | "FYI — the jwt-decode dep you added 3 weeks ago is now on CISA KEV. Here's the upgrade PR pattern from another team." |
| `PolicyExceptionAtom.expires_at` within 7 days → DM the approver | "Your `crypto-legacy-allowance` exception expires Friday. Re-validate or it will block PR analyses on Monday." |
| `SloBudgetAtom.remaining < 20%` → DM service owner + on-call | "auth-service SLO budget at 18%. One more 5-min incident exhausts it." |
| `CommitmentAtom` deadline within 30 days with no linked completion evidence → DM compliance owner + engineering lead | "Acme DPA encryption-at-rest commitment due in 30 days — no ProvenanceAtom yet." |
| `ChangeAtom.readiness_band` flips green → notify PR author + on-call | "CT-2847 is now ready to deploy." |
| New `MeetingDecisionAtom` overrides an `AdrAtom` → DM all PR owners in scope | "Yesterday's architecture meeting changed the rate-limiting approach. 3 open PRs need to align." |
| `IncidentAtom` linked to a `ChangeAtom` you authored | "Your change CT-2847 was implicated in incident INC-1138. Postmortem doc auto-created — please review." |

All notifications go through the same `BRAIN_ASK_ENABLED` / `BRAIN_PROACTIVE` flag pair so operators can disable them per-org without code change.

---

## Updated summary: atom-to-layer ingestion matrix

| Atom | Compliance | Readiness | CI/CD | RBAC | Policy | Slack | Ask |
|------|-----------|-----------|-------|------|--------|-------|-----|
| `ChangeAtom` | ✓ | ✓✓ | ✓ | — | ✓ | ✓✓ | ✓✓ |
| `DecisionAtom` | ✓ | ✓ | ✓ | — | ✓✓ | ✓ | ✓ |
| `ReviewAtom` | ✓✓ | ✓✓ | ✓ | — | — | ✓ | ✓ |
| `ThreatAtom` | ✓ | ✓✓ | ✓✓ | — | ✓✓ | ✓✓ | ✓✓ |
| `PolicyAtom` | ✓ | — | ✓✓ | — | ✓✓ | — | ✓ |
| `ProvenanceAtom` | ✓✓ | — | ✓ | — | — | — | ✓ |
| `ComplianceEvidenceAtom` | ✓✓ | — | — | — | — | — | ✓✓ |
| `PersonAtom` | — | — | — | ✓✓ | — | ✓✓ | ✓ |
| `TeamAtom` | — | — | — | ✓✓ | — | ✓ | ✓ |
| `GovernanceTraceAtom` | ✓✓ | — | — | ✓ | ✓✓ | — | ✓ |
| `AgentAtom` | ✓✓ | ✓ | ✓ | — | — | — | ✓ |
| `IncidentAtom` | ✓ | ✓✓ | — | — | — | ✓✓ | ✓ |
| `DiscussionAtom` | — | — | — | — | — | ✓✓ | ✓ |
| `FeedbackAtom` | — | — | — | — | — | ✓✓ | — |
| `ExternalIntelAtom` | — | ✓✓ | ✓✓ | — | — | — | ✓✓ |
| `ArchitectureRuleAtom` | — | — | — | — | ✓✓ | — | — |
| `DefensiveTechniqueAtom` | — | — | — | — | ✓✓ | — | — |
| `RepoAtom` | — | — | — | ✓✓ | — | — | ✓ |
| **(NEW)** `CommitmentAtom` | ✓✓ | ✓✓ | ✓ | — | ✓ | ✓ | ✓✓ |
| **(NEW)** `DataClassificationAtom` | ✓✓ | — | ✓ | — | ✓✓ | — | ✓ |
| **(NEW)** `PolicyExceptionAtom` | ✓✓ | — | ✓ | — | ✓✓ | ✓ | ✓ |
| **(NEW)** `AccessGrantAtom` + `JitAccessAtom` | ✓✓ | — | — | ✓✓ | — | — | ✓ |
| **(NEW)** `PermissionRequestAtom` | ✓ | — | — | ✓✓ | — | ✓ | — |
| **(NEW)** `DeployAtom`, `ReleaseAtom`, `RollbackAtom`, `CanaryAtom`, `BuildArtifactAtom` | ✓✓ | ✓✓ | ✓ | — | — | ✓ | ✓✓ |
| **(NEW)** `CiRunAtom` | — | ✓ | ✓✓ | — | — | — | ✓ |
| **(NEW)** `SloBudgetAtom` | ✓ | ✓✓ | — | — | — | ✓✓ | ✓✓ |
| **(NEW)** `PerformanceAtom` | — | ✓✓ | ✓ | — | — | ✓ | ✓ |
| **(NEW)** `RuntimeErrorAtom` + `AlertAtom` | — | ✓✓ | — | — | — | ✓✓ | ✓✓ |
| **(NEW)** `PostmortemAtom` + `RunbookAtom` | ✓ | ✓ | — | — | ✓ | ✓✓ | ✓✓ |
| **(NEW)** `CapacityAtom` | — | ✓✓ | — | — | — | — | ✓ |
| **(NEW)** `FeatureFlagAtom` | ✓ | ✓✓ | ✓ | — | — | ✓ | ✓ |
| **(NEW)** `CostAtom` | — | ✓ | ✓ | — | — | — | ✓ |
| **(NEW)** `TicketAtom` + `EpicAtom` + `SprintAtom` + `OkrAtom` + `RoadmapItemAtom` | ✓ | ✓ | ✓ | — | — | ✓✓ | ✓✓ |
| **(NEW)** `CustomerAtom` + `CustomerImpactAtom` + `BusinessMetricAtom` | ✓ | ✓✓ | — | — | — | ✓ | ✓✓ |
| **(NEW)** `OnCallAtom` + `TimeWindowAtom` | — | ✓✓ | ✓ | — | ✓ | ✓✓ | ✓ |
| **(NEW)** `DocumentAtom` + `RfcAtom` + `AdrAtom` | — | — | ✓ | — | ✓✓ | ✓ | ✓✓ |
| **(NEW)** `MeetingDecisionAtom` | — | — | — | — | ✓ | ✓✓ | ✓✓ |
| **(NEW)** `PatternAtom` + `AntipatternAtom` + `LibraryRecommendationAtom` | — | — | ✓ | — | ✓✓ | — | ✓ |
| **(NEW)** `ExpertiseAtom` | — | — | — | ✓ | — | ✓✓ | ✓✓ |
| **(NEW)** `SecretLeakAtom` + `LicenseAtom` + `SbomAtom` | ✓ | ✓ | ✓✓ | — | ✓ | — | ✓ |
| **(NEW)** `LiveActivityAtom` + `PresenceAtom` | — | — | — | ✓ | ✓ | ✓ | — |

✓✓ = primary source for this layer's core value | ✓ = enrichment signal

---

## Updated implementation sequence

The original 7 layers stay in their current order. The new work is layered in two phases:

### Phase 0 — Close the silent ingestion gaps (foundation)

Without these, the wow moments below are theatre. Sequence by leverage:

1. **Jira / Linear plugin (real)** + `raw.ticket` extractor → `TicketAtom`/`EpicAtom`/`SprintAtom`/`OkrAtom` family. Closes the business-context gap for every layer.
2. **Sentry + PagerDuty + Datadog plugins** + `raw.runtime` extractor → real `IncidentAtom`, `RuntimeErrorAtom`, `AlertAtom`, `SloBudgetAtom`, `PerformanceAtom`. Unlocks Layer 2 precedent_safety and Layer 6 incident bot.
3. **Snyk + Semgrep + Trivy + GitGuardian plugins** + `raw.scan` extractor → multi-source `ThreatAtom` enrichment + `SecretLeakAtom`/`LicenseAtom`/`SbomAtom`. Layer 3 second-opinion findings.
4. **Confluence + Notion plugins + repo `/docs` walker** + `raw.docs` extractor → `DocumentAtom`/`RfcAtom`/`AdrAtom`/`RunbookAtom`. Brain finally remembers *why*.
5. **PagerDuty schedule + calendar + freeze-window config** → `OnCallAtom` + `TimeWindowAtom`. Unlocks "don't ship now" answers.
6. **Extend `github_extractor`** to materialize `CiRunAtom`/`DeployAtom`/`ReleaseAtom`/`RollbackAtom` (Phase G of `brain-sdlc-moat`).
7. **Customer source (Salesforce / HubSpot / Zendesk) plugin** + `raw.customer` topic → `CustomerAtom`/`CustomerImpactAtom`/`CommitmentAtom`. Brain knows which customers care.
8. **Cloud audit / infra plugins (AWS CloudTrail, Argo CD, Terraform Cloud, k8s admission)** via `generic` framework → `AccessGrantAtom`/`JitAccessAtom`/infra-side `DeployAtom`.
9. **Daily-batch `ExpertiseAtom` materializer** — derived from PersonAtom + DecisionAtom + DiscussionAtom density.

### Phase 1 — Wire the consuming layers

Original sequence from the strategy doc still holds:

1. **Ask the Brain** (`POST /v1/brain/ask`) — single unified endpoint; **adds (NEW)** the `org_context` strategy that fuses business + operations + cost + customer atoms.
2. **Policy Enforcement** — `ArchitectureRuleAtom` + `GovernanceTraceAtom` recurrence in `secure_diff_review`; **adds (NEW)** `AdrAtom`/`PatternAtom`/`DataClassificationAtom`/`CommitmentAtom` in `secure_intent`.
3. **Release Readiness** — `readiness_components` drill-down + KEV/EPSS banner; **adds (NEW)** operating-window panel, customer-impact rail, commitment guardrail, perf delta, canary status, flag-gated suggestion.
4. **CI/CD** — Brain trust score as a GitHub check; **adds (NEW)** linked-work section, supply-chain section, test flake warning, design-context callout, cost note.
5. **Slack Ingestion** — fix `/ask-brain` parser + proactive bot notifications; **adds (NEW)** auto-incident channel creation with runbook + on-call + customer impact.
6. **Compliance & Provenance** — `ReviewAtom` human-oversight panel + `AgentAtom` transparency table; **adds (NEW)** customer commitment grid, exception register, PII data-flow map, access-review tile, outcome strip.
7. **Repo RBAC** — `PersonAtom` → `repo_scopes` JWT claim + Brain Cypher enforcement; **adds (NEW)** unused-access auto-revoke and ExpertiseAtom-driven suggestions.

### Phase 2 — Real-time & proactive

8. **WebSocket streaming context to active IDE sessions** — atom-change notifications to sidecars.
9. **Presence/LiveActivity** ingestion from Slack presence + IDE heartbeat.
10. **Anticipatory notification rules engine** — the 7 trigger types from "Surface C".
11. **Cross-layer fusion strategies** — the 6 fusion queries; each becomes a named assembler strategy with its own budget.

---

## Final coverage check — does the plan produce coworker-grade answers?

Use this as the acceptance criterion for the integration plan. Every question below must have a sourced, citation-backed answer within the budget:

| Coworker question | Atoms required | Layer answering |
|---|---|---|
| "Why did we choose this design?" | `RfcAtom`, `AdrAtom`, `DocumentAtom`, `DecisionAtom`, `MeetingDecisionAtom` | Layer 7 + Layer 5 |
| "Who knows this code best?" | `ExpertiseAtom`, `PersonAtom`, `DecisionAtom`, `RfcAtom.author` | Layer 7 + Layer 6 |
| "What just broke and is it me?" | `IncidentAtom`, `RuntimeErrorAtom`, `AlertAtom`, `DeployAtom`, `ChangeAtom` | Layer 6 + Layer 2 |
| "Should I ship now?" | `ChangeAtom`, `TimeWindowAtom`, `OnCallAtom`, `SloBudgetAtom`, `CapacityAtom`, `CommitmentAtom`, `CanaryAtom` | Layer 2 |
| "Who's the customer impact?" | `CustomerAtom`, `CustomerImpactAtom`, `BusinessMetricAtom`, `CommitmentAtom` | Layer 7 |
| "Is this PR safe?" | All Layer 3 atoms + `SecretLeakAtom`, `LicenseAtom`, `AdrAtom`, `DataClassificationAtom` | Layer 3 |
| "What are we committed to and where's the proof?" | `CommitmentAtom`, `ComplianceEvidenceAtom`, `ProvenanceAtom`, `DataClassificationAtom`, `DeployAtom`, `BuildArtifactAtom` | Layer 1 |
| "Who has access and why?" | `AccessGrantAtom`, `JitAccessAtom`, `PermissionRequestAtom`, `ExpertiseAtom`, `DecisionAtom` | Layer 4 |
| "What did this org decide about pattern X?" | `DecisionAtom`, `MeetingDecisionAtom`, `RfcAtom`, `AdrAtom`, `PatternAtom`, `AntipatternAtom` | Layer 7 + Layer 5 |
| "What's the cost of this change/repo/PR?" | `CostAtom`, `CiRunAtom`, `BuildArtifactAtom`, `DependencyAtom` | Layer 7 |
| "Are we on track for the quarter?" | `OkrAtom`, `EpicAtom`, `SprintAtom`, `ChangeAtom`, `IncidentAtom`, `BusinessMetricAtom` | Layer 7 |
| "What policies are at risk of being violated right now?" | `PolicyAtom`, `ChangeAtom`, `GovernanceTraceAtom`, `PolicyExceptionAtom`, `ThreatAtom` | Layer 5 + Layer 1 |
| "Who's available to help me with this?" | `PresenceAtom`, `OnCallAtom`, `ExpertiseAtom`, `LiveActivityAtom` | Layer 7 |
| "Has the team done something like this before?" | `DecisionAtom`, `MeetingDecisionAtom`, `PatternAtom`, `IncidentAtom[SIMILAR_CHANGE]` | Layer 5 + Layer 7 |
| "What changed this week that I missed?" | `ChangeAtom`, `DeployAtom`, `ReleaseAtom`, `PolicyAtom`, `IncidentAtom`, `AdrAtom` (all filtered to user's `repo_scopes`) | Layer 7 |

When all 15 produce useful, sourced answers in production data within their budgets, the Brain has crossed from "product" to "coworker." That is the bar.

---

## Cross-references

- `brain-sdlc-moat_bfb243fd.plan.md` — phase-by-phase integration plan (Phases A–K). This document defines the **what to ingest**; that plan defines **how to wire it**.
- `brain-zero-to-hero.md` — the end-user journey.
- `backend/brain/core/brain_core/atoms/types.py` — current `AtomType` enum. The (NEW) atoms in this doc need to be added there as part of Phase 0.
- `backend/brain/infra/redpanda/topics.yaml` — topic plan. The new `atoms.*` topics (ticket, deploy, release, rollback, ci_run, runbook, adr, etc.) need to be added.
- `backend/services/brain_bridge/fork_emit.py` — Where new `fork_emit_*` helpers go for each new source.
- `backend/brain/extractors/extractors/` — Where new extractors live (one per `raw.*` topic).
- `backend/brain/assembler/brain_assembler/strategies/` — Where new strategies (`org_context`, `ship_now`, `design_history`, `incident_response`) live for the cross-layer fusion queries.
