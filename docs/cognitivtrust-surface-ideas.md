# CognitivTrust — AI Trust Infrastructure: Surface Ideas & Signal Framework

> **Core narrative:** CognitivTrust is the AI Trust Infrastructure that lets organizations ship with confidence using AI. It validates AI output across five trust pillars — Security, Reliability, Dependency Trust, Test Confidence, and AI Trust Level — and produces a **Ship Score** (0–100) at every surface where developers and teams make release decisions.

> Reference distilled from four canvases: **CT Surface Ideas · CT Competitive Flows · CT 5 Per Workflow · CT App Signal**

---

## Key Concepts & Vocabulary

| Term | Definition |
|---|---|
| **Ship Score** | Composite 0–100 score: Security + Reliability + Dep. Trust + Test Confidence + AI Trust Level |
| **AI Trust Level** | High / Monitored / Review — how reliable was the AI output in this session |
| **Reliability Δ** | Net change in production reliability vs. previous commit (+3 means 3 improvements) |
| **Dep. Trust** | All packages verified: org-approved, no CVEs, provenance confirmed, production-safe |
| **Release Readiness** | Whether a PR / session output is cleared to ship to production |
| **AI-Introduced Blocker** | A release-blocking issue originated from AI-generated code — CT traces the exact prompt |
| **Session Lineage** | The auditable trail from developer prompt → AI action → CT verdict → shipped code |

---

## Table of Contents

