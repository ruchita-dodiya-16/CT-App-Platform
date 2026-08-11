# Dashboard Sanity & E2E Validation Guide

Step-by-step validation guide covering: full E2E data pipeline, hook/MCP setup,
PR tracking, widget-data traceability, and post-deployment sanity checks.

---

## Contents

1. [E2E Data Pipeline — How Everything Connects](#1--e2e-data-pipeline)
2. [Setup: Hooks, MCP, Cursor Config](#2--setup-hooks-mcp-cursor-config)
3. [How AI Actions Become Metrics](#3--how-ai-actions-become-metrics)
4. [How PRs Are Tracked and Converted](#4--how-prs-are-tracked-and-converted)
5. [Widget Data Source Map](#5--widget-data-source-map)
6. [What Changes What — Impact Matrix](#6--what-changes-what--impact-matrix)
7. [E2E Test Scenarios (Step-by-Step)](#7--e2e-test-scenarios)
8. [Backend API Sanity Checks](#8--backend-api-sanity-checks)
9. [Dashboard Browser Checks](#9--dashboard-browser-checks)
10. [Known Non-Issues](#10--known-non-issues)
11. [Release Checklist](#11--release-checklist)

---

## 1 · E2E Data Pipeline

Understanding this pipeline is essential before testing. Every metric on the dashboard
originates from one of these three sources.

```
┌─────────────────────────────────────────────────────────────────────┐
│                         DATA SOURCES                                 │
│                                                                       │
│  A) IDE Hook (hook.js / Cursor extension)                             │
│     → Fires on every AI event: beforeFileEdit, afterAgentResponse,   │
│       beforeShellExecution, afterToolUse, PostToolUse, etc.           │
│                                                                       │
│  B) MCP Tool (report_agent_trace)                                     │
│     → Programmatic trace reporting from agent tasks                  │
│                                                                       │
│  C) VCS Webhooks (GitHub / Azure DevOps)                             │
│     → PR opened, merged, closed, deployed, reverted                  │
└──────────────────────┬──────────────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────────────┐
│      POST /v1/governance/policies/analyze  (HOT PATH ~2-5ms)        │
│                                                                       │
│  1. cost = model_pricing[model_id] × tokens                          │
│  2. feature_tag = extract(branch_name)  [regex, deterministic]       │
│  3. intent = classify(prompt, tool, file)  [deterministic, <2ms]     │
│  4. complexity = score(tokens, attachments)  [deterministic]         │
│  5. INSERT agent_traces (all columns)                                 │
│  6. UPSERT dev_sessions (counters++)                                  │
│  7. INSERT trace_relationships (context graph)                        │
│  ── db.commit() ── HTTP 200 returned here ──                         │
│  8. [async] Celery: LLM intent enrichment, session classification    │
└──────────────────────┬──────────────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────────────┐
│           Celery Beat — Periodic Tasks (every 6 hours)              │
│                                                                       │
│  • materialize_metrics_task()  → MetricsSnapshot rows (14 cats)     │
│  • run_waste_scan_task()       → WastePattern report                 │
│  • infer_outcomes_task()       → fills generation_outcome            │
│  • backfill_pr_lineage_task()  → builds pr_lineage chains            │
│  • cleanup_stale_sessions()    → closes abandoned sessions           │
└──────────────────────┬──────────────────────────────────────────────┘
                       │
                       ▼
┌─────────────────────────────────────────────────────────────────────┐
│           GET /v1/metrics/engineering  (per dashboard widget)       │
│                                                                       │
│  Reads: agent_traces, dev_sessions, code_attributions,              │
│         pr_analysis_runs, pr_lineage, metrics_snapshots             │
└─────────────────────────────────────────────────────────────────────┘
```

**Key insight:** Most metrics are computed live from `agent_traces` on every API call.
Only the 14 `MetricsSnapshot` categories use the cached Celery-materialized data.

---

## 2 · Setup: Hooks, MCP, Cursor Config

### 2.1 Cursor IDE Hook Setup

The hook fires automatically when the CognitivTrust VS Code / Cursor extension is installed.
It intercepts every agent lifecycle event and sends it to the platform.

**Install the extension:**

```bash
# Via VSIX (local build):
code --install-extension cognitivtrust-1.0.0.vsix

# Or install from the Cursor Extensions Marketplace:
# Search: "CognitivTrust"
```

**Configure the extension:**

In VS Code / Cursor settings (`Cmd+Shift+P` → "Open Settings (JSON)"):

```json
{
  "cognitivtrust.apiUrl": "https://localhost",
  "cognitivtrust.apiKey": "<YOUR_API_KEY_OR_JWT>",
  "cognitivtrust.orgId": 1,
  "cognitivtrust.enabled": true
}
```

Or set through the extension settings UI:
1. `Cmd+Shift+P` → "CognitivTrust: Configure"
2. Enter API URL: `https://localhost`
3. Enter API Key (from **Settings → API Keys** in the dashboard)

**What the hook captures per event:**

| Field | Description | Example |
|-------|-------------|---------|
| `event_type` | Hook lifecycle event | `beforeFileEdit`, `afterAgentResponse`, `PostToolUse` |
| `model_id` | AI model used | `claude-sonnet-4-5`, `gpt-4o` |
| `composer_mode` | Agent mode | `agent`, `ask`, `edit` |
| `branch_name` | Current git branch | `feat/user-auth` |
| `prompt_text` | User's prompt (hashed) | SHA-256 of prompt |
| `input_tokens` | Tokens sent | `1200` |
| `output_tokens` | Tokens received | `450` |
| `tool_calls_count` | Tools invoked | `3` |
| `file_path` | File being edited | `src/auth/login.ts` |
| `generation_outcome` | accepted / rejected | `accepted` |
| `is_background_agent` | Background agent run | `true` |
| `context_usage_pct` | Context window usage | `68.5` |
| `loop_count` | Agent iteration depth | `2` |

**Verify hook is working:**

```bash
# 1. Make a change in Cursor with an AI prompt
# 2. Check the trace arrived in DB:
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
  SELECT id, model_id, event_type, branch_name, estimated_cost_usd, created_at
  FROM agent_traces
  ORDER BY created_at DESC
  LIMIT 5;
"
```

### 2.2 MCP Setup

The MCP gateway is exposed through Cursor as a streamable HTTP server. The
current `report_agent_trace` tool records post-commit code attribution
(`conversation_id`, `commit_sha`, `files`) rather than the generic hot-path trace
payload accepted by `/governance/policies/analyze`.

**Enable MCP in `~/.cursor/mcp.json`:**

```json
{
  "mcpServers": {
    "cognitivtrust": {
      "type": "streamableHttp",
      "url": "https://localhost/mcp/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT>"
      }
    }
  }
}
```

**Use MCP in an agent task:**

```typescript
// In a Cursor agent task or automation:
await mcp.callTool('report_agent_trace', {
  conversation_id: 'conv-123',
  repo_name: 'org/repo',
  commit_sha: '0123456789abcdef0123456789abcdef01234567',
  pr_number: 123,
  files: [
    {
      file_path: 'src/payment.ts',
      start_line: 10,
      end_line: 42,
      contributor_type: 'ai',
      model_id: 'claude-sonnet-4-5'
    }
  ],
});
```

**What MCP attribution impacts:** MCP attribution rows appear in
`code_attributions` and power Code Durability / AI code survival metrics. Use the
governance analyze endpoint below for synthetic hot-path `agent_traces`.

**Verify MCP gateway is healthy:**

```bash
curl -sk "https://localhost/health/mcp" | python3 -m json.tool
```

### 2.3 PR Review / AI Review via IDE Hooks

When using AI to **review a PR** (e.g., asking Cursor to review diff changes):
1. The AI review prompt fires `afterAgentResponse` or `PostToolUse` events
2. The hook captures `branch_name` (typically the review branch or target PR branch)
3. `prompt_intent` is classified as `code_review` (async LLM enrichment)
4. These traces contribute to **Pre-PR** metrics if the branch has no PR yet,
   or **Post-PR** metrics if the PR is already open

---

## 3 · How AI Actions Become Metrics

This section maps every action a developer takes in the IDE to which tables and fields
are written, and which metrics update as a result.

### 3.1 Action → DB Table Map

| Developer Action | Hook Event | Table Written | Key Fields |
|-----------------|-----------|---------------|------------|
| Ask Cursor a question | `afterAgentResponse` | `agent_traces` | `input_tokens`, `output_tokens`, `prompt_intent=question` |
| Accept AI code suggestion | `PostToolUse` | `agent_traces` | `generation_outcome=accepted` |
| Reject AI code suggestion | `PostToolUse` | `agent_traces` | `generation_outcome=rejected` |
| AI edits a file | `beforeFileEdit` + `afterToolUse` | `agent_traces`, `trace_relationships` | `file_path`, `tool_calls_count` |
| Run shell command via AI | `beforeShellExecution` | `agent_traces` | `event_type=beforeShellExecution` |
| Start agent session | `afterAgentResponse` (first in session) | `dev_sessions` (INSERT) | `started_at`, `model_id`, `composer_mode` |
| Session ends (idle 30min) | — (Celery cleanup) | `dev_sessions` (UPDATE) | `ended_at`, `session_duration_ms`, `effectiveness_score` |
| Submit code for attribution | `POST /v1/metrics/agent-trace` or MCP `report_agent_trace` | `code_attributions` | `contributor_type=ai`, `survival_30d` |
| AI runs as background agent | `afterAgentResponse` | `agent_traces` | `is_background_agent=true` |
| PR opened on AI branch | VCS Webhook → `pr_analysis_runs` | `pr_analysis_runs` | `source_branch`, `created_at` |
| PR merged | VCS Webhook | `pr_analysis_runs` | `status=merged`, `updated_at` |
| Code deployed to production | Deployment Webhook | `pr_analysis_runs` | `deployed_at`, `deployment_environment` |
| PR reverted | Webhook / manual flag | `pr_analysis_runs` | `was_reverted=true`, `reverted_at` |

### 3.2 Async Enrichment (Celery — runs seconds to minutes later)

After every trace commit, two async tasks run:

| Task | What it does | Fields updated |
|------|-------------|----------------|
| `run_prompt_intent_enrichment` | LLM classifies the prompt into one of 12 intent categories | `agent_traces.prompt_intent`, `intent_confidence` |
| `run_session_enrichment` | LLM classifies session work type | `dev_sessions.work_category`, `effectiveness_score`, `dominant_intent` |

**Intent categories (12 total):**
`feature_dev`, `bug_fix`, `refactoring`, `code_review`, `testing`, `documentation`,
`architecture`, `devops`, `security`, `question`, `exploration`, `other`

---

## 4 · How PRs Are Tracked and Converted

### 4.1 PR Lifecycle Tracking Flow

```
Developer branches from main
        │
        ▼  (hook fires on every AI interaction on this branch)
agent_traces.branch_name = "feat/payment-flow"
        │
        ▼  PR opened on GitHub
VCS Webhook → POST /v1/webhooks/vcs
        │
        ▼
pr_analysis_runs INSERT {
    pr_number: 42,
    source_branch: "feat/payment-flow",
    status: "open",
    created_at: <now>
}
        │
        ▼  Lineage detection (immediate on PR open)
_try_build_pr_lineage() checks:
  Layer 1: Does any agent_trace.branch_name match this branch?
  Layer 2: Does PR title contain "fixes #N" / "closes #N"?
  Layer 3: Do changed files overlap ≥30% with another PR?
        │
        ▼  PR merged
VCS Webhook → pr_analysis_runs UPDATE { status: "merged", updated_at: <now> }
        │
        ▼  Code deployed
Deployment Webhook → pr_analysis_runs UPDATE {
    deployed_at: <now>,
    deployment_environment: "production"
}
        │
        ▼  If reverted later
Revert Webhook → pr_analysis_runs UPDATE { was_reverted: true, reverted_at: <now> }
```

### 4.2 AI Branch Detection

A PR is considered **AI-assisted** if `pr_analysis_runs.source_branch` matches any
`agent_traces.branch_name` in the same org. This is the single join that drives:

- `prs_ai_assisted` count
- `agent_contribution_pct` (AI Adoption Rate)
- AI vs Manual revert rate (Defect Rate)
- AI vs Manual review time comparison

### 4.3 pre_pr vs post_pr Labelling

```
Traces before PR opened on this branch → pr_phase = 'pre_pr'
Traces after PR opened on this branch  → pr_phase = 'post_pr'
```

The `pr_phase` field is backfilled by the Celery `backfill_pr_lineage_task` task.
Without an active VCS webhook, all traces have `pr_phase = NULL` and pre/post PR
widgets will show zero.

### 4.4 Raising a PR and Seeing It in Metrics (E2E)

```
Step 1: Work on branch "feat/my-feature" with Cursor AI
        → agent_traces inserted with branch_name="feat/my-feature"

Step 2: Open a PR on GitHub/ADO
        → VCS webhook fires → pr_analysis_runs row created
        → pre-PR traces labeled pr_phase='pre_pr' retroactively (async)

Step 3: Ask Cursor to review the PR diff / fix review comments
        → New agent_traces inserted (same branch or review branch)
        → These get pr_phase='post_pr' (async)

Step 4: PR merged
        → pr_analysis_runs.status = 'merged'
        → PR now counted in ai_prs if branch had agent_traces

Step 5: Code deployed
        → deployed_at populated → Lead Time metric activates

Step 6: Wait for next Celery cycle (or trigger manually)
        → materialize_metrics_task() runs
        → All 14 metric categories refresh
        → Dashboard widgets update on next page load
```

### 4.5 PR Lineage Chain — Fix PRs

When a bug is found and a fix PR is created:

```
Original PR: feat/payment-flow (pr #42)
               ↓ has a bug discovered post-merge
Fix PR:      fix/payment-null-check (pr #44)
```

The fix PR is linked to the original when any of these signals are present:

| Detection Layer | Signal | Confidence |
|----------------|--------|------------|
| IDE Traces | Both PRs share `feature_tag` or same `conversation_id` | 90% |
| PR Metadata | PR #44 title/body contains "fixes #42" | 75% |
| File Overlap | PR #44 modifies ≥30% of same files as PR #42 | 60% |

The lineage appears in `pr_lineage` table and surfaces in the **PR Lineage Chain** widget.

### 4.6 Manual Database Trigger (for testing without VCS webhooks)

```bash
# Simulate a PR being opened on an AI branch:
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
INSERT INTO pr_analysis_runs (
    project_id, pr_number, pr_url, pr_title, pr_author, repo_full_name,
    base_branch, source_branch, status, created_at, updated_at
)
VALUES (
    (SELECT id FROM projects WHERE org_id=1 LIMIT 1),
    999,
    'https://example.invalid/pr/999',
    'feat: Add payment flow',
    'sanity',
    'org/repo',
    'main',
    'feat/payment-flow',
    'merged',
    NOW() - INTERVAL '5 days',
    NOW() - INTERVAL '4 days'
);
"
# The branch name MUST match a branch_name in agent_traces for AI detection to work.
```

---

## 5 · Widget Data Source Map

This section shows exactly which database tables, fields, and API endpoints power
each widget. Use this to understand what test data to insert, and why a widget shows
zero even when you think data should be there.

### 5.1 Header KPI Tiles (AI Impact Banner)

| KPI Tile | Source | Calculation | Requires |
|----------|--------|-------------|---------|
| **AI Adoption Rate** | `pr_analysis_runs`, `agent_traces` | `ai_prs / total_prs × 100` | VCS integration + PRs merged |
| **Est. Time Saved** | `pr_analysis_runs`, `agent_traces` | `ai_prs × 0.25h` | VCS integration + PRs merged |
| **Code Durability** | `code_attributions` | `survival_30d=true / total_ai_attributions` | Attribution pipeline active |
| **Defect Rate** | `pr_analysis_runs` | `ai_reverted_prs / ai_prs` | VCS integration + `was_reverted=true` rows |
| **Total Spend** | `agent_traces` | `SUM(estimated_cost_usd)` | Any AI traces |
| **Lead Time** | `pr_analysis_runs` | `AVG(deployed_at - updated_at)` | VCS + deployment webhooks |
| **AI Traces** | `agent_traces` | `COUNT(*)` | Any AI traces (hook or MCP) |
| **Waste Efficiency** | `waste_patterns` | Latest waste scan score | Celery `run_waste_scan_task` |

### 5.2 All Widgets — Full Data Source Reference

---

#### Session Activity Widget
- **API:** `GET /v1/metrics/engineering`
- **Source fields:** `agent_traces.is_background_agent`, `agent_traces.event_type`
- **Shows:** Background agent count, total agent vs normal events
- **Updates when:** Any new `agent_traces` row inserted
- **Will NOT update when:** PR changes, code attribution changes, team changes

---

#### Task Usage Widget (Donut Chart)
- **API:** `GET /v1/metrics/engineering` → `task_usage`
- **Source fields:** `agent_traces.event_type` — grouped by event_type, COUNT
- **Shows:** Distribution of hook event types (beforeFileEdit, PostToolUse, etc.)
- **Updates when:** New traces with different `event_type` values arrive
- **Will NOT update when:** PR data changes, code survival changes, team config changes
- **Zero state:** Trace data exists but `event_type` is null

---

#### Spend Trend Widget (Area Chart)
- **API:** `GET /v1/metrics/spend-series?period_days=N&bucket=day`
- **Source fields:** `agent_traces.estimated_cost_usd`, `agent_traces.created_at`
- **Shows:** Daily cost spend over the selected period
- **Updates when:** New traces arrive with non-zero `estimated_cost_usd`
- **Will NOT update when:** PR events, code attributions, session enrichment
- **Zero state:** Model not in pricing table → cost = $0.00

---

#### Spend Breakdown Widget (Bar Chart)
- **API:** `GET /v1/metrics/engineering` → `spend`
- **Source fields:** `agent_traces.model_id`, `agent_traces.estimated_cost_usd`
- **Shows:** Cost breakdown by model name
- **Updates when:** New traces with different `model_id` values
- **Will NOT update when:** PR, team, attribution data

---

#### AI Adoption Scorecard Widget
- **API:** `GET /v1/metrics/engineering` → `impact`
- **Source fields:** `pr_analysis_runs.source_branch` joined to `agent_traces.branch_name`
- **Shows:** % of PRs that had AI activity on their source branch
- **Updates when:** New `pr_analysis_runs` rows merged AND matching `agent_traces` branch
- **Will NOT update when:** Traces added without a matching PR, attribution changes
- **Zero state (expected):** No VCS integration = 0% adoption, 0 PRs ai-assisted

---

#### Acceptance Rate Widget
- **API:** `GET /v1/metrics/engineering` → `acceptance`
- **Source fields:** `agent_traces.generation_outcome` (`accepted`, `rejected`, `completed`)
- **Shows:** % of AI completions that were accepted
- **Updates when:** Traces arrive with `generation_outcome` field set
- **Will NOT update when:** Traces with `generation_outcome = NULL` (async enrichment pending)
- **Tip:** Hook payloads may now send `generation_outcome` explicitly; otherwise
  deterministic inference and async enrichment fill gaps.

---

#### Developer Spotlight Widget
- **API:** `GET /v1/metrics/developers?period_days=N` (list); `GET /v1/metrics/developer/{user_id}` (detail)
- **Source fields:** `agent_traces.user_id`, `agent_traces.estimated_cost_usd`, `dev_sessions`
- **Shows:** Per-developer trace count, spend, sessions, acceptance rate, intent distribution
- **Updates when:** New `agent_traces` with a `user_id` value
- **Will NOT update when:** PR changes, code attribution, team config
- **Select from dropdown:** Calls `GET /v1/metrics/developers?search=` to populate the list

---

#### Team Summary Widget
- **API:** `GET /v1/metrics/teams` (list); `GET /v1/metrics/team/{team_id}` (detail)
- **Source fields:** `agent_traces.user_id` joined to org group membership
- **Shows:** Per-team aggregate: traces, spend, acceptance rate, top models
- **Updates when:** New traces from users who belong to an org group
- **Will NOT update when:** No org groups configured (Settings → Members → Groups)
- **Zero state:** "No teams configured" — this is expected without group setup

---

#### Impact Insights Widget (Pie Chart)
- **API:** `GET /v1/metrics/engineering` → `impact`
- **Source fields:** `pr_analysis_runs` (ai vs manual PRs), quality delta
- **Shows:** Breakdown of AI-assisted vs manual PRs; revert rate comparison
- **Updates when:** New merged PRs with/without AI branches
- **Will NOT update when:** Traces without matching PRs, code attribution changes

---

#### Waste Report Widget
- **API:** `GET /v1/metrics/waste-report?period_days=N`
- **Source fields:** `agent_traces` — analysed by waste detection patterns
- **Shows:** Top waste anti-patterns (model overkill, excessive retries, etc.)
- **Updates when:** Celery `run_waste_scan_task` runs (every 6h) with new trace data
- **Will NOT update when:** PR data, code attribution, team config
- **Waste patterns detected:**
  - `model_overkill`: expensive model for simple prompts
  - `excessive_retries`: retry_count > 3 on same file/context
  - `abandoned_sessions`: session started, no output produced
  - `context_overflow`: context_usage_pct > 85% regularly
  - `low_acceptance`: acceptance_rate < 20% over period
  - `idle_background_agents`: background agents with 0 output

---

#### Waste Pattern Card Widget
- **API:** Same as Waste Report
- **Shows:** Single top waste pattern with cost impact and recommendation
- **Updates:** Same as Waste Report (Celery cycle)

---

#### Feature Velocity Widget
- **API:** `GET /v1/metrics/engineering` → `feature_velocity`
- **Source fields:** `agent_traces.feature_tag` — grouped by tag, counted traces and spend
- **Shows:** Features by trace count, cost, and delivery duration
- **Updates when:** New traces arrive AND have `feature_tag` extracted (branch name-based)
- **Will NOT update when:** Traces on branches with no parseable feature tag
- **Feature tag extraction rule:** branch `feat/user-auth-2` → tag `user-auth-2`; branch `fix/JIRA-123` → tag `JIRA-123`

---

#### Cost Per Feature Widget
- **API:** `GET /v1/metrics/engineering` → `cost_per_feature`
- **Source fields:** `agent_traces.feature_tag`, `agent_traces.estimated_cost_usd`, `pr_lineage.lineage_type`
- **Shows:** Per-feature split: dev cost (original work) vs fix cost (fix PRs)
- **Updates when:** New traces with feature tags + Celery builds pr_lineage rows
- **Fix cost appears when:** A `pr_lineage` row with `lineage_type='fix'` links a fix PR to the feature

---

#### Lead Time Widget (DORA)
- **API:** `GET /v1/metrics/lead-time`
- **Source fields:** `pr_analysis_runs.updated_at` (merge time), `pr_analysis_runs.deployed_at`
- **Shows:** Average hours from PR merge to production deployment
- **Updates when:** Deployment webhook fires and `deployed_at` is populated
- **Will NOT update when:** No deployment webhooks → `deployed_at = NULL` → shows `0h`

---

#### Review Time Widget
- **API:** `GET /v1/metrics/engineering` → `review_time`
- **Source fields:** `pr_analysis_runs.created_at` → `updated_at` duration, split by AI/manual branch
- **Shows:** Average review hours: AI-assisted PRs vs manual PRs
- **Updates when:** New merged PRs (both AI and manual)
- **Will NOT update when:** No VCS integration

---

#### Defect Rate Widget
- **API:** `GET /v1/metrics/engineering` → `defect_rate`
- **Source fields:** `pr_analysis_runs.was_reverted`, split by AI/manual branch
- **Shows:** Revert rate for AI-assisted vs manually-written PRs
- **Updates when:** `was_reverted=true` set on a merged PR (revert webhook or manual)
- **Will NOT update when:** No reverts recorded, no VCS integration

---

#### PR Lifecycle Compare Widget (Bar Chart)
- **API:** `GET /v1/metrics/pre-pr` + `GET /v1/metrics/post-pr`
- **Source fields:** `agent_traces.pr_phase` (pre_pr / post_pr)
- **Shows:** Pre-PR vs Post-PR trace count, spend, session count
- **Updates when:** `pr_phase` is backfilled on existing traces by Celery task
- **Will NOT update when:** No VCS webhook → `pr_phase` stays NULL

---

#### PR Lineage Chain Widget
- **API:** `GET /v1/metrics/pr-lineage/recent` (list), `GET /v1/metrics/pr-lineage/{pr_number}` (detail)
- **Source tables:** `pr_analysis_runs`, `pr_lineage`
- **Shows:** Recent PR list (PR card with status/author/branch/AI signal), lineage chain detail
- **Updates when:** New `pr_analysis_runs` rows created by VCS webhook
- **Fix chain shows when:** `pr_lineage` rows link a child PR to a parent PR

---

## 6 · What Changes What — Impact Matrix

Use this table to understand which action will (✅) or will not (❌) update each widget.

| Action | Session Activity | Task Usage | Spend Trend | Spend Breakdown | Acceptance Rate | Developer Spotlight | Feature Velocity | Cost Per Feature | AI Adoption | Impact Insights | Defect Rate | Review Time | Lead Time | Pre/Post PR | PR Lineage |
|--------|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| IDE hook fires (any event) | ✅ | ✅ | ✅ | ✅ | ✅* | ✅ | ✅** | ✅** | ❌ | ❌ | ❌ | ❌ | ❌ | ❌*** | ❌ |
| MCP `report_agent_trace` | ❌ | ❌ | ❌ | ❌ | ✅**** | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| PR opened (VCS webhook) | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |
| PR merged (VCS webhook) | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ |
| PR deployed (deploy webhook) | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ |
| PR reverted (webhook/manual) | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Code attribution submitted | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| `survival_30d=true` set | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Celery waste scan runs | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Org group (team) added | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Period selector changes | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |

> \* Acceptance rate requires `generation_outcome` field to be non-null. Hook sends this only for
> `PostToolUse` and `afterAgentResponse` events. Async `infer_outcomes_task` fills gaps.
>
> \*\* Feature Velocity and Cost Per Feature require `feature_tag` to be extracted from `branch_name`.
> Traces on branches with no parseable tag (e.g., `main`, `dev`) won't contribute.
>
> \*\*\* `pr_phase` labelling (pre_pr / post_pr) requires the Celery backfill task to run after
> the VCS webhook creates the `pr_analysis_runs` row.
>
> \*\*\*\* MCP `report_agent_trace` currently writes code attribution rows. It
> affects acceptance/code survival data through `code_attributions`, not live
> `agent_traces`.

**Waste Report / Waste Pattern Card — special case:**
- Only updates when Celery `run_waste_scan_task` runs (every 6h by default)
- Adding more traces doesn't immediately change the waste widget
- To force a re-scan during testing: `python -c "from services.metrics.waste_detection import run_waste_scan; ..."`

---

## 7 · E2E Test Scenarios

When a scenario mutates rows and immediately reads `/metrics/engineering`, use
`no_cache=true` as shown below. Without the cache bypass, the dashboard API may
return a still-valid cached response from before the synthetic mutation.

### Scenario A: First Trace — Verify Basic Pipeline

**Goal:** Confirm a single IDE hook event flows end-to-end to the dashboard.

```bash
# Step 1: Insert a synthetic trace (simulates hook.js firing)
TOKEN="<YOUR_JWT>"

curl -sk -X POST "https://localhost/api/v1/governance/policies/analyze" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "event_type": "afterAgentResponse",
    "model_id": "claude-sonnet-4-5",
    "branch_name": "feat/e2e-test-branch",
    "composer_mode": "agent",
    "input_tokens": 500,
    "output_tokens": 200,
    "generation_outcome": "accepted",
    "tool_calls_count": 2,
    "file_path": "src/test/e2e.ts",
    "is_background_agent": false
  }' | python3 -m json.tool

# Step 2: Verify trace in DB
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
  SELECT id, model_id, event_type, branch_name, estimated_cost_usd,
         generation_outcome, feature_tag, created_at
  FROM agent_traces
  WHERE branch_name = 'feat/e2e-test-branch'
  ORDER BY created_at DESC
  LIMIT 1;
"

# Step 3: Verify metric API reflects it
curl -sk "https://localhost/api/v1/metrics/engineering?period_days=1&no_cache=true" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print('Total traces:', d['impact']['total_traces'])
print('Spend today:', d['spend']['total_cost_usd'])
print('Task events:', d['task_usage']['total_events'])
"
```

**Expected:** `total_traces` increases by 1, `spend_today` increases by the model cost,
`task_events` increases by 1 under `afterAgentResponse`.

**Dashboard check:** Open `/app/dashboard` → Session Activity widget count increases.
Spend Trend widget shows a data point for today.

---

### Scenario B: Feature Branch Traces → Feature Velocity

**Goal:** Verify feature_tag extraction and Feature Velocity widget.

```bash
# Insert traces on a named feature branch
for i in 1 2 3; do
  curl -sk -X POST "https://localhost/api/v1/governance/policies/analyze" \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    -d "{
      \"event_type\": \"afterAgentResponse\",
      \"model_id\": \"claude-sonnet-4-5\",
      \"branch_name\": \"feat/user-authentication\",
      \"input_tokens\": 400,
      \"output_tokens\": 150
    }" > /dev/null
done

# Check feature_tag extracted
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
  SELECT feature_tag, COUNT(*), SUM(estimated_cost_usd)
  FROM agent_traces
  WHERE branch_name='feat/user-authentication'
  GROUP BY feature_tag;
"
# Expected: feature_tag = 'user-authentication', count=3

# Check Feature Velocity endpoint
curl -sk "https://localhost/api/v1/metrics/engineering?period_days=7&no_cache=true" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
feats = d.get('feature_velocity', {}).get('features', [])
for f in feats[:5]:
    print(f['feature_tag'], '- traces:', f['trace_count'], '- cost: \$' + str(f['total_cost_usd']))
"
```

**Dashboard check:** Feature Velocity widget should list `user-authentication` as an active feature.
Cost Per Feature widget should show a bar for it.

**Will NOT show in:**
- AI Adoption Rate (no PR merged yet)
- Lead Time (no deployment)
- Pre/Post PR (no VCS webhook)

---

### Scenario C: PR Open + Merge → AI Adoption

**Goal:** Verify PR tracking and AI Adoption metric.

```bash
# Step 1: Ensure traces exist on the branch
curl -sk -X POST "https://localhost/api/v1/governance/policies/analyze" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "event_type": "afterAgentResponse",
    "model_id": "gpt-4o",
    "branch_name": "feat/checkout-flow",
    "input_tokens": 1000,
    "output_tokens": 400
  }' > /dev/null

# Step 2: Simulate PR opened via webhook (or insert directly)
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
  INSERT INTO pr_analysis_runs (
      project_id, pr_number, pr_url, pr_title, pr_author, repo_full_name,
      base_branch, source_branch, status, created_at, updated_at
  ) VALUES (
      (SELECT id FROM projects WHERE org_id=1 LIMIT 1),
      101,
      'https://example.invalid/pr/101',
      'feat: Add checkout flow',
      'sanity',
      'org/repo',
      'main',
      'feat/checkout-flow',
      'merged',
      NOW() - INTERVAL '2 hours',
      NOW() - INTERVAL '1 hour'
  ) ON CONFLICT DO NOTHING;
"

# Step 3: Check AI adoption
curl -sk "https://localhost/api/v1/metrics/engineering?period_days=7&no_cache=true" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
i = d['impact']
print('prs_ai_assisted:', i['prs_ai_assisted'])
print('prs_manual:', i['prs_manual'])
print('agent_contribution_pct:', i['agent_contribution_pct'], '%')
print('estimated_hours_saved:', i['estimated_hours_saved'], 'h')
"
```

**Dashboard check:**
- AI Adoption Rate header card % increases
- Impact Insights pie chart shows AI-assisted PR slice
- AI Adoption Scorecard widget updates

---

### Scenario D: PR Revert → Defect Rate

```bash
# Mark the PR as reverted
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
  UPDATE pr_analysis_runs
  SET was_reverted=true, reverted_at=NOW()
  WHERE pr_number=101
    AND project_id IN (SELECT id FROM projects WHERE org_id=1);
"

# Check defect rate
curl -sk "https://localhost/api/v1/metrics/engineering?period_days=7&no_cache=true" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
dr = d.get('defect_rate', {})
for origin, stats in dr.items():
    print(origin, '→ revert_rate:', stats['defect_rate'], '| reverted:', stats['reverted_prs'])
"
```

**Dashboard check:** Defect Rate widget shows revert rate for AI-assisted PRs.
Impact Insights widget `quality_delta` field updates.

---

### Scenario E: PR Deployment → Lead Time

```bash
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
  UPDATE pr_analysis_runs
  SET deployed_at=NOW(), deployment_environment='production'
  WHERE pr_number=101
    AND project_id IN (SELECT id FROM projects WHERE org_id=1);
"

curl -sk "https://localhost/api/v1/metrics/lead-time?period_days=7" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -m json.tool
```

**Dashboard check:** Lead Time widget shows a non-zero avg lead time.

---

### Scenario F: PR Lineage Chain — Fix PR Linking

```bash
# Step 1: Fix PR traces on a fix branch
curl -sk -X POST "https://localhost/api/v1/governance/policies/analyze" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "event_type": "afterAgentResponse",
    "model_id": "claude-sonnet-4-5",
    "branch_name": "fix/checkout-null-check",
    "input_tokens": 300,
    "output_tokens": 120
  }' > /dev/null

# Step 2: Insert fix PR with title referencing original
docker exec -i postgres psql -U ct_user -d cognitivtrust -c "
  INSERT INTO pr_analysis_runs (
      project_id, pr_number, pr_url, pr_title, pr_author, repo_full_name,
      base_branch, source_branch, status, created_at, updated_at
  ) VALUES (
      (SELECT id FROM projects WHERE org_id=1 LIMIT 1),
      102,
      'https://example.invalid/pr/102',
      'fix: checkout null check - fixes #101',
      'sanity',
      'org/repo',
      'main',
      'fix/checkout-null-check',
      'merged',
      NOW() - INTERVAL '30 minutes',
      NOW()
  );
"

# Step 3: Build lineage manually (normally done by Celery)
docker exec backend python3 -c "
from database.db import SessionLocal
from database.models.pr_analysis_models import PRAnalysisRun
from database.models.project_models import Project
from services.metrics.pr_lineage_service import build_lineage
db = SessionLocal()
pr = (
    db.query(PRAnalysisRun)
    .join(Project, PRAnalysisRun.project_id == Project.id)
    .filter(Project.org_id == 1, PRAnalysisRun.pr_number == 102)
    .first()
)
build_lineage(db, 1, pr.id, pr.pr_title or '', '', pr.source_branch or '', [], [])
db.commit()
db.close()
print('Done')
"

# Step 4: Verify lineage
curl -sk "https://localhost/api/v1/metrics/pr-lineage/101" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print('Descendants:', len(d.get('descendants', [])))
for link in d.get('descendants', []):
    print(' ', link['lineage_type'], '| PR #', link.get('child_pr_number'), '| confidence:', link['confidence'])
"
```

**Dashboard check:** PR Lineage Chain widget lists PR #101 → click it → shows PR #102 as a `fix` descendant.

---

### Scenario G: Acceptance Rate — Hook Outcomes

```bash
# Insert traces with different outcomes
for outcome in accepted accepted accepted rejected; do
  curl -sk -X POST "https://localhost/api/v1/governance/policies/analyze" \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    -d "{
      \"event_type\": \"PostToolUse\",
      \"model_id\": \"claude-sonnet-4-5\",
      \"branch_name\": \"feat/acceptance-test\",
      \"generation_outcome\": \"$outcome\",
      \"input_tokens\": 200,
      \"output_tokens\": 80
    }" > /dev/null
done

# Check acceptance rate
curl -sk "https://localhost/api/v1/metrics/engineering?period_days=1&no_cache=true" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
ar = d.get('acceptance', {})
print('IDE acceptance rate:', ar.get('ide_acceptance_rate'))
print('Outcomes:', ar.get('outcome_distribution'))
"
```

**Dashboard check:** Acceptance Rate widget updates. Expected: 75% acceptance (3/4).

---

### Scenario H: Waste Detection

```bash
# Insert traces that trigger "model_overkill" waste pattern
# (using claude-opus on simple 1-line prompts)
for i in $(seq 1 10); do
  curl -sk -X POST "https://localhost/api/v1/governance/policies/analyze" \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    -d '{
      "event_type": "afterAgentResponse",
      "model_id": "claude-opus-4",
      "branch_name": "feat/waste-test",
      "input_tokens": 50,
      "output_tokens": 20,
      "prompt_complexity": "simple"
    }' > /dev/null
done

# Force waste scan (don't wait for Celery)
curl -sk "https://localhost/api/v1/metrics/waste-report?period_days=7" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
for w in d.get('patterns', []):
    print(w['pattern'], '|', w['severity'], '| cost impact: \$' + str(w.get('cost_impact_usd', 0)))
"
```

**Dashboard check:** Waste Pattern Card shows `model_overkill` with the cost of using Opus for simple tasks.

---

## 8 · Backend API Sanity Checks

### Prerequisites

```bash
TOKEN="<JWT from /app/login DevTools>"

# 8a. Server is up
curl -sk https://localhost/api/health | python3 -m json.tool

# 8b. Authentication works
curl -sk https://localhost/api/v1/auth/me \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# 8c. Org role resolves
curl -sk https://localhost/api/v1/auth/me \
  -H "Authorization: Bearer $TOKEN" | python3 -c "
import json, sys; d=json.load(sys.stdin)
print('org_role:', d.get('org_role') or d.get('currentOrgRole'))
"
```

### Dashboard Views

```bash
# Should return 4 org views: Engineering, Management, Security, Executive
curl -sk "https://localhost/api/v1/metrics/dashboard/views" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print('Org views:', [v['label'] for v in d.get('org_views', [])])
print('Personal views:', len(d.get('personal_views', [])))
"
# ✅ Pass: 4 org views
# ❌ Fail: empty → run seed_default_views or check rbac.py
```

### Template Layout

```bash
VIEW_KEY=$(
  curl -sk "https://localhost/api/v1/metrics/dashboard/views" \
    -H "Authorization: Bearer $TOKEN" \
    -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
views = d.get('org_views', []) + d.get('personal_views', [])
print(views[0]['dashboard_key'])
"
)

curl -sk "https://localhost/api/v1/metrics/dashboard/preferences?dashboard_key=${VIEW_KEY}" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print('source:', d.get('source'))
print('widget count:', len(d.get('widgets_json', [])))
print('group count:', len(d.get('groups_json', [])))
"
# ✅ Pass: source='template', widget count ≥ 8
```

### Engineering Metrics — Current Categories

```bash
curl -sk "https://localhost/api/v1/metrics/engineering?period_days=30&no_cache=true" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
keys = ['impact', 'workflow', 'spend', 'task_usage', 'acceptance',
        'review_time', 'defect_rate', 'code_turnover', 'feature_velocity',
        'lead_time', 'cost_per_feature', 'pre_pr', 'post_pr']
for k in keys:
    present = k in d
    print(('✅' if present else '❌'), k)
"
```

### Developer & Team APIs

```bash
curl -sk "https://localhost/api/v1/metrics/developers?period_days=30" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
for dev in d.get('developers', []):
    print(dev['name'], '| traces:', dev['trace_count'], '| \$' + str(round(dev['total_spend_usd'],2)))
"

curl -sk "https://localhost/api/v1/metrics/teams?period_days=30" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -m json.tool
```

### PR Lineage

```bash
curl -sk "https://localhost/api/v1/metrics/pr-lineage/recent?limit=10" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
for pr in d.get('prs', [])[:5]:
    print('#' + str(pr['pr_number']), '|', pr.get('status','?'), '|', pr.get('title','')[:40])
"
```

### Spend Series

```bash
curl -sk "https://localhost/api/v1/metrics/spend-series?period_days=30&bucket=day" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print('buckets:', len(d.get('buckets', [])))
print('total:', '\$' + str(d.get('total_cost_usd', 0)))
"
```

### Widget Catalog

```bash
curl -sk "https://localhost/api/v1/metrics/dashboard/widget-catalog" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Org-ID: 1" | python3 -c "
import json, sys
d = json.load(sys.stdin)
print('Total widgets:', len(d.get('widgets', [])))
by_cat = {}
for w in d.get('widgets', []):
    by_cat.setdefault(w['category'], []).append(w['type'])
for cat, widgets in sorted(by_cat.items()):
    print(cat + ':', ', '.join(widgets))
"
# ✅ Pass: 22 widgets across 8 categories
```

---

## 9 · Dashboard Browser Checks

### Period Selector
1. Click **7d / 30d / 90d** — Network tab should show `period_days=7/30/90` param on all `/metrics/` calls
2. Widgets re-render within 2s

### AI Impact Banner
1. Confirm 2–4 KPI tiles visible (depends on header card customization)
2. Click **Customize** (in edit mode toolbar → "Header Cards") — dialog opens
3. Select up to 4 cards, click Apply — tiles update
4. Hard-refresh — custom selection persists (stored in `localStorage`)

### Customize Workflow
1. Click **Customize** button above the grid → Edit mode toolbar appears
2. Toolbar shows: Add Widget | Add Group | Auto-arrange | Header Cards | Discard | Done
3. Click **Header Cards** → opens the KPI tile selection dialog (same dialog as above)
4. Click **+ Add Widget** → Widget Catalog drawer opens
5. Add a widget → drag to reorder → click **Done** → layout saved

### Developer Spotlight
1. Leaderboard shows all developers sorted by trace count
2. Click a developer row OR search using "Find developer…" → detail view
3. Detail view shows Traces / Spend / Sessions / Acceptance / Top intents
4. Back arrow (←) → returns to leaderboard
5. "Switch developer…" dropdown → navigate directly to different developer

### Team Summary
1. Click **Entire Organisation** → org-wide stats
2. Back arrow → returns to team list
3. "Find team…" dropdown → navigate to specific team (requires org groups in Settings)

### PR Lineage Chain
1. Each PR card shows: status badge, author, repo, AI trace count (if any), relative timestamp
2. Click a PR → lineage chain view
3. Fix/Enhancement badges shown with confidence %
4. "← All PRs" back button returns to list

### View Tabs
1. All 4 default tabs: Engineering | Management | Security | Executive
2. Admin/Owner can click **⋯** on any view → Delete is available (including defaults)
3. Click **+ New view** → dialog with name, scope, template
4. Created view appears as new tab

### Auto-Refresh
1. Select 15s from ⟳ dropdown → spinner + data reloads every 15s (watch Network tab)
2. Select Off → stops

---

## 10 · Known Non-Issues

| Symptom | Why it's expected | How to fix |
|---------|------------------|------------|
| AI Adoption = 0% | No VCS integration → `prs_ai_assisted = 0` | Connect GitHub in Settings → Integrations |
| Lead Time = 0h | No deployment webhooks → `deployed_at = NULL` | Configure deployment webhook endpoint |
| Pre-PR / Post-PR = 0 | `pr_phase` not backfilled without VCS | VCS integration + let Celery run |
| Code Durability = 0% | Attribution pipeline not active or `survival_30d` not set | Run attribution endpoint or use seed script |
| Defect Rate = 0 | No reverted PRs recorded | Set `was_reverted=true` on a PR manually (Scenario D above) |
| "No teams available" in team picker | No org groups configured | Settings → Members → Groups → Create group |
| Waste widgets unchanged after adding traces | Waste scan only runs every 6h | Trigger manually or wait for next Celery cycle |
| Feature Velocity shows 0 features | Branches have no parseable feature tag | Use branch naming: `feat/X`, `feature/X`, `fix/X`, `chore/X` |
| PR status = "failed" | Analysis job ran but VCS data unavailable | Expected; will self-heal when VCS integrated |
| Acceptance Rate = 100% | All traces have `generation_outcome = NULL` → treated as accepted | Wait for `infer_outcomes_task` or send `generation_outcome` explicitly from hook |
| Cost $0.00 | Model not in pricing table, or cost=0 stored | Check `model_pricing.py` → add model entry |
| Intent distribution empty | Async LLM enrichment hasn't run yet | Wait 30–60s after trace insert; or check Celery worker |

---

## 11 · Release Checklist

Copy into your release checklist:

**Infrastructure:**
- [ ] `GET /api/health` returns 200
- [ ] `GET /api/v1/auth/me` returns org_role (not null)
- [ ] `agent_traces` table has data for the current period

**Dashboard Views:**
- [ ] `GET /v1/metrics/dashboard/views` returns 4 org views
- [ ] All 4 tabs visible: Engineering / Management / Security / Executive
- [ ] Each tab loads template layout on first visit (source='template')
- [ ] Period selector (7d / 30d / 90d) changes `period_days` parameter

**Core Widgets:**
- [ ] Session Activity widget shows background agent count
- [ ] Task Usage donut chart shows event type distribution
- [ ] Spend Trend shows daily cost chart (or flat line if no model cost)
- [ ] Developer Spotlight leaderboard loads with trace counts
- [ ] Team Summary shows "Entire Organisation" row
- [ ] Feature Velocity lists features with trace counts
- [ ] Waste Pattern Card shows top waste pattern (or empty state)

**PR Widgets (require VCS integration):**
- [ ] AI Adoption Rate > 0% (or documented as 0 without VCS)
- [ ] PR Lineage Chain shows recent PRs with status badges
- [ ] Fix chain shows for a PR that has a `pr_lineage` row

**Customization:**
- [ ] Customize button enters edit mode → toolbar appears
- [ ] "Header Cards" in toolbar opens KPI customization dialog
- [ ] Max 4 cards selectable; can reduce to 0
- [ ] Widget Catalog opens with 22 widgets in 8 categories

**Regression:**
- [ ] All backend unit tests pass: `cd backend && python -m pytest tests/ -q`
- [ ] All frontend unit tests pass: `cd frontend && npm run test -- --run`
- [ ] Frontend build succeeds: `cd frontend && npm run build`
- [ ] No ESLint errors: `cd frontend && npx eslint src/components/metrics/ src/hooks/ src/contexts/`
