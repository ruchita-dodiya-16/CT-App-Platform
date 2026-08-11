# Compliance & Provenance Backend Integration Plan

This document is a discussion plan for integrating the Brain compliance and provenance feature set into the production platform backend. It is based on the provided integration guide plus a read-only verification of the current repository state.

No implementation changes have been made for this integration. This is intended for team review before coding starts.

## 1. Executive Summary

The Brain API already exposes the core compliance and provenance capabilities:

- Compliance evidence collection, coverage, export, and natural language querying.
- Change provenance lineage with `chain_hash` audit proof.
- Per-agent lineage and cross-agent action reporting.
- Internal audit chain verification tooling.

The production platform backend already has proxy routes for several of these features, but the platform-facing Pydantic schemas do not currently match the Brain API response shapes. If the frontend is connected before these schema mismatches are resolved, key fields such as `bundles`, `gaps`, `items`, `attestation`, and `chain_hash` can be dropped or fail response validation.

The recommended approach is to treat schema alignment and route contract hardening as Phase 1, then discuss higher-risk product integrations such as CI gates, Slack reporting, and React UI separately.

## Simple Explanation: Where Compliance Fits Today

The current platform already has a governance flow. Compliance should not be a separate product flow at first. It should sit on top of the same governance, trace, and audit data that the platform already creates.

Current platform flow:

```text
Developer uses Cursor / IDE
        |
        v
MCP hook sends AI action to platform backend
        |
        v
Governance checks policy and returns allow / warn / block
        |
        v
Platform stores trace, verdict, action metadata, and audit history
```

Compliance uses that existing history to answer:

- Did AI-generated work follow our policies?
- Which controls are covered by real evidence?
- Which changes have gaps or missing review?
- Who or what agent made the change?
- What proof can we show to an auditor?

So the first version of compliance is mostly a reporting and evidence layer over the current governance flow.

### Where Users Would See It

1. In the governance dashboard

   Add a compliance summary beside existing governance metrics:

   - Overall compliance coverage percentage.
   - Number of controls with gaps.
   - High-severity compliance gaps.
   - Last generated audit proof / `chain_hash`.

   Backend route to use later:

   - `GET /v1/compliance/coverage`

2. On a change detail page

   When a user opens a change, show a provenance panel:

   - Which AI agent touched this change.
   - What context the agent used.
   - Which policies were applied.
   - Whether a human reviewed it.
   - The audit proof for that change.

   Backend route to use later:

   - `GET /v1/provenance/changes/{change_id}`

3. In an evidence/export flow

   For SOC2, ISO 27001, or EU AI Act discussions, the platform can generate an evidence bundle:

   - Controls.
   - Evidence records.
   - Gaps.
   - Signed attestation.
   - Tamper-evident `chain_hash`.

   Backend routes to use later:

   - `POST /v1/compliance/evidence`
   - `POST /v1/compliance/export`

4. In an agent oversight page

   Security or governance users can review agent behavior across changes:

   - Which agents changed code.
   - Which actions had human review.
   - Which actions created outputs.
   - Which policies were applied.

   Backend routes to use later:

   - `GET /v1/provenance/agents/{agent_id}/lineage`
   - Future platform proxy for Brain `GET /agent-actions`

5. In PR / CI later, not first

   Later, compliance can become a gate:

   - A PR opens.
   - Platform asks Brain to verify the agent action.
   - A score or verdict is posted back to the PR.
   - The team may choose to warn first, then block later.

   This should be discussed separately because blocking developer workflows needs clear thresholds and override rules.

### What To Build First

The simplest useful flow is:

```text
Governance data already exists
        |
        v
Brain calculates compliance coverage and provenance
        |
        v
Platform proxy exposes that data safely
        |
        v
Frontend shows coverage, gaps, provenance, and export
```

This means the first backend work should not be CI blocking or Slack alerts. The first backend work should be making sure the platform proxy returns the Brain compliance data correctly.

In plain terms:

- Use compliance first as visibility.
- Use provenance first as explainability.
- Use export first as auditor evidence.
- Use verify gates later as enforcement.

## 2. Verified Current State

### Platform Backend

Verified files:

- `backend/api/v1/schemas/compliance.py`
- `backend/api/v1/schemas/provenance.py`
- `backend/api/v1/routes/compliance.py`
- `backend/api/v1/routes/provenance.py`
- `backend/services/brain_bridge/integrations.py`
- `backend/services/brain_bridge/flags.py`

Findings:

- Platform compliance routes already exist:
  - `POST /v1/compliance/evidence`
  - `POST /v1/compliance/export`
  - `GET /v1/compliance/coverage`
  - `POST /v1/compliance/ask`
- Platform provenance routes already exist:
  - `GET /v1/provenance/changes/{change_id}`
  - `GET /v1/provenance/agents/{agent_id}/lineage`