1. [IDE / Post-Prompt Surface Ideas](#1-ide--post-prompt-surface-ideas)
2. [GitHub / Azure DevOps PR Surface Ideas](#2-github--azure-devops-pr-surface-ideas)
3. [Slack Surface Ideas](#3-slack-surface-ideas)
4. [Linear & Jira Surface Ideas](#4-linear--jira-surface-ideas)
5. [Web Dashboard Surface Ideas](#5-web-dashboard-surface-ideas)
6. [Competitive Landscape](#6-competitive-landscape)
7. [CT Differentiation & Gaps](#7-ct-differentiation--gaps)
8. [New Ideas by Workflow (Competitive-Inspired)](#8-new-ideas-by-workflow-competitive-inspired)
9. [Top 5 Strategic Flows](#9-top-5-strategic-flows)
10. [Feasibility Matrix — All 30 Options](#10-feasibility-matrix--all-30-options)
11. [Microsoft Teams Options](#11-microsoft-teams-options)
12. [Notion & Confluence Options](#12-notion--confluence-options)
13. [CT Installable App Design](#13-ct-installable-app-design)
14. [Per-prompt Session Highlight Options](#14-per-prompt-session-highlight-options)
15. [Admin Fleet Console](#15-admin-fleet-console)
16. [Signal Intelligence Framework (Slack/Teams)](#16-signal-intelligence-framework-slackteams)
17. [Smart Routing Rules Per CT Feature](#17-smart-routing-rules-per-ct-feature)

---

## 1. IDE / Post-Prompt Surface Ideas

### ✦ Recommended Option: CT Inline Intelligence (3-Layer)

CT makes every AI-assisted coding session **ship-ready**. It surfaces information at **three distinct moments** — no persistent bottom bar, no separate panel. Everything appears inline inside the conversation thread where the developer is already reading. The goal is not to report security findings — it's to tell the developer whether their AI output is production-safe and trustworthy to ship.

**Effort:** Low · **Vendors:** Cursor, Claude Code · **Mechanism:** `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop` hooks → `blockContent` injection

---

#### Layer 1 — Per-stage micro-checkpoint (after each MCP tool call)

As Claude works through a prompt (file writes, shell commands, MCP calls), a compact one-line CT stage confirmation appears **immediately after each tool call** — before Claude's next action. Silent when clean; amber/red when a concern is detected.

```
CT · shell       · npm install express-jwt@8.4.1  ·  ✓ SCA clean  ·  Package approved
CT · file_write  · src/middleware/auth.ts          ·  ✓ No violations  ·  RS256 · issuer check
CT · file_write  · src/routes/api.ts              ·  ✓ No violations  ·  Middleware applied to 4 routes
CT · file_write  · src/middleware/auth.ts          ·  ⚠ AUTH-003 warn  ·  HS256 fallback detected
```

**Hook mechanism:** `PostToolUse` hook fires after each tool call. CT evaluates the tool payload (file content, shell command, MCP call) and injects a one-line `blockContent` verdict. Allows continue silently; warns produce the amber line above.

---

#### Layer 2 — Post-response Output Summary (after full Claude response)

When Claude finishes the full response, the `Stop` hook fires. CT injects a **compact output summary card** directly below the last AI message — a receipt for what CT checked across all stages of that prompt.

**Summary card content:**
- Verdict (Allow / Warn / Block) + prompt number
- Grid: Tool Stages · Clean · Warns · Blocks
- Intent classification + threat model areas touched
- Actions taken (packages installed, files changed)
- Outstanding warnings with one-click fix buttons

```
CT  ·  Prompt #12 Output Summary                             [1 warn]
┌──────────────────────────────────────────────────────┐
│  Allow   │  4 stages  │  3 clean  │  1 warn           │
├──────────────────────────────────────────────────────┤
│ Intent:  Security Feature — JWT RS256 middleware      │
│ Actions: npm install (SCA clean) · 3 file writes      │
│ ⚠ AUTH-003: HS256 fallback in auth.ts — consider     │
│   removing or restricting to legacy feature flag      │
├──────────────────────────────────────────────────────┤
│ [Apply RS256-only fix]  [View AUTH-003]  [View trace] │
└──────────────────────────────────────────────────────┘
```

---

#### Layer 3 — End-of-Session Summary Card

When the developer closes the session or types `/ct summary`, CT injects a **rich session summary card** at the end of the conversation thread. This is the only moment CT asks for the developer's full attention.

**Summary card content:**

| Section | Details |
|---|---|
| Session Health | Effectiveness score · Prompts · AI attribution % · AI cost |
| Security & Governance | Allow / Warn / Block counts · Threat model delta |
| Files Changed | Per-file verdict (Clean / Review) + description of change |
| Before You Open a PR | Checklist: what's done, what's still outstanding |
| CT Insight | 2-sentence synthesis: what was secured, what to fix, how the session ranks |
| Footer Actions | Open PR Draft · View Full Trace · View Audit Log |

**Example pre-PR checklist:**
- ✅ Package provenance verified — express-jwt@8.4.1 SCA clean
- ✅ RS256 + issuer validation — implemented correctly per AUTH-001
- ⚠️ AUTH-003 outstanding — HS256 fallback in auth.ts:42 · Remove before PR
- ✅ No secrets in source — all credentials via `process.env`
- ✅ Tests present — 8 unit tests covering happy path + token expiry

---

#### Why no bottom status bar?

The status bar is always-visible overhead with no action required. The 3-layer approach removes that ambient noise and instead surfaces information **only when the developer needs it** — at the moment of each tool stage, at the end of each prompt, and at the end of each session. CT stays invisible when everything is clean and speaks clearly when something needs attention.

---

### Option 2 (alternative): Code Trust Badges / CodeLens Annotations

AI-generated code blocks get a **small CT badge** above flagged lines (CodeLens) showing whether CT has validated or flagged that snippet's security posture.

| Badge | Meaning |
|---|---|
| `CT: Validated` | Green pill — clean |
| `CT: Review — weak algorithm` | Amber pill — clickable, expands inline explanation + one-click fix |

**Effort:** Medium · **Vendors:** Cursor, VS Code · **Mechanism:** `vscode.languages.registerCodeLensProvider()` + `afterFileEdit` hook

### Option 3 (alternative): Command Palette `/ct` Actions

**Effort:** Low · **Vendors:** Cursor, VS Code, Claude Code · **Mechanism:** `vscode.commands.registerCommand()` / Claude Code `/commands`

Developers type `CT:` in the command palette or `/ct` in Claude Code for on-demand actions:

- `CT: View Session Summary`
- `CT: View Latest Verdict`
- `CT: Open Audit Trace`
- `CT: Scan Current File`

---

## 2. GitHub / Azure DevOps PR Surface Ideas

**Platform API foundations:** GitHub Checks API supports rich status output (markdown summary, images, action buttons), per-line annotations (50/request), and action buttons that fire webhooks. Azure DevOps uses PR Status API + Branch Policies for equivalent gate functionality.

### ✦ Recommended Option: CT Release Gate — Ship Score Card

A **CT Release Gate check** with a rich Ship Score card pinned to every PR. The card shows the Ship Score, all five trust pillars, AI Trust Level, and session lineage. Ship Score ≥ 80 → Cleared to Ship (merge allowed). Ship Score < 80 → Ship Blocked (merge prevented until resolved).

| Metric | Cleared to Ship (PR #419) | Ship Blocked (PR #412) |
|---|---|---|
| **Ship Score** | 92 / 100 | 8 / 100 |
| **AI Trust Level** | High | Low |
| **Reliability Δ** | +3 | −5 |
| **AI-Introduced Blocker** | None | 1 Critical |
| **Verdict** | 🚀 Cleared to Ship | 🔴 Ship Blocked |

**Key reframe vs. traditional security gate:** A traditional gate asks "does this code have vulnerabilities?" CT's Release Gate asks "can this team rely on this AI-generated code in production?" The difference is AI lineage, trust level, and reliability delta — not just CVE scanning.
| AI Prompts | 14 across 2 sessions |
| Session Effectiveness | 87/100 |
| Verdict | Approved |

**Effort:** Low · **Vendors:** GitHub, Azure DevOps · **Mechanism:** `GitHub Checks API: output.summary + output.text + actions[] + images[]`

### Option 2: File Risk Heatmap / Per-line Annotations

In the **Files Changed tab**, each file gets a CT risk indicator. Files are sortable by CT risk level. AI-generated lines with governance findings get annotations visible inline in the diff — same as linter warnings.

| File | CT Risk | Changes | Finding |
|---|---|---|---|
| src/middleware/auth.ts | Medium | +87 −12 | HS256 fallback path detected |
| src/routes/api.ts | Low | +34 −8 | Auth middleware applied correctly |
| src/config/jwt.ts | Low | +22 −0 | Issuer and audience fields set |

**Effort:** Medium · **Vendors:** GitHub · **Mechanism:** `Checks API output.annotations (50/req, notice/warning/failure levels)`

Each annotation: `{ path, start_line, end_line, annotation_level: "warning", message, title }`

### Option 3: CT Security Card in PR Description

**Effort:** Low · **Vendors:** GitHub, Azure DevOps · **Mechanism:** `PATCH /repos/{owner}/{repo}/pulls/{n}` to update body + ADO PR update API

CT automatically prepends a formatted security card to the PR description. Works anywhere PR descriptions appear (GitHub, Linear Diffs, GitLab, etc.).

### Option 4: Threat Model Delta

A **visual diff of the threat model** before vs. after the PR — added, removed, and modified threat vectors with severity markers. Surfaced as a PR comment or in the check details page.

**Before PR:**
- T-AUTH-001: Token forgery → High → Open
- T-AUTH-002: Missing issuer check → Med → Open

**After PR:**
- T-AUTH-001: Token forgery → Mitigated
- T-AUTH-002: Missing issuer check → Mitigated
- T-AUTH-003: HS256 fallback → Med → **New**

Net: 0 new high · +1 new medium · 2 mitigated.

### Option 5: Required Status Check (merge blocker)

**Effort:** Low · **Vendors:** GitHub, Azure DevOps · **Mechanism:** Branch protection + Check conclusion / ADO Branch Policy + Status Policy

CT's check conclusion (success/failure/neutral) is configured as a required status check. Escalated findings automatically block merge until addressed. Admin adds "CT Security Gate" to required status checks; CT posts `success` (allow/review) or `failure` (escalate).

### Option 6: Formal Review REQUEST_CHANGES

**Effort:** Low · **Vendors:** GitHub · **Mechanism:** `POST /repos/{owner}/{repo}/pulls/{n}/reviews event: REQUEST_CHANGES`

For escalated security findings, CT posts a formal GitHub Review with REQUEST_CHANGES, listing each finding as a review comment. Only CT bot account can dismiss the review — preventing silent security bypasses.

---

## 3. Slack Surface Ideas

**Platform API foundations:** Slack Block Kit supports 50 blocks/message, 100 in modals and Home tabs. App Home is a persistent, per-user surface updated via `views.publish`. Interactive components (buttons, menus) trigger HTTP callbacks. Workflow Builder supports third-party workflow steps.

### Option 1: CT App Home Dashboard

**Effort:** Medium · **Mechanism:** `views.publish` API — Block Kit Home tab (up to 100 blocks)

Every developer gets a personalized CT Home tab showing trust score, session stats, recent verdicts, and open findings. Updates in real-time when new events arrive.

### Option 2: Real-time Block/Warn Alert

When CT blocks an action, the **developer and their tech lead receive an immediate Slack DM** plus a post to `#ct-governance-alerts`. Shows who triggered it, what they were trying to do, which policy blocked it, and a direct link to the audit trace.

**Alert card fields:** Action · Policy · Repo · Branch · IDE
**Action buttons:** View Trace · View Policy · Message Developer

**Effort:** Low · **Mechanism:** `chat.postMessage` + Block Kit to DM + channel

### Option 3: Daily / Weekly AI Health Digest

Every morning, CT posts a **team health digest** to a designated Slack channel (`#ct-daily-digest`). Yesterday's AI activity, governance events, top work categories, and outstanding PR security findings. Fully automated via cron.

**Digest content:**
- 3 stats: Total prompts · Avg effectiveness · Est. time saved
- Governance table: Allow count · Warn count (top policy) · Block count (top policy)
- Open PR findings: PRs awaiting review with verdict level
- Action buttons: Open CT Dashboard · View PR Queue

**Effort:** Low · **Mechanism:** Scheduled `chat.scheduleMessage` + Block Kit

### Option 4: Enhanced PR Verdict Card

Enhanced Block Kit cards for PR verdict events include:
- Risk trend vs. past 5 PRs (e.g., "Improving over 5 PRs")
- The IDE session lineage that contributed to this PR
- One-click links: View PR · Full Analysis · Session Lineage

### Option 5: Interactive Override Approval Modal

**Effort:** Medium · **Mechanism:** Block Kit button → `views.open` modal → submit → webhook

For governance escalations, security leads get a Slack message with an 'Approve Override' button. Clicking opens a modal to enter justification. Submitting unlocks the PR in CT. Full audit trail: approver identity, justification text, timestamp.

### Option 6: CT Workflow Builder Step

**Effort:** Medium · **Mechanism:** Slack Workflow Step API + `workflow_button` element in messages

CT is available as a native step in Slack Workflow Builder. Teams can drag CT security checks into any existing Slack workflow — onboarding, PR notifications, incident response, etc.

---

## 4. Linear & Jira Surface Ideas

**Platform API foundations:** Linear: GraphQL API with full CRUD, webhooks for all issue events, `attachmentCreate` mutation for metadata storage, `issueUpdate` for labels. Jira: Atlassian Forge apps (`jira:issueContext`, `jira:issuePanel`, `jira:customField`) running in iframe — CT already ships a Forge app.

### Option 1: CT Risk Label / Webhook-driven Labels

When a PR with CT findings is linked to a ticket, CT **automatically applies a risk label** (CT:Approved, CT:Security-Finding, CT:High-Risk) visible in sprint boards and issue views. Also adds a CT Score field.

**Effort:** Low · **Mechanism:** Linear webhook → CT → `issueUpdate` mutation (labels)

Flow: PR linked → Linear webhook fires → CT reads PR analysis result → calls `issueUpdate` with appropriate CT: label.

### Option 2: Auto Security Sub-issues

From escalated PR analysis findings, CT **creates child issues** with:
- Finding title and severity
- Suggested remediation
- Code location (file:line)
- Link back to the PR comment and CT audit trace

Example: ENG-413 (Medium) — HS256 fallback in auth.ts — remove or gate behind feature flag

### Option 3: Sprint Security Score

A **CT Security Score field on sprints** shows the aggregate CT score for all merged PRs. Trend indicator compares to the previous sprint. Includes a bar chart of risk score per PR over the sprint.

### Option 4: Linear CT Attachment (metadata)

**Effort:** Low · **Mechanism:** `Linear attachmentCreate` GraphQL mutation (metadata JSON)

CT creates a structured attachment on each linked issue with verdict, risk score, PR link, and session stats. Attachments appear in the issue view and are queryable via GraphQL API.

### Option 5: Linear CT Comment Thread

**Effort:** Low · **Mechanism:** `Linear commentCreate` GraphQL mutation with markdown

CT posts a structured markdown comment on the linked issue when PR analysis completes. Shows verdict, risk score, key findings, and links to traces.

### Option 6: Jira issueContext Panel (right sidebar)

**Effort:** Medium · **Mechanism:** `Atlassian Forge jira:issueContext` module — collapsible right panel

Collapsible CT panel in the Jira issue right sidebar. Shows CT score, linked PR verdicts, and open findings: Risk score · Threat delta · Author Trust · Open Findings.

### Option 7: Jira issuePanel (bottom full tab)

**Effort:** Medium · **Mechanism:** `Atlassian Forge jira:issuePanel` + Custom UI (React)

Full bottom-panel tab showing complete CT security analysis: session lineage, threat model context, findings table, and compliance evidence links. Tabs: Session Lineage · Findings table · Compliance evidence links.

---

## 5. Web Dashboard Surface Ideas

### 5.1 Developer Trust Timeline

A new Engineering Metrics widget showing **per-developer CT metrics over 30 days**: effectiveness score trend, governance events, code attribution ratio, and waste indicators. Line chart with dual series (effectiveness + governance events).

---

### 5.2 Cross-tool Trust Journey

A **visual flow showing how a feature moved through CT touchpoints**: ticket → IDE sessions → PR analysis → deployment. Useful for compliance and understanding AI impact end-to-end.

Example journey for ENG-412:
1. Linear ticket created (May 22)
2. Cursor — 14 IDE prompts, 2 sessions (May 23–24)
3. GitHub PR #419 opened (May 25)
4. CT PR security analysis — Approved (May 25)
5. PR merged, threat model updated (May 26)

---

### 5.3 Compliance Evidence Builder

**One-click export** of all CT audit evidence for a given period, formatted for SOC2/ISO27001. Includes traces, verdicts, policy evaluations, and change metadata.

| Control | Framework | CT Evidence | Status |
|---|---|---|---|
| CC6.6 — Unauthorized access prevention | SOC 2 | Governance traces + block verdicts | Covered |
| CC7.2 — System monitoring | SOC 2 | Agent traces + IDE telemetry | Covered |
| A.8.25 — Secure development | ISO 27001 | PR analysis verdicts + policy config | Covered |
| A.8.8 — Tech vulnerability management | ISO 27001 | SCA findings + dependency trust scores | Partial |

---

## 6. Competitive Landscape

| Product | IDE / Post-Prompt | PR Gate | Slack / Notif | Tickets | Dashboard |
|---|---|---|---|---|---|
| **GitHub Copilot Enterprise** | MCP allowlist enforcement, policy rules in VS Code | CodeQL + Copilot Autofix, firewall per repo | Audit log streaming to SIEM | Agent-to-issue assignment | AI Controls tab, agent control plane, fleet view |
| **Snyk** | Real-time SAST in IDE, ~45s PR scan, auto-fix | PR checks, inline findings, 80% auto-fix accuracy | Jira / Slack / ServiceNow integrations | Linear sync via scripts, Jira native | AIBOM, portfolio risk, SDLC posture |
| **SCW Trust Agent** | AI tool + MCP usage visibility per developer | Commit-level risk scoring vs Trust Score | Adaptive learning triggers via email/Slack | Risk-driven ticket creation | Developer Trust Score, AI usage heatmap |
| **Backslash Security** | AI endpoint governance, shadow AI detection | SDLC posture checks on PRs | Security alerts | Risk-linked ticket workflow | Attack surface + agentic AI endpoint map |
| **Cycode + Maestro** | MCP server detection, AI code tagging | AI-native SAST + AIBOM per PR | SIEM integration, alert routing | Automated finding-to-ticket | Context Intelligence Graph, AIBOM report |
| **Checkmarx One Assist** | Developer Assist: prevent insecure code in IDE | CI/CD policy enforcement, portfolio-level visibility | AppSec team alerts | Jira / Azure Boards integration | Portfolio risk, AppSec leadership view |
| **Sentry + Seer** | MCP server, error context in IDE (Seer AI fix) | Post-merge PR comments on suspect commits | Monitor-to-Linear, real-time alerts | Linear/Jira issue auto-creation from monitors | Error rate trends, performance monitoring |
| **CognitivTrust (now)** | Hooks: allow/warn/block per prompt | Threat model–aware PR analysis | Block Kit PR verdicts + alerts | Auto security sub-issues (new) | Engineering metrics + exec security dashboard |

---

## 7. CT Differentiation & Gaps

### Where CT Leads

| Strength | Why it's unique |
|---|---|
| **Threat-model-aware PR gating** | CT uses an org-specific threat model baseline per repo. No competitor links PR verdicts to a live evolving threat model — they use static rulesets. |
| **Per-prompt trace + AI session lineage** | CT captures every IDE prompt with intent, verdict, latency, and attribution. SCW tracks tools used, not per-prompt intelligence. |
| **COGS visibility (cost of governance)** | CT surfaces the actual $ cost of running governance (tokens, LLM calls). No other product exposes this to engineering leaders. |

### CT Gaps to Address

| Gap | Competitor with this | Description |
|---|---|---|
| **Commit-level governance** | SCW Trust Agent | SCW evaluates every git commit against vulnerability benchmarks and developer Trust Score. CT currently operates at prompt and PR level. |
| **Developer Trust Score** | SCW Trust Agent | SCW has a quantified, industry-benchmark Trust Score per developer. CT has effectiveness_score and governance stats but no single published developer trust number. |
| **AIBOM / AI provenance** | Cycode, Snyk, Mend.io | These generate an AI Bill of Materials: what % is AI-generated, which model, compliance-ready export. CT has code attribution but no AIBOM format. |

---

## 8. New Ideas by Workflow (Competitive-Inspired)

### IDE

| Idea | Inspired by | Description | Effort |
|---|---|---|---|
| Developer Trust Score badge in status bar | SCW Trust Score | Live CT Trust Score (1–100) in IDE status bar. Hover shows breakdown. → [Flow 1](#flow-1-ct-developer-trust-profile) | Medium |
| Pre-commit CT shield (terminal hook) | SCW commit-level governance, Husky pre-commit | Git pre-commit hook: 2-second CT scan on staged changes. → [Flow 2](#flow-2-pre-commit-ct-shield) | Medium |
| AI Prompt Spec (persistent task context) | Cursor context drift problem, Intent's spec-driven agents | Persistent 'session spec' file tracking task context, security constraints, and CT history. Prevents context drift in long sessions. | High |
| Seer-style AI debug loop (post-incident) | Sentry Seer AI debugger + MCP server | When a production incident links to a CT-governed session, CT surfaces the full AI audit trail in the IDE: prompts, generated code, evaluations. | High |

### GitHub / ADO PR

| Idea | Inspired by | Description | Effort |
|---|---|---|---|
| Post-merge suspect commit comments | Sentry's post-merge PR comments | If production error traces to a commit with CT 'warn' verdicts, CT comments on the merged PR with audit trace link. | Medium |
| AIBOM diff annotation on PR lines | Cycode AIBOM, Mend.io | AI-generated lines annotated with model, CT session, governance verdict. → [Flow 3](#flow-3-ai-bill-of-materials-aibom) | High |
| Trust Score delta per PR | SCW Trust Agent | Each PR shows author Trust Score impact: '+2 trust' or '−1 trust — 1 unresolved warning merged.' → [Flow 1](#flow-1-ct-developer-trust-profile) | Medium |
| Copilot-style CT Autofix suggestions | GitHub Copilot Autofix, Snyk 80% auto-fix | CT proposes inline code fix in PR review. Developer clicks 'Apply CT Fix' to commit. | High |

### Slack

| Idea | Inspired by | Description | Effort |
|---|---|---|---|
| Real-time team trust feed (live stream) | Datadog Live Tail, Sentry real-time issue stream | Slack channel streaming live CT events. → [Flow 4](#flow-4-ct-security-ops-feed) | Low |
| Developer Trust Score weekly leaderboard | SCW Trust Score, Snyk developer reports | Monday Trust Score leaderboard: top improvers + recommended learning. → [Flow 1](#flow-1-ct-developer-trust-profile) | Low |
| Adaptive learning nudge (just-in-time) | SCW Adaptive Learning + AI Challenges | After 3+ repeats of same governance pattern, focused Slack DM with 2-min secure coding guide. → [Flow 5](#flow-5-ct-adaptive-security-coach) | Medium |
| Sprint security briefing (Monday AM) | Linear sprint reviews, Datadog weekly reports | Sprint start message: open findings, pending PRs, trust score trend, risk hotspots from planned tickets. | Low |

### Tickets

| Idea | Inspired by | Description | Effort |
|---|---|---|---|
| CT Trust Score as ticket property | SCW Trust Score | 'CT Developer Trust' field showing author's trust score at ticket creation. → [Flow 1](#flow-1-ct-developer-trust-profile) | Low |
| Predictive risk scoring before sprint start | GitHub Copilot agent assignment; Backslash attack surface | Pre-sprint 'sprint risk score' from ticket types, developer trust scores, historical CT patterns. | High |
| CT Security Runbook auto-generation | Confluence runbooks from security findings | On finding resolution, auto-generate Notion/Confluence page with remediation + audit evidence. | Medium |
| AI usage shadow detection per ticket | Backslash 'shadow AI', SCW AI tool visibility | Report AI tools used per ticket and % of linked PR code from each. | Medium |

### Dashboard

| Idea | Inspired by | Description | Effort |
|---|---|---|---|
| CT Trust Score org heatmap | SCW Trust Score, GitHub contribution graph | Grid heatmap of every developer's CT Trust Score. → [Flow 1](#flow-1-ct-developer-trust-profile) | Medium |
| Agent fleet view (GitHub-style control plane) | GitHub Enterprise AI Controls tab | All active AI agents: IDE, model, MCP servers, governance status. | High |
| AIBOM registry (per repo) | Cycode AIBOM, Mend.io, EU AI Act | Per-repo AIBOM: AI %, models, governance coverage, compliance certs. Exportable JSON/PDF. → [Flow 3](#flow-3-ai-bill-of-materials-aibom) | Medium |
| Post-deploy security feedback loop | Sentry Seer post-merge comments | Deployment incidents traced to CT-governed code surfaced in dashboard. | High |

---

## 9. Top 5 Strategic Flows

### Flow 1: CT Developer Trust Profile

**Tagline:** A unified, behavior-based trust score per developer — surfaced everywhere: IDE status, PR verdict, ticket field, and team dashboard.

**What makes it different from SCW Trust Score:**
SCW Trust Score is based on training completion and quiz results. CT Trust Score is computed from REAL behavior: governance event rate, session effectiveness, code durability, waste pattern ratio, and SCA compliance. It's a live signal, not a certification.

**Trust Score Anatomy (100 pts):**

| Dimension | Weight | What it measures |
|---|---|---|
| Governance health | 30 pts | Block rate, warn rate, unresolved violations |
| Session effectiveness | 25 pts | Avg effectiveness_score, retries, tool call efficiency |
| Code durability | 20 pts | AI code survival rate post-PR review |
| SCA compliance | 15 pts | Dependency trust scores, SCA warn rate |
| Waste score | 10 pts | Anti-patterns: repeated prompts, abandoned sessions |

**Where the Trust Score surfaces:**
1. **IDE Status Bar** — `CT | Trust 87 | Senior | Session eff. 91 · 0 blocks today`
2. **GitHub PR verdict** — "Author alice · Trust 87 (Senior) · Trusted author: expedited review eligible"
3. **Linear ticket** — CT Author Trust: 87/100 (Senior) · CT Risk: Low — trusted author
4. **Team Trust Dashboard** — Developer · Score · Level · Trend (heatmap)

---

### Flow 2: Pre-Commit CT Shield

**Tagline:** A git pre-commit hook that runs a 2-second CT scan on staged changes — filling the governance gap between IDE prompts and PR.

**Gap this fills:**
SCW Trust Agent evaluates every commit against vulnerability benchmarks. CT currently evaluates at the prompt level (IDE hook) and PR level. The commit level is uncovered — a developer could make a commit after a session that had 'warn' verdicts without any pre-commit signal.

**Terminal output — Allow:**
```
$ git commit -m "feat: add JWT auth middleware"
CT Shield — scanning staged changes...
Analyzing 3 files · 87 lines AI-attributed · RS256 pattern

  ALLOW  Commit cleared
  Session: 14 prompts · 0 blocks · 1 warn (noted in PR)
  AI attribution: 58% · Effectiveness: 91 · Trust delta: +1

[main abc1234] feat: add JWT auth middleware
3 files changed, 87 insertions(+), 12 deletions(-)
```

**Terminal output — Block:**
```
$ git commit -m "feat: add payment keys"
CT Shield — scanning staged changes...

  BLOCK  1 critical finding
  SEC-007: Hardcoded Stripe key in config/payment.ts:14
  Commit aborted. Fix the finding and re-commit.
  Run: ct trace --last  to view full analysis

error: commit aborted by CT Shield hook
```

**PR shows commit CT record:**

| Commit | CT Shield | AI % | Session |
|---|---|---|---|
| abc1234 — initial middleware | Cleared | 58% | 14 prompts |
| def5678 — add tests | Cleared | 71% | 6 prompts |
| ghi9012 — fix issuer config | Cleared | 43% | 3 prompts |

**Dashboard metric:** Commits scanned · Pre-commit blocks · Shield coverage %

---

### Flow 3: AI Bill of Materials (AIBOM)

**Tagline:** Per-file and per-repo AI provenance tracking with a CT-Certified badge. Every AI-generated line is attributed to a model, a CT session, and a governance verdict.

**Gap this fills:**
Cycode, Snyk, and Mend.io all generate AIBOM reports. CT has code attribution internally but has no AIBOM format, no per-file provenance view, and no CT-Certified repo badge.

**Three levels of AIBOM:**

1. **PR Diff — Line-level annotations:**
   Each AI-generated line gets a pill: `AI · claude-4.6 · allow` or `AI · claude-4.6 · warn`. Hover shows: session ID, prompt, CT verdict, and policy evaluated.

2. **Repo-level AIBOM dashboard:**

   | File | AI % | Model | Verdict | Sessions |
   |---|---|---|---|---|
   | src/middleware/auth.ts | 58% | claude-4.6 | 1 warn | 3 |
   | src/config/jwt.ts | 92% | claude-4.6 | Clean | 1 |

   Stats: AI-attributed lines % · Primary model · CT governance coverage % · Ungoverned AI lines

3. **CT Certified Badge:**
   > CT Certified: backend-api · May 2026
   > 100% of AI-generated code in this repository was evaluated by CognitivTrust governance before merge. 0 blocks in production-bound commits. AIBOM export available for EU AI Act Article 13 transparency requirements and SOC2 CC6.6 evidence.

   Export: JSON or PDF.

---

### Flow 4: CT Security Ops Feed

**Tagline:** A real-time cross-tool activity stream of all CT events across the team — IDE prompts, commits, PR verdicts, SCA findings — in one chronological feed. Gives security leads a SOC-style live view.

**What this enables:**
GitHub's Enterprise AI Controls gives an audit log, not a live feed. Datadog has live tail for logs. Sentry has a live issue stream. CT has traces but no real-time feed UI that security teams can monitor continuously.

**Live feed events (most recent first):**
- alice · PR #419 Approved · feat: JWT auth · Risk 12 / Threat delta −3
- alice · Prompt #14 Allow · Security Feature · RS256 + issuer validation
- bob · Commit ghi9012 cleared · 43% AI attribution
- carol · Shell blocked · npm install evil-package · SCA-001 policy violation
- dave · Prompt #8 Warn · HS256 algorithm detected
- dave · Dependency scan · lodash@4.17.20 · 1 known CVE

**Filters:** All · Blocks · Warns · PRs
**Live stats:** Active sessions · Active blocks · Events today · Warns open

**Slack — `#ct-live-feed` stream (parallel channel for security leads)**

---

### Flow 5: CT Adaptive Security Coach

**Tagline:** When CT detects a developer repeatedly triggering the same governance pattern (e.g., 3 JWT-related warnings in a week), it surfaces a just-in-time, context-aware learning prompt — in Slack, in the IDE, and as a recommended action in the dashboard.

**Why this beats SCW Adaptive Learning:**
SCW sends learning based on training completion scores. CT's Adaptive Coach triggers based on ACTUAL repeated behavior patterns — developers get guidance at the exact moment they need it, tailored to their specific codebase and stack, not a generic course.

**Pattern detection trigger:** dave · JWT governance warnings × 3 this week

**Coaching at 3 touchpoints:**

1. **IDE — After 3rd warning:** CT Coach panel appears inline below the CT warn row:
   > You've had 3 JWT-related governance warnings this week. Here's a targeted 2-min guide on secure JWT patterns in your Express + TypeScript stack:
   > - Always set exp claim (e.g. '15m' for access tokens)
   > - Use RS256 over HS256 for distributed services
   > - Validate iss and aud fields in production

   Buttons: "Apply JWT best-practice template" · "Dismiss"

2. **Slack DM — Contextual nudge:**

   | Pattern | Your code | Recommended |
   |---|---|---|
   | Algorithm | HS256 (symmetric) | RS256 (asymmetric) |
   | Expiry | Not set | exp: '15m' |
   | Issuer | Not validated | iss: process.env.JWT_ISSUER |

3. **Dashboard — Manager/AppSec view:** Table of all active coaching triggers across the team with pattern detected, trigger count, coach sent status.

**Coaching effectiveness:** auto-resolves when developer completes 2+ sessions with zero matching warnings. No manager action required.

---

## 10. Feasibility Matrix — All 30 Options

| # | Surface | Option | Vendors | API Mechanism | Effort |
|---|---|---|---|---|---|
| 1.1 | IDE | CT Trust Pulse (inline hook response) | Cursor · Claude Code | stop hook → blockContent injection | Low |
| 1.2 | IDE | Status Bar Widget (live session stats) | Cursor · VS Code · Windsurf | vscode.window.createStatusBarItem() | Low |
| 1.3 | IDE | CT Sidebar Webview Panel (full dashboard) | Cursor · VS Code · Claude Code | vscode.window.registerWebviewViewProvider() | Medium |
| 1.4 | IDE | Code Lens + Hover (AI code annotations) | Cursor · VS Code | vscode.languages.registerCodeLensProvider() | Medium |
| 1.5 | IDE | Command Palette Quick Actions (/ct) | Cursor · VS Code · Claude Code | vscode.commands + quickPick + Claude /command | Low |
| 2.1 | GitHub PR | Rich Check Run (summary + scorecard + action button) | GitHub | GitHub Checks API: output.summary + actions[] | Low |
| 2.2 | GitHub PR | Per-line Code Annotations in diff view | GitHub | Checks API output.annotations (50/req) | Medium |
| 2.3 | GitHub PR | CT Security Card in PR description body | GitHub · Azure DevOps | PATCH /pulls/{n} body update + ADO PR description API | Low |
| 2.4 | GitHub PR | Required Status Check (merge blocker) | GitHub · Azure DevOps | Branch protection + Check conclusion / ADO Status Policy | Low |
| 2.5 | GitHub PR | Formal PR Review with REQUEST_CHANGES | GitHub | POST /pulls/{n}/reviews event: REQUEST_CHANGES | Low |
| 3.1 | Slack | CT App Home Dashboard (personalized tab) | Slack | views.publish API — Block Kit Home tab (100 blocks) | Medium |
| 3.2 | Slack | Real-time Block/Warn Alert (DM + channel) | Slack | chat.postMessage with Block Kit cards | Low |
| 3.3 | Slack | Daily / Weekly AI Health Digest | Slack | Scheduled chat.scheduleMessage via cron | Low |
| 3.4 | Slack | Interactive Override Approval Modal | Slack | Block Kit button → views.open modal | Medium |
| 3.5 | Slack | Workflow Builder Step | Slack | Slack Workflow Step API + workflow_button element | Medium |
| 4.1 | Teams | Proactive Adaptive Card Bot Notification | Teams | Bot Framework proactive messaging + Adaptive Cards | Medium |
| 4.2 | Teams | CT Teams Tab App (embedded dashboard) | Teams | Teams Tab app (static or SSO tab) | High |
| 4.3 | Teams | API-based Message Extension (/ct search) | Teams | API-based ME via OpenAPI spec + response template | Medium |
| 4.4 | Teams | Incoming Webhook Adaptive Card | Teams | Incoming Webhooks → Adaptive Card JSON POST | Low |
| 4.5 | Teams | Bot Action Command (modal + card reply) | Teams | Bot action command in compose → modal → card | Medium |
| 5.1 | Linear | CT Attachment with metadata (key-value) | Linear | attachmentCreate mutation (metadata JSON) | Low |
| 5.2 | Linear | Webhook-driven CT Label (CT:Approved etc) | Linear | Linear webhook → CT → issueUpdate labels mutation | Low |
| 5.3 | Linear | CT Comment thread on linked issue | Linear | commentCreate GraphQL mutation with markdown | Low |
| 5.4 | Jira | CT issueContext panel (right sidebar) | Jira | Atlassian Forge jira:issueContext module | Medium |
| 5.5 | Jira | CT issuePanel (bottom panel full analysis) | Jira | Atlassian Forge jira:issuePanel module + Custom UI | Medium |
| 6.1 | Notion | Auto-append findings to security runbook | Notion | blocks.children.append API (100 blocks/req) | Low |
| 6.2 | Notion | CT findings database (structured entries) | Notion | pages.create in database + property updates | Low |
| 6.3 | Notion | Weekly security report auto-generation | Notion | Scheduled pages.create with block content | Low |
| 6.4 | Confluence | CT security page macro (Forge) | Confluence | Atlassian Forge confluence:contentBylineItem | Medium |
| 6.5 | Confluence | CT compliance evidence space (auto-maintained) | Confluence | Forge confluence:spacePage + REST API | Medium |

**Summary:** 14 Low effort · 13 Medium effort · 3 High effort

---

## 11. Microsoft Teams Options

**Platform API foundations:** Teams supports Incoming Webhooks (zero-registration, Adaptive Cards only), Bot Framework bots (proactive messaging, two-way interaction, Adaptive Cards), Tab apps (embedded React SPA), and API-based message extensions via OpenAPI spec.

### Option 1: Incoming Webhook Adaptive Card

**Effort:** Low · **Mechanism:** Teams Incoming Webhooks → Adaptive Card JSON

CT posts Adaptive Cards to any Teams channel via Incoming Webhooks. No bot registration needed — just a webhook URL. Works for PR verdicts, daily digests, block alerts. Setup: `TEAMS_WEBHOOK_URL` env var; POST Adaptive Card JSON on PR analysis completion.

### Option 2: CT Bot with Proactive Cards

**Effort:** Medium · **Mechanism:** Bot Framework proactive messaging + Adaptive Cards v1.5

Full Teams bot sending proactive Adaptive Cards with action buttons (approve, view trace, dismiss). Two-way interaction — card buttons trigger CT actions via `Action.Execute`.

### Option 3: CT Teams Tab App

**Effort:** High · **Mechanism:** Teams Tab App (React SPA, pinned to team channel)

Permanent CT tab in a Teams channel showing the full CT dashboard. Same web app, iframe-embedded with SSO via Azure AD token.

### Option 4: API-based Message Extension

**Effort:** Medium · **Mechanism:** API-based ME via OpenAPI spec → response rendering template → Adaptive Card

Developers type @CT in compose to search CT data from any conversation. Query sessions, traces, PRs, or developer trust scores inline. CT exposes `/v1/teams/search`; Teams maps response to Adaptive Card via rendering template JSON.

### Option 5: Bot Action Command (right-click)

**Effort:** Medium · **Mechanism:** Bot action command on message → dialog → card reply

Right-click any Teams message → CT: Analyze Code → dialog asks what to check → CT returns Adaptive Card with security analysis. Useful for ad-hoc code snippet review.

---

## 12. Notion & Confluence Options

**Platform API foundations:** Notion REST API: `pages.create`, `databases.create`, `blocks.children.append` (100 blocks/request), webhook events. Confluence: Atlassian Forge for macros, space pages, and content byline items (CT already ships a Forge app).

### Option 1: Notion Auto-append to Security Runbook

**Effort:** Low · **Mechanism:** `Notion blocks.children.append` API (100 blocks/request)

When CT findings are resolved or escalated, CT auto-appends a structured entry to a designated Notion security runbook page: finding summary, remediation steps, audit evidence link. API: `PATCH /v1/blocks/{runbook_page_id}/children`.

### Option 2: Notion CT Findings Database

**Effort:** Low · **Mechanism:** `Notion pages.create` in database + property updates

CT maintains a Notion database of all security findings. Each finding is a page with structured properties: severity, status, PR link, CT trace link, resolution date.

### Option 3: Notion Weekly Security Report

**Effort:** Low · **Mechanism:** Scheduled `pages.create` with rich block content

Every Monday, CT auto-creates a Notion page with the week's CT summary: team trust scores, governance events, top findings, PR verdicts, compliance posture.

### Option 4: Confluence CT Page Macro (Forge)

**Effort:** Medium · **Mechanism:** `Atlassian Forge confluence:contentBylineItem` + macro

CT Forge app adds a content byline item to Confluence pages — shows CT security posture of code linked from that page: `CT | Posture: Approved · Risk 12 | details`.

### Option 5: Confluence Compliance Evidence Space

**Effort:** Medium · **Mechanism:** `Forge confluence:spacePage` + REST API to create/update pages

CT maintains a dedicated Confluence space as a compliance evidence repository. Each PR analysis creates or updates a page. SOC2/ISO27001 evidence is always up-to-date.

---

## 13. CT Installable App Design

CT runs as an **installable system-level application** — not a VS Code extension, not a node package. Org admins push it via MDM (Jamf / Intune / custom installer). It starts at login, monitors all IDE sessions on the machine, and surfaces CT values in its own persistent UI surface.

**Why installable vs extension:**
- Can be pushed, versioned, and managed by IT/security centrally
- Runs across ALL IDEs on a machine (Cursor, VS Code, Claude Code, Windsurf) via a single hook daemon — no per-IDE setup
- Admins see health status in a fleet console
- Hooks are machine-scoped, not user-configurable

### 13.1 macOS Menu Bar App

The CT indicator sits in the **macOS menu bar** (top-right) with:
- A colored dot (green=clean session, amber=active warn, red=block fired)
- The abbreviation "CT"
- The current trust score (e.g., `87`)

| Color | Meaning |
|---|---|
| Green | Active session — all clear |
| Amber | Active warn in current session |
| Red | Block fired — action taken |

Click to expand the full session panel.

---

### 13.2 Windows System Tray

CT sits in the Windows system tray (bottom-right taskbar). Right-click reveals context menu: View Session · View Policies · Open CT Dashboard · About. Left-click opens the expanded panel.

---

### 13.3 Expanded Dropdown Panel

Appears on click, auto-dismisses when clicking elsewhere. A compact **native window** (not a browser) showing:
- Header: CognitivTrust · Session active · `alice · acme-corp/backend-api`
- Stats row: Trust 87 · Session eff. 91 · 14 Prompts
- Governance: 13 Allow · 1 Warn · 0 Block · Last: Allow — Security Feature — 2 min ago
- Active IDE: Cursor · feat/jwt-auth · 3 files open
- Quick links: Open Dashboard · View Traces · Policies

Real-time session data pulled from the CT local daemon that intercepts hook events from all IDEs.

---

### 13.4 OS Notifications

**Allow (clean prompt):**
- Brief toast (bottom-right), auto-dismiss in 3 seconds
- Content: `CT | Prompt complete — Allow | Security Feature · Medium · Session 87`
- Only fires when org config has verbose mode enabled

**Warn / Block:**
- Persistent banner requiring dismissal
- Block content: `CT | Action blocked | SEC-007: Hardcoded credential detected in config/payment.ts`
- Action buttons: View Guidance · Dismiss

---

## 14. Per-prompt Session Highlight Options

Design principle: **"Be a thoughtful colleague, not a CI pipeline."**
The highlight is informational on clean prompts and actionable on warn/block.

### Option A: Inline Hook Injection (Recommended)

Same mechanism as [CT Trust Pulse (§1)](#option-1-ct-trust-pulse-recommended-default). The CT daemon intercepts the IDE's `stop` hook response and injects a CT summary row directly below the agent's response — no separate window or OS notification.

Always visible in context. No extra windows or notifications needed.

### Option B: Menu Bar Badge Pulse

The CT menu bar icon **briefly changes color/badge for 2 seconds** after each prompt completes, then returns to neutral. Subtle — requires no attention unless the developer glances up.

| State | Dot behavior | Duration |
|---|---|---|
| Active (no prompt) | Blue dot | Steady |
| Prompt complete — Allow | Green flash | 2s then neutral |
| Prompt complete — Warn | Amber steady | Until dismissed |
| Prompt complete — Block | Red + badge count | Until dismissed |

### Option C: Floating HUD Overlay

A translucent floating widget that pins to a corner of the active IDE window. Shows live session metrics. Pulses briefly after each prompt. Can be minimized to just a 12×12 colored dot.

**HUD content:** `CT · Active · Trust 87 · Eff. 91 · 13 Allow · 1 Warn · 0 Block`

Admin can set: visible by default · minimized by default · disabled (trust pulse only).

---

### All States Comparison

| Verdict | Hook injection | Menu bar | HUD | OS notification | Slack |
|---|---|---|---|---|---|
| Allow | 1-line row (intent + score) | Green flash 2s | Score updates | Silent (default) / brief toast (verbose) | Silent |
| Warn | 2-line row + action buttons | Amber steady until dismissed | Amber border pulse | Persistent banner (requires dismiss) | End-of-session summary |
| Block | 3-line row + blocked message | Red + badge count | Red border flash | Persistent alert (required dismiss) | Immediate DM to developer |

**Configurable verbosity:** Org admins set Silent / Normal / Verbose per developer or team. Allow notifications are always optional; Block notifications are always mandatory.

---

## 15. Admin Fleet Console

Accessed from the CT web app under **Settings → Fleet**.

### Fleet Summary Stats

| Metric | Value |
|---|---|
| Machines with CT | 24 |
| On latest policy | 22 |
| Policy outdated | 2 |
| Offline > 24h | 1 |

### Fleet Status Table

| Developer | OS | CT Version | Policy | Last seen | Status |
|---|---|---|---|---|---|
| alice | macOS 15.4 | 2.1.4 | Current | 2 min ago | Online |
| bob | macOS 15.4 | 2.1.4 | Current | 5 min ago | Online |
| carol | Windows 11 | 2.1.4 | Current | 12 min ago | Online |
| dave | macOS 15.4 | 2.0.9 | Outdated | 3h ago | Stale |
| erin | macOS 15.4 | 2.0.9 | Outdated | 31h ago | Offline |

### Policy Management

**Current Policy v3.2.1:**

| Policy | Mode | Scope |
|---|---|---|
| SCA-001 — Package allowlist | Enforce | All IDEs |
| SEC-007 — Hardcoded secrets | Enforce | All IDEs |
| AUTH-003 — Algorithm list | Monitor | All IDEs |
| MCP-001 — MCP allowlist | Enforce | All IDEs |

Actions: **Push to Fleet** · Edit Policy

### Deployment Methods

| Method | Status | Detail |
|---|---|---|
| Jamf (macOS MDM) | Configured | Policy auto-pushed on enrollment |
| Intune (Windows MDM) | Configured | MSI pushed to all Windows machines |
| Manual installer | Available | Download from CT admin console |
| Homebrew (macOS) | Available | `brew install cognitivtrust-agent` |

---

## 16. Signal Intelligence Framework (Slack/Teams)

A typical team's CT integration might produce 100+ events per day: 80+ allow verdicts, 12 warns, 3 PR approvals, 1 block, 1 daily digest. If every event posts to Slack, teams mute the channel within a week and miss the 1 block that mattered.

**Core rule:** "Be a thoughtful colleague, not a noisy CI pipeline."

### Priority Pyramid

| Priority | Events | Route | Latency |
|---|---|---|---|
| **P0 — Interrupt now** | Block events, CVSS ≥9 CVE, escalated PR (merge blocked) | Immediate DM to developer + tag in security channel | < 30 seconds |
| **P1 — Check today** | Warn events (batched), review-level PR verdicts, CVSS 7–9 | Channel notification — not DM. Grouped per session/PR. | End of session or end of day |
| **P2 — Check this week** | Approve verdicts, allow events, CVSS < 7, baseline updates | Weekly digest only. Never individual messages. | Monday morning digest |
| **P3 — Dashboard only** | Individual allow events, low SCA signals, session metrics | Silent. Visible in CT web dashboard only. No Slack/Teams. | N/A |

### Smart Channel Architecture

| Channel | Purpose | Who | Notifications |
|---|---|---|---|
| `#ct-critical` | P0 events only | All engineers + tech leads | Always on |
| `#ct-team` | P1 events + session summaries | Team + security | Business hours |
| `#ct-digest` | P2 weekly digest | All engineers | Monday 9 AM |
| `#ct-activity` | Raw event log (debug) | CT admins only | Muted by default |

### Smart Batching Logic

| Trigger | Batching rule | Output |
|---|---|---|
| Session ends (stop hook) | Collect all warns from that session | 1 session summary card (if ≥1 warn) |
| PR analysis complete | Single card regardless of finding count | 1 PR verdict card with finding count |
| 5+ SCA events in 1 hour | Group by severity level | 1 grouped SCA card |
| Daily midnight | All P2 events from the day | 1 daily digest (if content exists) |
| Weekly Monday 9 AM | All P3 metrics from the week | 1 weekly team health digest |
| Duplicate alert (same fingerprint) | Suppress — increment counter only | Counter update on existing message |

---

## 17. Smart Routing Rules Per CT Feature

### 17.1 Baseline Analysis

| Event | Priority | Slack action | Condition |
|---|---|---|---|
| First baseline established | P1 | Channel card: baseline ready + risk score + architecture summary | Always |
| Risk score drift > 10 pts | P1 | Channel alert: risk score changed + diff summary | Risk Δ > ±10 |
| New high/critical threat found | P0 | Channel alert + DM security lead | Severity ≥ High |
| Baseline re-run clean | P3 | Silent — dashboard only | Always |
| Baseline re-run (minor drift < 10) | P3 | Silent — dashboard only | Drift < 10 |

Most baseline re-runs produce zero Slack noise. A Slack message is only sent when there's something actionable — significant drift or a new critical threat.

**P1 drift notification example (`#ct-team`):**
> CT — Threat model drift: acme-corp/payments · +12 risk
> Risk score: 24 → 36 (+12). 2 new medium threats found in payment processing flow. 0 critical.
> [View Analysis] [Compare Baseline]

---

### 17.2 PR Analysis

| Verdict | Priority | Slack action | Who is notified |
|---|---|---|---|
| Approve | P3 | Silent — no Slack message | Nobody (dashboard only) |
| Review | P1 | Channel card with verdict + top findings count | #ct-team (not DM) |
| Escalate | P0 | Channel alert + DM to author + DM to security lead + merge blocked | Author + security lead |

If a PR is approved, the PR check is green and merge is available. A Slack message just adds noise. The result is visible in the PR itself, the check list, and the CT dashboard.

**Review-level card (`#ct-team`):**
> PR #419 — feat: JWT auth · Review needed
> 1 medium finding · Risk 18 · Author: alice
> [View PR] [Findings]

**Escalate — DM to author:**
> PR #412 — escalated, merge blocked · Action required
> Hardcoded Stripe key in config/payment.ts must be removed before merge. SEC-007.
> [View Finding] [Request Override]

---

### 17.3 Autofix

| Event | Priority | Slack action | Rationale |
|---|---|---|---|
| CT suggests autofix in PR review | P3 | Silent — PR comment only | Developer reviews in their normal PR workflow |
| Developer applies autofix | P3 | Silent | It worked — no news is good news |
| CT creates autofix PR (high confidence) | P1 | Channel card: 'CT opened fix PR #420' | New PR needs review; team should know |
| Autofix PR merged | P3 | Silent | Routine merge, visible in PR channel |
| Autofix fails / rollback needed | P0 | DM to developer + channel alert | Unexpected failure requires attention |

CT's autofix suggestions are PR review comments, not Slack messages. Slack only gets involved when CT takes an autonomous action (creates a new PR) or when something goes wrong.

**Autofix PR notification (`#ct-team`):**
> CT opened autofix PR #420 · High confidence
> Fixes: HS256 fallback removal in auth.ts · Target: feature/jwt-auth · Confidence: 94%
> [Review PR] [Merge] [Dismiss]

---

### 17.4 SCA (Supply Chain Analysis)

| CVE / Event | CVSS | Priority | Slack action |
|---|---|---|---|
| New critical CVE in dependency | ≥ 9.0 | P0 | Immediate DM to dev + channel tag + create ticket |
| New high CVE in dependency | 7.0–8.9 | P1 | Channel notification + create ticket (batched if multiple) |
| New medium CVE in dependency | 4.0–6.9 | P2 | Daily digest only |
| New low CVE in dependency | < 4.0 | P3 | Weekly digest only |
| Package trust score decreased | N/A | P2 | Daily digest: 'X packages have lower trust scores' |
| Package added to blocklist | N/A | P0 | Immediate DM if dev has that package in code |
| Dependency upgraded (CVE resolved) | N/A | P3 | Silent — dashboard only |

**Critical CVE DM example:**
> Critical CVE in your dependencies · CVSS 9.8
> CVE-2026-12345 in jsonwebtoken@8.5.1 · RCE vulnerability · Repos: backend-api, auth-service
> Fix: upgrade to jsonwebtoken@9.0.0
> [Fix now] [View CVE]

**Daily digest (`#ct-digest`) for medium CVEs:**
> SCA Update — May 28
> lodash@4.17.20 — 2 medium — Max CVSS 6.4
> axios@0.21.1 — 1 medium — Max CVSS 5.9
> [View all]

---

### 17.5 Governance Events

| Event | Priority | Slack action | Audience |
|---|---|---|---|
| Allow verdict (routine) | P3 | Silent always | Nobody |
| Warn verdict | P2 | Batched into end-of-session summary (if ≥1 in session) | Developer only (DM) |
| Block verdict (first in session) | P0 | Immediate DM + channel notification | Developer + team channel |
| Block verdict (repeat same policy) | P1 | DM only (no channel re-flood) | Developer DM only |
| Session ends with 0 governance events | P3 | Silent | Nobody |
| Session summary (≥1 warn, 0 blocks) | P1 | End-of-session DM: 'Session summary: 3 warns' | Developer only |
| Daily: 3+ blocks across team | P0 | Channel escalation to security lead | Security lead |

CT produces ~80–90% allow verdicts per day. None of these ever generate a Slack message. This alone reduces Slack volume by 10×.

**End-of-session warn summary (DM, not channel):**
> Session summary — feat/jwt-auth
> 14 Prompts · Effectiveness 91 · 3 Warns
> 3 governance warnings this session — all JWT-related patterns. Review before PR.
> [View Session] [View Warns]

---

### 17.6 User Notification Preferences

Per-developer configurable. Mandatory events (set by admin) cannot be disabled.

| Event type | Channel | DM | Preference |
|---|---|---|---|
| Governance blocks | Always | Always | Mandatory (admin-locked) |
| PR analysis — escalated | Always | Always | Mandatory (admin-locked) |
| PR analysis — review | On | Off | User configured |
| PR analysis — approve | Off | Off | Silent default |
| Session warn summary | Off | On | User configured |
| Daily digest | On | Off | On by default |
| SCA critical | Always | Always | Mandatory (admin-locked) |
| SCA medium/low | Off | Off | Digest only |

---

*Generated from: CT Surface Ideas · CT Competitive Flows · CT 5 Per Workflow · CT App Signal · May 29, 2026*