- These routes already preserve RBAC and Brain feature flag gating.
- Route-level `response_model` annotations are already present.
- The main issue is that the response models are still shaped around older or simplified contracts.
- `verify_agent_action()` exists in `backend/services/brain_bridge/integrations.py` and is exported from `backend/services/brain_bridge/__init__.py`, but no platform route or workflow currently calls it.
- Feature flags are loaded from environment variables in `backend/services/brain_bridge/flags.py`. They remain off unless `BRAIN_ENABLED` and the specific `BRAIN_*` flag are enabled.

### Brain API

Verified files:

- `backend/brain/api/brain_api/routes/compliance.py`
- `backend/brain/api/brain_api/routes/provenance.py`
- `backend/brain/api/brain_api/routes/agent_actions.py`

Brain API response shapes confirm the integration guide's central concern:

- Evidence returns `bundles`, not `controls`.
- Coverage controls can include `gaps`, `gap_count`, `total_records`, `compliant_records`, and `severity`.
- Coverage response returns `chain_hash`.
- Export returns `content`, `content_type`, `format`, and `attestation`, not `download_url`.
- Compliance ask returns `cypher_used`, `result_count`, `error`, and `chain_hash`, not `citations`.
- Provenance returns structured fields such as `change`, `provenance_atoms`, `context_consumed`, `policies_applied`, `human_reviewers`, `triggered_by`, and `chain_hash`.
- Agent lineage returns `items`, `count`, and `chain_hash`, not `actions` or `total_actions`.
- Cross-agent reporting exists in Brain at `GET /agent-actions`, but there is no matching platform proxy route yet.

## 3. Key Discussion Points For The Team

### A. Should Platform Schemas Mirror Brain Exactly?

Recommendation: yes for these endpoints.

These endpoints are effectively platform proxies over Brain contracts. Introducing platform-specific renaming increases the chance of silently dropping audit-relevant fields. In particular, `chain_hash` and `attestation` should pass through unchanged.

Open question:

- Do we want the platform API to be a thin contract mirror of Brain, or do we want a stable public contract that intentionally diverges from Brain internals?

### B. How Strict Should Response Validation Be?

Recommendation: strict enough to protect known fields, flexible enough for nested graph payloads.

For top-level response objects, use explicit Pydantic models. For graph-heavy or evolving nested objects, allow `dict[str, Any]` where the Brain schema is not yet stable.

Open question:

- Should unknown fields be preserved for compliance/provenance responses so the frontend can adopt new Brain fields without another backend deploy?

### C. Is `verify_agent_action()` A Platform Feature Or A CI Feature?

Recommendation: split it into two product decisions.

First, expose or wire advisory verification inside the platform for internal change records. Second, separately design GitHub/CI merge gating with product, security, and developer experience sign-off.

Open questions:

- What is the first user-facing surface for verification: change detail page, PR comment, PR status check, or IDE panel?
- Should the first version be advisory only, or can it block merges?
- What score threshold, exception process, and audit trail are required before blocking merges?

### D. Where Should Audit Chain Verification Live?

Recommendation: discuss a platform REST wrapper around the existing Brain audit verifier, but do not implement it until auditor workflow requirements are agreed.

Open questions:

- Is the user an internal admin, customer admin, or external auditor?
- Should verification accept a chain range, an exported package, or a single `chain_hash`?
- Should the endpoint return machine-readable verification status only, or a human-readable attestation report?

### E. Frontend Should Use Platform Proxy, Not Brain Directly

Recommendation: frontend should call platform `/v1/...` routes after backend contracts are aligned.

The current `frontend/src/pages/brain/brainClient.js` talks directly to Brain API for demo-style Brain pages. Production compliance and provenance UI should use platform routes for RBAC, tenancy, feature flags, and future public API stability.

Open question:

- Do we keep the existing Brain demo client separate from the production platform client, or migrate Brain pages gradually behind platform APIs?

## 4. Proposed Phased Plan

### Phase 0 — Team Agreement

Goal: align on contract shape, release boundaries, and risk level before coding.

Discussion checklist:

- Confirm platform API should preserve Brain field names for compliance/provenance.
- Confirm `chain_hash` is mandatory to preserve when Brain returns it.
- Confirm whether cross-agent report is needed in the first release.
- Confirm whether verify gate is advisory-only for the first release.
- Confirm production frontend will call platform proxy routes only.

Deliverable:

- Approved backend contract plan and implementation ticket breakdown.

### Phase 1 — Schema Alignment

Goal: make platform Pydantic schemas match the Brain responses.

Files to update later:

- `backend/api/v1/schemas/compliance.py`
- `backend/api/v1/schemas/provenance.py`

Expected changes:

- Replace `ComplianceEvidenceResponse.controls` with `bundles`.
- Make evidence `scope` optional or remove platform injection assumptions where Brain does not return it.
- Add `chain_hash` to evidence, coverage, and ask responses.
- Replace coverage `gap: str` with `gaps: list[dict]`.
- Move remediation to the response level.
- Replace ask `citations` with `cypher_used`, `result_count`, and `error`.
- Replace export `download_url` with `content`, `content_type`, and `attestation`.
- Replace flat provenance `lineage` with structured Brain lineage fields.
- Replace agent `actions` with `items`.

Tests to add:

- Schema parsing tests using representative Brain response payloads.
- Regression tests that assert `chain_hash` and `attestation` are preserved.

### Phase 2 — Proxy Contract Hardening

Goal: ensure existing platform proxy routes return the aligned schemas without losing fields.

Files to review later:

- `backend/api/v1/routes/compliance.py`
- `backend/api/v1/routes/provenance.py`

Expected work:

- Keep existing RBAC and feature flag checks.
- Keep existing `response_model` annotations, updating them only as schemas change.
- Verify that route constructors do not strip Brain fields unintentionally.
- Add integration tests with mocked Brain responses.

### Phase 3 — Missing Platform Proxy Routes

Goal: expose Brain functionality needed by production UI and auditor workflows.

Candidate routes:

- `GET /v1/agent-actions`
- `POST /v1/compliance/verify-chain`

Discussion needed before implementation:

- Exact request/response contract.
- RBAC permission names.
- Feature flag ownership.
- Whether `verify-chain` should wrap CLI logic directly or call a Brain API endpoint if one is added first.

### Phase 4 — Verification Workflow

Goal: decide how `verify_agent_action()` becomes part of platform workflows.

Options:

- Background verification after platform change creation.
- Manual verify button in the change detail view.
- GitHub webhook verification on PR open/sync.
- CI status check with optional merge blocking.

Recommendation:

- Start with advisory verification and visible provenance receipts.
- Only introduce merge blocking after thresholds, false-positive handling, and admin override flows are defined.

### Phase 5 — Frontend Integration

Goal: build production React surfaces against the platform proxy after backend contracts are stable.

Candidate UI surfaces:

- Compliance dashboard.
- Evidence panel.
- Signed export action.
- Natural language compliance query.
- Change detail provenance panel.
- Agent oversight panel.
- Cross-agent compliance report.

Important constraint:

- Production React should not call Brain API directly for these features.

## 5. Suggested Ticket Breakdown

1. Align compliance schemas with Brain API payloads.
2. Align provenance and agent lineage schemas with Brain API payloads.
3. Add mocked route tests for compliance proxies.
4. Add mocked route tests for provenance proxies.
5. Design and optionally implement `GET /v1/agent-actions` platform proxy.
6. Design `POST /v1/compliance/verify-chain` contract.
7. Decide advisory versus blocking verification behavior.
8. Design frontend data contracts and page-level RBAC states.
9. Add production React components after backend contract approval.
10. Add staging validation checklist and Postman collection updates.

## 6. Risks

- Schema drift could silently remove audit-critical fields if response models are too narrow.
- Exposing `cypher_used` may leak internal graph structure or sensitive identifiers; it should be reviewed before enabling broadly.
- Blocking PRs on verification scores can create developer friction unless thresholds and override flows are clear.
- Chain verification as an auditor-facing feature needs careful UX and access control design.
- Existing Brain demo UI and production platform UI currently have different API access patterns; mixing them could create confusion.

## 7. Recommendation

Approve a narrow first implementation focused on backend contract correctness:

1. Align schemas.
2. Preserve `chain_hash` and `attestation`.
3. Add schema and route tests with mocked Brain responses.
4. Delay CI blocking, Slack digests, auditor self-service, and React production UI until the team agrees on product behavior and access control.

This keeps the first engineering step low-risk while unblocking accurate frontend planning and future governance workflows.

## 8. What Changes Are Needed To Implement This

This section is a concrete change list. It is not yet implemented. Use it as the basis for tickets.

The good news first: the data pipeline that feeds compliance is **already running**. Today, when an AI action is evaluated by the platform governance flow, `backend/api/v1/routes/governance.py` and `backend/services/governance/policy_engine.py` already call `fork_emit_governance_verdict(...)` which pushes the event to Brain over Redpanda. Brain then turns those events into graph atoms (Change, Provenance, Policy, Person, Review) that feed compliance evidence and provenance lineage. That means most of the work below is **read-side**: exposing what Brain already produces, and aligning contracts so nothing is dropped on the way out.

### 8.1 Platform Backend Changes

#### Modify — schema files

- `backend/api/v1/schemas/compliance.py`
  - `ComplianceEvidenceResponse`
    - Rename `controls: list[ControlEvidence]` to `bundles: list[EvidenceBundle]` (add new `EvidenceBundle` model with `control_id`, `control_name`, `severity`, `total_records`, `compliant_records`, `coverage_pct`, `gap_count`, `gaps: list[dict]`, `query_elapsed_ms`).
    - Make `scope: Optional[str] = None`.
    - Add `chain_hash: Optional[str] = None`.
    - Add `total_controls`, `fully_compliant_controls`, `gap_count`, `since`, `collected_at` to match Brain payload.
  - `CoverageControl`
    - Replace `gap: Optional[str]` with `gaps: list[dict] = []`.
    - Add `severity: Optional[str] = None`, `total_records: Optional[int] = None`, `compliant_records: Optional[int] = None`, `gap_count: Optional[int] = None`.
    - Remove `remediation` (move to response level).
  - `ComplianceCoverageResponse`
    - Add `chain_hash: Optional[str] = None`.
    - Add `total_controls`, `fully_compliant_controls`, `gap_count`.
    - Add `remediation: Optional[Any] = None` and confirm `executive_summary` already optional.
  - `ComplianceAskResponse`
    - Remove `citations`.
    - Add `cypher_used: Optional[str] = None`, `result_count: Optional[int] = None`, `error: Optional[str] = None`, `chain_hash: Optional[str] = None`.
  - `ComplianceExportResponse`
    - Make `download_url` optional (or remove if no signed-URL workflow is added).
    - Add `content: Optional[Any] = None`, `content_type: Optional[str] = None`, `attestation: Optional[dict] = None`.

- `backend/api/v1/schemas/provenance.py`
  - Replace `ProvenanceLineageResponse` with structured fields that match Brain:
    - `change: Optional[dict] = None`
    - `provenance_atoms: list[dict] = []`
    - `context_consumed: list[dict] = []`
    - `policies_applied: list[dict] = []`
    - `human_reviewers: list[dict] = []`
    - `triggered_by: list[dict] = []`
    - `context_atom_ids: list[str] = []`
    - `policy_ids_active: list[str] = []`
    - `precedent_change_ids: list[str] = []`
    - `explain_narrative: Optional[str] = None`
    - `chain_hash: Optional[str] = None`
  - Optionally introduce typed sub-models (`ProvenanceAtom`, `ContextAtom`, `PolicyApplied`, `HumanReviewer`) once the team agrees on stability of those nested shapes.
  - Replace `AgentLineageResponse.actions: list[AgentActionSummary]` with:
    - `items: list[dict] = []`
    - `count: int = 0`
    - `chain_hash: Optional[str] = None`

#### Modify — proxy routes

- `backend/api/v1/routes/compliance.py`
  - Update `**{...}` spreads in each route to match the new schema field names (e.g. pass `bundles` instead of `controls`).
  - Make sure `chain_hash` and `attestation` from the Brain response are not dropped before returning.
- `backend/api/v1/routes/provenance.py`
  - Same pattern: ensure all structured Brain fields are forwarded.
  - Confirm `response_model` annotations still use the new schemas.

#### Add — new platform proxy routes

- `backend/api/v1/routes/agent_actions.py` (new file)
  - `GET /v1/agent-actions` proxy to Brain `GET /agent-actions`.
  - RBAC: `governance:read`.
  - Flag: `BRAIN_PROVENANCE`.
  - Add a new helper `fetch_agent_actions(...)` in `backend/services/brain_bridge/integrations.py` (analogous to `fetch_agent_lineage`).
- `backend/api/v1/routes/compliance.py`
  - Add `POST /v1/compliance/verify-chain` (only after Brain exposes a verify-chain HTTP endpoint — see Brain section below).
  - RBAC: `governance:analyze`.
  - Flag: `BRAIN_COMPLIANCE`.

#### Modify — bridge integrations

- `backend/services/brain_bridge/integrations.py`
  - Add `fetch_agent_actions(*, org_id, since, human_review, limit, jwt)` to call Brain `GET /agent-actions`.
  - Add `verify_audit_chain(*, org_id, jwt)` once a Brain HTTP endpoint exists.
  - Optional: tighten timeouts for compliance routes if the team wants stricter SLAs.

#### Modify — register new routers

- `backend/api/v1/routes/__init__.py` (or wherever the router list is built)
  - Register the new `agent_actions` router.
  - No change needed for the existing compliance and provenance routers.

#### Wire — verification on the platform side (Phase 4, optional in v1)

- `backend/services/governance/policy_engine.py` or a new `backend/services/governance/verify_hook.py`
  - After a governance verdict is produced and emitted, optionally call `verify_agent_action(...)` as a fire-and-forget background task. Store the returned advisory verdict in the existing trace record.
- `backend/api/v1/routes/governance.py`
  - If we want a manual verify endpoint for UI use, expose `POST /v1/governance/changes/{change_id}/verify` that calls `verify_agent_action`. RBAC: `governance:analyze`. Flag: `BRAIN_VERIFY_AGENT`.

#### Optional — integrations

- `backend/services/github_service.py` (existing)
  - Add a hook on PR open/sync that calls `verify_agent_action` and posts an advisory status check. Keep blocking behavior off until thresholds are agreed.
- `backend/services/chat_integration_service.py` (existing) or a new scheduled task
  - Add a periodic job that calls `compliance_coverage` and posts a digest to Slack. Trigger an alert when `gap_count` increases week over week.
- Note: per the verified state, there is no `backend/integrations/github.py` or `backend/integrations/slack.py`. The doc that suggested those new files should be reconciled with the existing `services/github_service.py` and `services/chat_integration_service.py` patterns. Recommend reusing them.

#### Configuration / environment

- No code change in `backend/services/brain_bridge/flags.py` is required. The flags already exist.
- For dev and staging, set in the relevant `.env` files:
  - `BRAIN_ENABLED=true`
  - `BRAIN_COMPLIANCE=true`
  - `BRAIN_PROVENANCE=true`
  - `BRAIN_NL_QUERY=true`
  - Optional later: `BRAIN_VERIFY_AGENT=true`
- Production rollout of these flags should wait until tests pass and the React UI is approved.

#### Tests

- `backend/tests/test_compliance_schemas.py` (new)
  - Parse representative Brain payloads with the new schemas. Assert that `chain_hash`, `attestation`, `bundles`, and `gaps` survive validation.
- `backend/tests/test_compliance_routes.py` (new)
  - Mock `services.brain_bridge.compliance_*` and assert proxy routes return Brain fields untouched.
- `backend/tests/test_provenance_routes.py` (new)
  - Same pattern for `fetch_provenance` and `fetch_agent_lineage`.
- `backend/tests/test_agent_actions_route.py` (new)
  - Mock `fetch_agent_actions` and assert proxy filtering, RBAC, and flag gating.

### 8.2 Brain Changes

The Brain side is mostly already complete for this scope. Specifically:

- `backend/brain/api/brain_api/routes/compliance.py` — already returns the correct shapes (`bundles`, `chain_hash`, `attestation`, `cypher_used`, `result_count`).
- `backend/brain/api/brain_api/routes/provenance.py` — already returns structured lineage with `chain_hash`.
- `backend/brain/api/brain_api/routes/agent_actions.py` — already returns `items`, `count`, `since`.
- `backend/brain/tools/audit_chain_verifier.py` — exists as a CLI only.

#### Modifications recommended

- `backend/brain/api/brain_api/routes/agent_actions.py`
  - Minor: there is a missing import of `JWTClaims` used in the type hint. Confirm this resolves at runtime under the current Brain auth middleware. If not, add the import.
- `backend/brain/api/brain_api/routes/compliance.py`
  - Optional: add `POST /compliance/verify-chain` HTTP endpoint that wraps `audit_chain_verifier.verify_for_org`. This unblocks the platform `POST /v1/compliance/verify-chain` proxy.
  - Owner decision: scope to `org_id` only, or accept ranges and exported envelope hashes too.
- `backend/brain/tools/audit_chain_verifier.py`
  - Promote `verify_for_org` into a small library function the new HTTP endpoint can import without subprocess.

#### What does not need to change in Brain

- All compliance and provenance read paths.
- The audit chain writer (`brain_api/governance/audit.py`) — already produces `chain_hash` per surface.
- The assembler `compliance_evidence` strategy — already used by the ask endpoint.

### 8.3 Frontend Changes (read-only summary, not part of v1 backend work)

- `frontend/src/services/api.js` (existing axios instance for the platform)
  - Add `getComplianceCoverage`, `getComplianceEvidence`, `exportCompliance`, `askCompliance`, `getChangeProvenance`, `getAgentLineage`, `listAgentActions` calling the platform `/v1/compliance/...` and `/v1/provenance/...` routes.
- `frontend/src/pages/brain/brainClient.js`
  - Do not add compliance or provenance methods here. Keep this client for the existing Brain demo pages only. Production UI must use the platform client so RBAC, tenancy, and flags are enforced server-side.
- New React surfaces (build only after backend contracts are merged):
  - Compliance dashboard tile inside the existing Governance page.
  - Provenance panel inside the existing Change detail page.
  - Evidence Export action inside the Compliance dashboard.
  - Agent Oversight page (cross-agent report) inside Governance.
  - NL Query box inside Compliance dashboard, gated by `BRAIN_NL_QUERY`.

### 8.4 What Stays Untouched

- `backend/services/brain_bridge/fork_emit.py` — emits already cover the events that feed compliance evidence.
- `backend/services/governance/policy_engine.py` and `backend/api/v1/routes/governance.py` — already emit governance verdicts to Brain, no schema or wiring change needed for compliance to start working.
- `backend/brain/demo_ui/` — Streamlit pages remain a separate internal demo surface. Do not couple production UI to them.
- Existing frontend Brain pages — keep using `brainClient.js` until a separate migration is planned.

### 8.5 End-To-End Flow After The Changes Above

```text
IDE / MCP hook
        |
        v
POST /v1/governance/policies/analyze   (existing, unchanged)
        |
        v
policy_engine + governance route emit verdict + raw IDE event   (existing)
        |
        v
fork_emit_governance_verdict / fork_emit_raw_ide  -> Redpanda    (existing)
        |
        v
Brain extractors build ChangeAtom, ProvenanceAtom, PolicyAtom, ReviewAtom
        |
        v
Brain compliance + provenance routes calculate evidence and lineage
        |
        v
Platform proxy routes ( /v1/compliance/*, /v1/provenance/*, /v1/agent-actions ) - aligned schemas
        |
        v
Frontend renders coverage, gaps, provenance, agent oversight, signed export
```

The first implementation milestone only changes the highlighted section: the platform proxy schemas and the new `agent-actions` route. Everything before and after that line is already either built or is product UX work to be discussed separately.

### 8.6 Minimum Viable Change List (v1)

If the team only approves the smallest first step, ship exactly this:

1. Update `backend/api/v1/schemas/compliance.py` and `provenance.py` to match Brain shapes.
2. Update `backend/api/v1/routes/compliance.py` and `provenance.py` to forward all aligned fields.
3. Add `backend/api/v1/routes/agent_actions.py` plus `fetch_agent_actions` in `brain_bridge/integrations.py`.
4. Add tests for schema parsing and proxy responses.
5. Enable `BRAIN_ENABLED`, `BRAIN_COMPLIANCE`, `BRAIN_PROVENANCE`, and `BRAIN_NL_QUERY` in dev and staging only.
6. Defer verification gates, Slack digests, GitHub merge blocking, and chain-verify HTTP endpoint to follow-up phases.

## 9. UI Integration Plan — Compliance & Provenance Inside Engineering Metrics

This section answers three product questions:

1. Can we show compliance and provenance per PR and per developer, not only org-wide?
2. What is the right impact framing for Engineering Management roles?
3. What terminology should we use so this fits naturally inside the existing Engineering Metrics dashboard?

It also locks the UX rules:

- No new top-level pages or nav entries.
- No structural changes to current UI.
- Everything is delivered as additive widgets and view templates inside the existing `/dashboard` (Engineering Metrics) page.
- Reuse the existing skeleton, empty, error, retry, and error boundary primitives so slow-internet behavior matches every other widget.

### 9.1 Why It Fits The Existing UI Without Changes

The current dashboard is widget-driven:

- `frontend/src/components/metrics/MetricsDashboardGrid.jsx` renders a grid of widgets per active view.
- `frontend/src/components/metrics/widgets/index.js` registers each widget type (`WIDGET_REGISTRY`).
- `backend/services/metrics/dashboard_defaults.py` exposes `WIDGET_CATALOG` (title, description, category, sizes, info) and `SYSTEM_TEMPLATES` for seeding default views.
- `frontend/src/components/metrics/widgets/WidgetBase.jsx` already provides `WidgetSkeleton`, `WidgetEmpty`, `WidgetError`, `WidgetErrorBoundary`, `WidgetConfigPrompt`, and `StatCard`.
- `EngineeringMetricsPage` already supports period selection (7d / 30d / 90d), auto-refresh, customize mode, RBAC via `metricsAPI.getAccessSettings`, and per-view personalization.

This means compliance and provenance can ship as new widget types and a new view template. No router change. No layout change. No theme change.

### 9.2 New View Lenses — Org, PR, Developer

Add the following widget lenses, all inside Engineering Metrics:

1. Org-wide (already covered by Section 4)
   - Coverage tile, gap count, last attestation, SOC2 / ISO / EU AI Act selector.
2. PR-based
   - Per-PR provenance receipt, AI vs human contribution, policy hits, advisory verify score.
   - Drill-in opens the existing change detail link, so no new page.
3. Developer-based
   - Per-developer compliance posture: human review rate on AI changes, gap exposure, oversight ratio.
   - Mirrors the existing `developer_spotlight` pattern.
4. Manager / Engineering Management
   - One headline panel that connects compliance and provenance to delivery velocity and AI-assisted work.

All four lenses share the same backend data source (Brain compliance + provenance), with the platform aggregating to the right grain.

### 9.3 New Widgets To Add

These slot into the existing `WIDGET_CATALOG` and `WIDGET_REGISTRY`. Naming follows the existing conventions (snake_case `type`, Title Case `title`, short description, `category`, `default_size`, `sizes`, `required_permission`, `info` block).

- `compliance_coverage` — Compliance Coverage
  - Category: Governance
  - Sizes: small / medium / large
  - Shows overall coverage %, gap count, top failing controls, framework selector.
  - Data: `GET /v1/compliance/coverage`.
- `compliance_gap_breakdown` — Compliance Gaps By Severity
  - Category: Governance
  - Bar / pie of `severity` distribution and `gap_count` per control.
  - Data: same coverage payload, no extra request.
- `provenance_pr_receipt` — PR Provenance Receipt
  - Category: Quality
  - Per-PR: which agents touched it, policies applied, human reviewer, `chain_hash`.
  - Data: `GET /v1/provenance/changes/{change_id}` keyed by PR-linked change id.
- `pr_governance_score` — PR Governance Score
  - Category: Quality
  - Advisory verify score, policy hits, oversight present? for the PR.
  - Data: future `verify_agent_action` advisory result; until wired, render `WidgetConfigPrompt` with "verification not enabled".
- `developer_oversight` — Developer Oversight
  - Category: Productivity
  - For a selected developer: % of AI-assisted changes with human review, exposure to high-severity gaps, review latency.
  - Data: aggregation over `GET /v1/provenance/agents/{agent_id}/lineage` plus existing PR signals.
- `agent_oversight_summary` — Agent Oversight Summary
  - Category: Governance
  - Cross-agent: agents touching code, oversight ratio, last `chain_hash`.
  - Data: future `GET /v1/agent-actions` (Phase 3 proxy).
- `audit_attestation` — Audit Attestation
  - Category: Governance
  - Last signed export envelope: framework, content hash, chain hash, signer, timestamp; "Generate evidence" button calls `POST /v1/compliance/export`.
  - Data: cached last export attestation.
- `compliance_ask` — Compliance Ask
  - Category: Governance
  - NL question box; renders `answer`, `cypher_used` (collapsed), `result_count`, `chain_hash`.
  - Gated by `BRAIN_NL_QUERY` flag.
- `manager_governance_impact` — Engineering Management Impact (see 9.5)
  - Category: Productivity
  - Single composite tile aimed at EM personas (described below).

Each widget reuses `WidgetSkeleton`, `WidgetEmpty`, `WidgetError`, `WidgetErrorBoundary` exactly like existing widgets. No new loading components.

### 9.4 PR-Based And Developer-Based Compliance — Backend Plan

To avoid adding load to slow networks and to keep widgets fast, the platform should pre-aggregate Brain data into compact KPI endpoints, the same pattern Engineering Metrics already uses.

Proposed new platform endpoints (Phase 3 follow-on, not in v1):

- `GET /v1/metrics/compliance/summary?period=30`
  - Returns coverage %, gap count, severity distribution, last attestation hash, framework. Single response, < 5 KB.
- `GET /v1/metrics/compliance/by-pr?pr_id=...`
  - Returns provenance receipt and verify advisory for one PR.
- `GET /v1/metrics/compliance/by-developer?user_id=...&period=30`
  - Returns oversight rate, review latency, gap exposure for one developer.
- `GET /v1/metrics/compliance/by-team?group_id=...&period=30`
  - Returns the same shape but aggregated to a team / group.

Backend file footprint (planned, not implemented):

- New service file `backend/services/metrics/compliance_metrics.py`
  - Wraps `services.brain_bridge.compliance_*` and `fetch_provenance` / `fetch_agent_lineage` and aggregates per period / pr / developer / team.
  - Caches results in Redis short-TTL (30s–60s) so repeated dashboard refreshes do not hammer Brain.
- New routes file `backend/api/v1/routes/metrics_compliance.py`
  - Registers under existing metrics router family.
  - Reuses existing `metrics:read` RBAC and `BRAIN_COMPLIANCE` / `BRAIN_PROVENANCE` flags.
- New tests `backend/tests/test_metrics_compliance.py`.

This keeps widgets thin and fast, and the Brain proxy layer (Section 8) remains the source of truth for raw compliance and provenance data.

### 9.5 Engineering Management Impact Framing

Engineering Managers do not want raw control IDs. They want:

- Are AI-assisted changes safe to ship?
- Where is unreviewed AI work concentrated?
- Is governance slowing down delivery?
- Can I prove this in an audit without engineering effort?

Proposed `manager_governance_impact` widget (single tile, manager view):

- Headline number: "AI Trust Score" — composite of coverage %, oversight rate, advisory verify pass rate.
- Sub-stats:
  - "Reviewed AI changes" — share of AI-assisted PRs with human review, period over period.
  - "Open compliance gaps" — count, with high-severity callout.
  - "Time-to-audit" — minutes from coverage request to signed attestation. Demonstrates reduction.
  - "AI ROI safety" — overlay against existing `impact_insights` widget; PRs that pass governance and ship in target lead time.
- Drilldowns reuse existing widgets:
  - "Reviewed AI changes" → `developer_oversight`.
  - "Open compliance gaps" → `compliance_gap_breakdown`.
  - "Time-to-audit" → `audit_attestation`.
  - "AI ROI safety" → existing `impact_insights` and `pr_lifecycle_compare`.

This keeps EM impact as part of the story Engineering Metrics already tells, instead of becoming a separate compliance product surface.

### 9.6 Terminology Aligned With Engineering Metrics

To fit the dashboard naturally, use Engineering Metrics-style language. Avoid auditor-only terms in widget labels.

| Brain / audit term | Engineering Metrics label |
|--------------------|---------------------------|
| Compliance coverage % | AI Coverage |
| Control gaps | Open Gaps |
| Severity (required / recommended) | Severity (Critical / Recommended) |
| Provenance lineage | Change Provenance |
| ProvenanceAtom | AI Action |
| ChainHash / attestation | Audit Proof |
| Agent oversight | Human Review |
| Verify score | Governance Score |
| `cypher_used` | Query (advanced) — collapsed by default |

Category tags reuse existing ones:

- Productivity: `developer_oversight`, `manager_governance_impact`
- Quality: `provenance_pr_receipt`, `pr_governance_score`
- Governance: `compliance_coverage`, `compliance_gap_breakdown`, `agent_oversight_summary`, `audit_attestation`, `compliance_ask`

### 9.7 Loaders, Skeletons, And Slow-Internet UX

Reuse the existing primitives — no new loading components.

Rules:

- All widgets render `WidgetSkeleton` for the first paint and during refresh, identical to existing widgets.
- Network errors render `WidgetError` with a Retry button.
- Empty datasets render `WidgetEmpty` with a contextual message ("No AI changes in this period").
- Configuration-required states render `WidgetConfigPrompt` (e.g. "Select a developer").
- Wrap each widget in `WidgetErrorBoundary` so a Brain outage cannot blank the dashboard.

Network behavior:

- All requests go through the platform proxy. Even on slow links, payloads are < 10 KB because the metrics endpoints (Section 9.4) pre-aggregate.
- Use the existing `PeriodProvider` and `RefreshContext` so refresh ticks do not re-mount widgets and do not flash the skeleton.
- Add `stale-while-revalidate` on the new metrics endpoints (Cache-Control: `max-age=15, stale-while-revalidate=60`).
- Add Redis short-TTL on the backend so repeated widget renders share results across users in the same org.
- Use `AbortController` (already common in widgets) to cancel in-flight requests on period change.
- For NL ask, show the skeleton for up to 15 s with a one-line status ("Asking compliance graph…"); fail soft into `WidgetError` with retry.

Resilience:

- If `BRAIN_ENABLED=false`, widgets render `WidgetEmpty` with a single line: "Compliance signals not enabled for this environment." This avoids 503 noise on dashboards.

### 9.8 RBAC, Flags, And View Templates

- RBAC: keep the existing `metrics:read` permission for the metrics endpoints and the widgets.
- Cross-call to Brain still enforces `governance:read` and `governance:analyze` at the proxy layer.
- Feature flags: widgets only render content when `BRAIN_COMPLIANCE` and / or `BRAIN_PROVENANCE` are on; otherwise render `WidgetEmpty`.
- New optional system templates in `dashboard_defaults.py`:
  - Update existing `engineering` template to include `manager_governance_impact` and `compliance_coverage` as small widgets.
  - Update existing `developer` view to optionally include `developer_oversight`.
  - Add a new template `governance_overview` seeded with the full set of governance widgets, but only auto-shown to roles with `governance:read`.

This keeps the existing personalization model intact and lets users self-add or remove these widgets via the existing Widget Manager drawer.

### 9.9 Mapping To The Phased Plan

Update the existing phased plan as follows:

- Phase 1 (schemas) and Phase 2 (proxy hardening) — unchanged.
- Phase 3 — also adds the new metrics aggregation routes and the new platform proxy `agent-actions` route.
- Phase 4 — verification advisory data feeds the `pr_governance_score` and `manager_governance_impact` widgets.
- Phase 5 — UI delivery is purely additive: register new widget types in `WIDGET_REGISTRY`, add catalog entries in `WIDGET_CATALOG`, optionally extend templates. No structural UI work.

### 9.10 What Will Not Change In The UI

- No new nav entry.
- No new top-level page.
- No change to AppShell, ViewTabBar, MetricsDashboardGrid layout, or the Period/Auto-refresh controls.
- No change to existing widgets.
- No change to existing API base paths the dashboard already uses.
- No change to existing skeleton / empty / error components.

### 9.11 v1.5 Minimum Useful UI Scope

If we want a quick first user-visible drop after the v1 backend lands:

1. Add `compliance_coverage` and `audit_attestation` widgets only, in the existing `engineering` template, behind `BRAIN_COMPLIANCE`.
2. Add `provenance_pr_receipt` widget, surfaced from the existing change / PR detail entry points already linked from the dashboard.
3. Defer `manager_governance_impact`, `developer_oversight`, NL ask, and `pr_governance_score` to v1.6 once verification and metrics aggregation routes land.

This hits the team's "show me where compliance lives in our product today" requirement with the smallest possible UI footprint and zero structural change.
