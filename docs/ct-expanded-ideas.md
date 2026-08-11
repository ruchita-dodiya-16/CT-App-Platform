# CognitivTrust — Expanded Surface Ideas

> New creative ideas for surfacing CT values across 8 workflow surfaces. Each idea targets stickiness — meaning developers and leads would notice and rely on it daily, not just during incidents.

---

## 1. IDE (Cursor / VS Code / Claude Code / Windsurf)

### 1.1 Trust-Gated Autocomplete Hints
**What:** When CT detects a low-trust code suggestion (e.g., AI-generated snippet touching auth, secrets, or a flagged dependency), the autocomplete ghost text is annotated with a subtle amber underline and a micro-badge (`⚠ CT:warn`) visible inline before the developer accepts.
**When:** Triggered the moment a suggestion is rendered, before any keypress to accept.
**Why:** Developers make micro-decisions dozens of times per hour — surfacing governance at the moment of suggestion acceptance means zero context-switching.
**Stickiness:** The inline annotation is the last thing a developer sees before pressing Tab — it becomes part of their natural accept/reject rhythm every single session.

---

### 1.2 Dependency Trust Sneak Peek on Import
**What:** When a developer types an `import` or `require` statement, a hover-tooltip appears within 300ms showing the dependency's SCA trust score, CVE count, and last audit date sourced from CT's supply chain analysis.
**When:** Triggered on any new import line completion (not on existing, already-reviewed imports).
**Why:** Dependency decisions happen during coding, not at PR time — catching a low-trust package before it propagates to 12 files saves hours of cleanup.
**Stickiness:** It turns every import into a two-second security decision, making CT the developer's default "should I use this?" gut-check.

---

### 1.3 AI Attribution Ghost Counter
**What:** A floating counter in the top-right corner of the editor window shows live `AI: 34% of this file` as the developer writes. It updates in real-time as lines are added or deleted, with a color shift (green → amber → red) when AI attribution crosses configurable thresholds.
**When:** Active whenever a file is open and has been modified in the current session; resets on file close.
**Why:** Teams care about code ownership and auditability — this makes AI attribution visceral and immediate rather than a post-hoc PR metric.
**Stickiness:** It's always visible, like a word count; developers naturally try to keep their ownership percentage intentional rather than accidental.

---

### 1.4 Session COGS Ticker
**What:** A small "running tab" widget in the IDE footer (next to the existing Session Health Bar) shows the live dollar cost of CT governance for the current session — e.g., `CT cost: $0.023`. It expands on click to break down cost by policy evaluations, SCA scans, and threat model lookups.
**When:** Updates every 30 seconds during an active session.
**Why:** Engineering leaders want to tie governance spend to developer productivity; developers become cost-aware collaborators rather than passive consumers of tooling.
**Stickiness:** Curiosity — developers will check their session cost the same way they check a battery percentage, and the expandable breakdown is genuinely interesting.

---

### 1.5 Inline Verdict Replay (History Lens)
**What:** A keyboard shortcut (`Cmd+Shift+CT`) opens a slim overlay panel showing the last 10 CT verdicts issued in the current session — each with the prompt fragment, verdict (Allow/Warn/Block), the triggered policy name, and a one-click "explain why" that calls CT's reasoning API and shows a plain-English sentence.
**When:** On-demand, developer-invoked; no automatic pop-ups.
**Why:** Developers often wonder "why did CT flag that?" after the fact; giving them a lightweight audit trail inside the IDE closes the feedback loop without forcing them to open a dashboard.
**Stickiness:** The "explain why" button trains developer intuition over time — they start anticipating CT verdicts and writing better prompts proactively.

---

### 1.6 Trust Score Delta Nudge at Commit
**What:** At the moment a developer stages files for commit (detected via the SCM panel or pre-commit hook), CT shows a non-blocking toast: `Your Trust Score: 87 → 91 (+4 this session)` or `↓3 — 2 Warn verdicts accepted without review`. It includes a micro-link to the session summary.
**When:** Triggered when files are staged (git add) or the commit dialog is opened.
**Why:** Trust score changes are currently invisible until someone checks a dashboard; making the delta visible at commit time ties behavior to consequence in real-time.
**Stickiness:** Developers are inherently score-motivated — a +4 after a clean session feels like a small win, reinforcing good practices without surveillance framing.

---

## 2. GitHub / Azure DevOps PRs

### 2.1 AI Attribution Diff Overlay
**What:** A toggle button in the PR diff view (`Show AI Attribution`) color-codes each line by its CT-determined origin: human-authored (transparent), AI-suggested and accepted without modification (blue tint), AI-suggested and edited (light blue). Hovering any blue line shows which session and which model generated it.
**When:** Available on any PR where CT has session data for the author; the toggle is off by default to avoid visual noise.
**Why:** Reviewers need to know whether they're reviewing human reasoning or AI output — the review strategy is different for each.
**Stickiness:** Senior engineers will turn this on for every security-sensitive PR; it becomes a reviewer's default calibration tool.

---

### 2.2 Dependency Delta Card
**What:** A CT-generated PR comment (posted as a check, not a bot comment) appears as a collapsible card titled "Supply Chain Delta" listing only the net-new dependencies introduced in the PR — each with trust score, CVE count, and a recommended action (Accept / Review / Replace).
**When:** Posted automatically when a PR is opened or a new commit is pushed that modifies lock files (`package-lock.json`, `requirements.txt`, `go.sum`, etc.).
**Why:** SCA results are typically buried in CI logs; surfacing only the delta (what's new in this PR) makes the signal-to-noise ratio infinitely better for reviewers.
**Stickiness:** Lock file changes are boring to review manually — this card makes a tedious task a 10-second decision, so reviewers will come to depend on it.

---

### 2.3 Policy Coverage Heatmap Comment
**What:** CT posts a comment with a mini-table showing which CT policies were evaluated for this PR, how many prompts triggered each policy, and whether any were overridden by the developer. Policies with zero verdicts show as grey; active ones show with verdict counts.
**When:** Posted once when a PR moves to "Ready for Review" (not on draft PRs).
**Why:** Reviewers and compliance officers can see at a glance that governance ran and what it caught — this is audit evidence in context, not in a separate portal.
**Stickiness:** For regulated teams, this comment becomes the compliance checkbox they look for before approving — CT becomes load-bearing in the review workflow.

---

### 2.4 Trust Score Impact Preview
**What:** A CT status check labeled "Developer Trust Impact" shows the predicted change to the author's trust score if the PR is merged as-is: `+2 (Clean AI usage)` or `−5 (3 unreviewed Block overrides)`. Clicking through shows the contributing factors.
**When:** Computed and posted as a GitHub/ADO status check when the PR is opened; updates on each new push.
**Why:** Trust score consequences are currently opaque until post-merge; showing the preview gives authors agency to clean up their AI usage before merge rather than after.
**Stickiness:** Authors will check this the same way they check CI status — it's a number they want to be green before hitting merge.

---

### 2.5 Session Effectiveness Comparison
**What:** A CT sidebar widget (rendered via GitHub's PR Checks sidebar) shows the author's session effectiveness score for the sessions that produced this PR's code, benchmarked against team median. Displayed as a simple bar: `Your sessions: 78 / Team median: 71`.
**When:** Available in the PR sidebar for any PR with associated CT session data.
**Why:** Team leads want to spot developers who may need coaching; developers want to know where they stand — this makes effectiveness visible without requiring a dashboard visit.
**Stickiness:** Benchmarking against team median triggers healthy peer comparison; developers will check it every PR the same way they check their code coverage percentage.

---

### 2.6 COGS Breakdown per PR
**What:** A collapsible CT comment shows the total governance cost incurred to produce the PR's AI-assisted code: policy evaluations, SCA scans, threat model calls, broken down in a mini-table with a total (`CT governance cost for this PR: $0.18`).
**When:** Posted when the PR is merged (or on request via `/ct cost` comment command).
**Why:** FinOps and engineering leadership want to tie CT spend to shipping — this makes COGS per feature visible and comparable across PRs.
**Stickiness:** After a few PRs, leads will start comparing COGS against PR complexity and flagging outliers — CT becomes part of the cost conversation, not just the security conversation.

---

## 3. Slack

### 3.1 Personal Trust Score Weekly Card
**What:** Every Monday morning, CT sends each developer a private Slack DM with a card showing their trust score trend over the past 7 days (sparkline), top contributing factor (positive or negative), and a single recommended action for the week (e.g., "Review 3 accepted Warn verdicts in session #42").
**When:** Automated weekly DM, Monday 9 AM in the developer's timezone.
**Why:** Trust score changes are currently invisible until someone proactively checks a dashboard; a weekly personal DM makes governance self-improvement feel like a coaching relationship, not monitoring.
**Stickiness:** Developers will open the Monday DM the same way they check their weekend Wordle streak — it's personal, it's brief, and it tells them one thing to improve.

---

### 3.2 Sprint AI Attribution Summary
**What:** At the end of each sprint (or Friday afternoon), CT posts a message in the team's engineering channel showing a per-developer breakdown of AI attribution for the week's merged PRs: `@alice: 42% AI | @bob: 17% AI | @carol: 61% AI`. Clicking a name opens the AIBOM for that week.
**When:** Triggered by sprint end date (configurable) or on a weekly schedule; posted to the team channel, not individual DMs.
**Why:** Attribution is a team-level concern for code ownership and compliance; this surfaces it in the natural team communication channel without requiring a separate tool visit.
**Stickiness:** The public nature of the breakdown creates gentle peer accountability — teams will reference it in retrospectives and sprint planning.

---

### 3.3 Policy Override Digest
**What:** A daily channel message (posted to a dedicated `#ct-governance` channel) summarizing all Block verdicts that were overridden by developers in the past 24 hours — who overrode, what policy, and a link to the session context. Security leads can react with `🔍` to trigger a deeper review workflow.
**When:** Posted at a configurable time each day (default: 8 AM); only posts if there were overrides in the past 24 hours.
**Why:** Block overrides are the highest-risk governance events; surfacing them daily in Slack means security leads don't need to log into a portal to stay informed.
**Stickiness:** Security leads will make this channel their morning routine — it's the one signal that requires human judgment and direct action.

---

### 3.4 Dependency Vulnerability Spike Alert
**What:** When CT detects a newly disclosed CVE that affects a dependency already present in one or more team repos, it sends an alert to the team channel: `⚠ New CVE in lodash (CVE-2026-XXXX, CVSS 8.1) — affects 3 of your repos. 2 have open PRs that touch this dep.` with direct links to the affected repos and PRs.
**When:** Triggered within minutes of CT's SCA engine ingesting a new CVE feed entry that matches the team's dependency graph.
**Why:** CVE triage currently requires someone to run a scan — this inverts the model so the team is notified the moment a new risk enters their supply chain.
**Stickiness:** This is the alert that saves teams from a 2 AM incident page — once it prevents one real incident, the channel becomes unmutable.

---

### 3.5 Session Effectiveness Leaderboard (Opt-in)
**What:** An opt-in weekly Slack message posts a team leaderboard of session effectiveness scores for the week — anonymized by default (showing rank, not name) with opt-in to show names. Includes a note on what drove the top scorer's high score (e.g., "Low warn rate, high prompt specificity").
**When:** Posted Friday afternoon; only visible to team members who have opted in via a `/ct leaderboard join` command.
**Why:** Gamification of effectiveness encourages developers to be more intentional about how they use AI assistance — the opt-in mechanic respects autonomy.
**Stickiness:** The leaderboard is the Friday ritual that makes CT feel like a game rather than a tool — developers will check their rank before logging off.

---

### 3.6 COGS Budget Pulse
**What:** A monthly Slack message to the `#engineering-ops` channel shows the team's CT governance spend for the month vs. budget, broken down by cost category (policy evals, SCA, threat model). A simple progress bar shows `$142 / $200 budget used` with a forecast for end-of-month.
**When:** Posted on the 1st and 15th of each month; also triggered if spend exceeds 80% of budget at any point.
**Why:** Engineering managers need to track CT COGS as a line item; surfacing it in Slack means it reaches the right person without requiring dashboard access.
**Stickiness:** Budget watchers will pin this message and reference it in leadership syncs — CT becomes a cost management tool, not just a security tool.

---

## 4. Microsoft Teams

### 4.1 CT Governance Summary in Meeting Chat
**What:** When a PR review meeting or sprint planning meeting starts in Teams (detected via calendar integration), CT auto-posts a pre-populated summary card in the meeting chat showing the risk scores of all PRs on the agenda, the team's current average trust score, and any open Block overrides.
**When:** Triggered when a Teams meeting starts that has a title matching patterns like "PR review", "sprint planning", or "code review" (configurable regex).
**Why:** Meeting participants currently have to switch to GitHub/Jira to pull up context — CT delivers it into the meeting channel before the first screen share.
**Stickiness:** Leads will come to expect the card before every review meeting; its absence would feel like missing a briefing document.

---

### 4.2 Developer Trust Score Adaptive Card
**What:** Managers and leads can send a `/ct trust @developer` slash command in any Teams chat to pull up an Adaptive Card showing that developer's current trust score, 30-day trend, top positive/negative contributing behaviors, and recommended coaching actions — all formatted as a Teams Adaptive Card with expandable sections.
**When:** On-demand, invoked by any user with the appropriate CT role; the card is visible only to the requester by default, or posted to the chat with explicit `--share` flag.
**Why:** 1:1 coaching conversations currently lack objective data on AI usage patterns; this gives managers a factual, behavior-based starting point.
**Stickiness:** Managers will run this before every engineering 1:1 — it becomes the opening data point of every coaching conversation.

---

### 4.3 PR Risk Digest in Team Channel
**What:** A scheduled Teams channel message (posted to the team's engineering channel daily) lists all open PRs with a CT risk score above a configurable threshold, sorted by risk score descending. Each PR entry shows: title, author, risk score, primary risk factor, and an "Assign Reviewer" button that opens the PR in a browser tab.
**When:** Posted every morning at 9 AM; suppressed on weekends if configured.
**Why:** High-risk PRs can sit unreviewed for days because reviewers don't know which ones need priority attention — CT makes triage automatic.
**Stickiness:** Senior engineers will use this as their morning review queue instead of manually checking GitHub/ADO — it saves 5-10 minutes of triage every day.

---

### 4.4 Compliance Evidence Request Workflow
**What:** A Teams bot command `/ct compliance [audit-id]` initiates a workflow where CT compiles a compliance evidence package (policy verdicts, override logs, session effectiveness summaries, AI attribution reports) for a specified date range and posts a download link back to the Teams chat. The bot also notifies the requester when the package is ready if compilation takes >30 seconds.
**When:** On-demand, triggered by compliance officers, security leads, or managers with appropriate CT permissions.
**Why:** Compliance evidence collection is currently a manual, multi-tool process that takes hours; CT can automate it to a single command.
**Stickiness:** The first time an audit request is answered in 2 minutes instead of 2 days, this command becomes the standard first response to any audit inquiry.

---

### 4.5 Real-Time Session Anomaly Alert to Manager
**What:** When CT detects an anomalous session pattern for a developer — e.g., a sudden spike in Block overrides, an unusually high AI attribution rate, or a session effectiveness score drop of >20 points — it sends a private Teams message to that developer's direct manager with a brief summary and a "View Session" link.
**When:** Triggered in real-time during an active session when anomaly thresholds are crossed; not sent for minor fluctuations.
**Why:** Managers currently have no visibility into session-level anomalies until they manifest as PR problems — proactive alerting allows coaching before code ships.
**Stickiness:** Once a manager catches a real issue early via this alert, they'll keep Teams notifications enabled permanently — the signal-to-noise ratio needs to be tight, but when it's right, it's irreplaceable.

---

### 4.6 COGS vs. Productivity Insight Card
**What:** A monthly Teams message to engineering leadership channels presents a CT Adaptive Card comparing governance cost (COGS) against a productivity proxy (PRs merged, session effectiveness scores) across teams. Rendered as a simple 2x2 table: Team | COGS | PRs Merged | Effectiveness Score.
**When:** Posted on the first business day of each month.
**Why:** Leadership needs to justify CT ROI — this card makes the cost-vs-value equation explicit and discussable in leadership channels.
**Stickiness:** CFOs and VPs of Engineering will forward this card to finance every month; it becomes the CT ROI receipt.

---

## 5. Linear

### 5.1 AI Effort Estimate Annotation
**What:** When an issue is moved to "In Progress" and the assigned developer has CT session data for that issue (matched by branch name or issue reference in commits), CT adds a comment to the Linear issue showing the current AI attribution percentage and session effectiveness score for work done so far: `CT: 38% AI-assisted | Session effectiveness: 74`.
**When:** Updated automatically each time CT detects a commit linked to the Linear issue (via branch naming conventions or commit message parsing).
**Why:** Estimation and retrospectives suffer from not knowing how much of a task's effort was AI-assisted; this makes it measurable at the issue level.
**Stickiness:** Teams will use this data in sprint retrospectives to calibrate their velocity estimates — it becomes a permanent part of issue history.

---

### 5.2 Security Policy Checklist in Issue Description
**What:** When a Linear issue is tagged with labels like `backend`, `auth`, `payments`, or `infrastructure`, CT automatically inserts a collapsible "CT Governance Checklist" section in the issue description listing the CT policies that will be evaluated for code produced for this issue. Each checklist item links to the policy definition.
**When:** Triggered when issue labels are applied (on creation or label update); idempotent (won't duplicate if already present).
**Why:** Developers benefit from knowing upfront which policies apply to their work — it reduces surprise Block verdicts mid-session and promotes intentional AI usage.
**Stickiness:** Developers will read the checklist at issue start the same way they read acceptance criteria — it becomes a pre-flight check.

---

### 5.3 Trust Score Impact on Issue Completion
**What:** When a developer marks an issue as "Done," CT posts a summary comment: `Session summary: 3 prompts evaluated | 0 Blocks | 1 Warn (reviewed) | Trust score impact: +2 | AI attribution: 29%`. A thumbs-up/thumbs-down reaction from the developer acknowledges the summary.
**When:** Triggered on issue status change to "Done" or equivalent.
**Why:** Closing an issue is a moment of reflection — attaching CT's session summary to that moment creates a natural feedback loop between development behavior and work completion.
**Stickiness:** Developers will glance at the summary the same way they check a build status before closing a ticket — it's a satisfying "clean close."

---

### 5.4 Sprint Dependency Risk Radar
**What:** When a sprint is created or issues are added to a sprint in Linear, CT posts a comment in the sprint "cycle" view listing any dependencies introduced by the sprint's issues that have trust scores below a threshold or active CVEs. Rendered as a compact list with risk icons.
**When:** Triggered when a sprint/cycle is populated (on creation or when issues are added); also re-triggered when new CVEs are published that match sprint dependencies.
**Why:** Sprint planning rarely includes dependency risk analysis — CT makes it a zero-effort step by surfacing it automatically at planning time.
**Stickiness:** Team leads will use this as a pre-sprint risk checkpoint — it catches supply chain problems before the sprint starts rather than mid-sprint.

---

### 5.5 Governance Cost per Issue
**What:** CT adds a custom field to each Linear issue (via the Linear API) showing the accumulated CT governance cost for that issue: `CT cost: $0.04`. This field is visible in issue list views and can be used in Linear filters and reports.
**When:** Updated in real-time as CT processes prompts and scans linked to the issue; shown as `$0.00` until any CT activity is recorded.
**Why:** Product managers and engineering leads want to understand the cost of governance per feature — this surfaces it at the granularity they already work in.
**Stickiness:** Once teams can sort their backlog by CT cost, they'll use it to identify disproportionately expensive work items for process improvement.

---

### 5.6 PR Risk Score Linked Back to Issue
**What:** When a PR linked to a Linear issue is opened, CT updates the Linear issue with the PR's CT risk score as a custom property and posts a brief comment: `Linked PR #142 — CT Risk Score: 68 (Medium) | Primary factor: 2 unreviewed AI-generated auth changes`. The issue status auto-transitions to a `Pending Security Review` state if the risk score exceeds a team-configured threshold.
**When:** Triggered when a PR is opened with a Linear issue reference in the branch name or PR description.
**Why:** Risk information lives in GitHub/ADO, but the work tracking happens in Linear — CT bridges the gap so leads don't have to switch tools to assess PR risk.
**Stickiness:** Leads triaging the sprint board will see risk scores inline in the issue list — CT becomes part of the daily standup data layer.

---

## 6. Jira

### 6.1 CT Security Score Custom Field
**What:** CT provisions a custom Jira field `CT Security Score` (0–100) on issues in configured projects. The score is computed from the CT verdicts, AI attribution, and SCA results associated with the issue's linked PRs and sessions. It appears in issue list views, board cards, and dashboards.
**When:** Populated automatically when CT session or PR data is linked to a Jira issue; updated on each new linked commit or PR.
**Why:** Jira dashboards drive engineering leadership reporting — embedding a CT score as a native field means it appears in every existing report and filter without new tooling.
**Stickiness:** Once it appears in the Jira backlog view, leads will sort by it and filter on it — it becomes a first-class backlog attribute.

---

### 6.2 Automated Governance Subtask on Epic
**What:** When a Jira Epic is created (or transitioned to "In Progress") in a project with CT enabled, CT automatically creates a child issue: `[CT] Governance Review — Epic #XYZ` with a checklist of governance milestones: SCA baseline completed, threat model reviewed, AI attribution within policy, compliance evidence exported. This subtask is auto-assigned to the security lead.
**When:** Triggered on Epic creation or first "In Progress" transition in CT-enabled projects.
**Why:** Security review is often an afterthought added at the end of an epic — creating it as a subtask at the start makes governance a continuous parallel workstream.
**Stickiness:** Security leads will monitor their "CT Governance Review" subtask queue daily — it becomes their primary Jira workflow for tracking active epics.

---

### 6.3 Compliance Evidence Attachment on Ticket Close
**What:** When a Jira issue with linked CT activity is closed, CT generates a compact PDF evidence report (policy verdicts, AI attribution, SCA results) and attaches it directly to the Jira ticket. A comment notifies the assignee: `CT compliance evidence attached — 3 policies evaluated, 0 violations.`
**When:** Triggered on issue status transition to "Done" or "Closed" in CT-enabled projects.
**Why:** Compliance auditors often request evidence tied to specific Jira tickets — having it auto-attached eliminates the manual evidence collection step during audits.
**Stickiness:** The first time an auditor asks for evidence and it's already attached to the ticket, the team will never turn this feature off.

---

### 6.4 Velocity vs. Governance Quality Dashboard Gadget
**What:** A CT-provided Jira Dashboard gadget (installable via Atlassian Forge) displays a team-level chart: story points completed per sprint (velocity) vs. average CT session effectiveness score for that sprint. Two lines, one chart. Updated after each sprint.
**When:** Rendered live on the Jira dashboard; data updates on sprint completion.
**Why:** Leaders want to know if moving fast correlates with moving carelessly — this chart makes the velocity/quality tradeoff visible without a separate analytics tool.
**Stickiness:** This gadget will become a fixture on every engineering manager's Jira dashboard — it's the question they're already asking, answered automatically.

---

### 6.5 Developer Trust Score in Jira Assignee Profile
**What:** CT enriches the Jira assignee display (via a Forge app) to show a small trust score badge next to the developer's avatar on issue detail pages: `Alex Chen ● Trust: 84`. Hovering the badge shows a tooltip with the 30-day trend and top contributing factor.
**When:** Displayed passively on any issue assigned to a developer with a CT trust score; no action required.
**Why:** When assigning high-risk issues, leads want to know if the assignee has a strong AI governance track record — this surfaces it without requiring a separate portal visit.
**Stickiness:** Leads will naturally glance at the badge when reassigning tickets during sprint planning — CT becomes part of the assignment decision, not just the review decision.

---

### 6.6 SCA Alert as Jira Bug Ticket
**What:** When CT's SCA engine detects a new critical CVE affecting a dependency used in a team's active codebase, it auto-creates a Jira bug ticket with severity `Critical` or `High` (mapped from CVSS), pre-populated with the affected repos, suggested fix version, and CT's dependency trust score. It links to all open issues that touch the affected dependency.
**When:** Triggered within minutes of CT ingesting a new CVE that matches the team's dependency graph; de-duplicated so the same CVE doesn't create multiple tickets.
**Why:** CVE response currently requires manual scan-run-to-ticket workflows; auto-creation means the work item exists before anyone has even noticed the CVE.
**Stickiness:** Security engineers will set up Jira notification rules for these auto-created tickets — CT becomes the first responder in their CVE triage process.

---

## 7. Notion

### 7.1 CT-Generated Session Retrospective Page
**What:** At the end of each development session, CT auto-creates (or updates) a Notion page in a designated "CT Session Logs" database with a structured retrospective: session date, developer, effectiveness score, prompt count, verdicts breakdown, AI attribution %, top flagged policy, and a CT-generated plain-English summary of the session's governance highlights. The page is private by default with a share option.
**When:** Triggered when CT detects session end (IDE closed or idle >30 minutes); creates a new page entry in the team's CT database.
**Why:** Teams doing AI engineering retrospectives have no structured session data to reference — CT produces it automatically in a format that Notion users already know how to work with.
**Stickiness:** Developers will use these pages in weekly retrospectives and 1:1s — it becomes the canonical record of AI-assisted development quality over time.

---

### 7.2 Live Trust Score Callout in Team Wiki
**What:** A CT Notion integration allows teams to embed a dynamic callout block in any Notion page (e.g., team home page, engineering handbook) that shows the team's current average trust score and session effectiveness score, updated in near-real-time via Notion's API. The block looks like: `🛡 CT Team Health: Trust 83 | Effectiveness 74 | Last updated: 2 min ago`.
**When:** Block is embedded manually by an admin; data refreshes automatically via CT's Notion webhook every 5 minutes.
**Why:** Team wikis are reference points that developers visit frequently — embedding live CT data here makes governance metrics ambient rather than dashboard-gated.
**Stickiness:** The block becomes a passive status indicator on the team home page — developers glance at it the same way they'd check a deployment status badge on a README.

---

### 7.3 Automated Threat Model Page Updates
**What:** When CT detects a significant threat model delta (new attack surface, modified trust boundary, or new dependency chain) from a merged PR, it appends a dated update block to the project's Notion threat model page: `[May 29, 2026] PR #142 added an unauthenticated endpoint to /api/webhooks — threat model updated: new entry-point risk added (STRIDE: Spoofing).`
**When:** Triggered on PR merge when CT's threat model delta score exceeds a configurable threshold.
**Why:** Threat model pages in Notion quickly go stale — CT makes them living documents by appending updates automatically from real code changes.
**Stickiness:** Security engineers will subscribe to Notion page change notifications for the threat model page — CT-driven updates make it the most up-to-date security doc in the knowledge base.

---

### 7.4 Policy Changelog Auto-Documentation
**What:** When a CT governance policy is updated, created, or deprecated by an admin, CT automatically appends a formatted changelog entry to a designated Notion page (`CT Policy Changelog`): the policy name, what changed, who changed it, and the effective date. Each entry links to the full policy definition in the CT admin portal.
**When:** Triggered by any policy modification event in the CT admin console.
**Why:** Teams need to know when the rules change — auto-documenting policy changes in Notion creates a shared, searchable audit trail that developers can reference when a verdict surprises them.
**Stickiness:** Developers experiencing unexpected verdicts will check the policy changelog as their first troubleshooting step — CT becomes self-documenting.

---

### 7.5 AI Attribution Report as Notion Database Entry
**What:** After each sprint or release cycle, CT creates a Notion database entry in the team's "Engineering Reports" database summarizing AI attribution metrics: total AI-generated lines merged, per-developer breakdown, top AI-used files, and a trend comparison vs. the previous sprint. Each entry is tagged with the sprint name for easy filtering.
**When:** Auto-created at sprint end (synced from Linear/Jira sprint dates) or on manual trigger via CT admin.
**Why:** AI attribution data is currently only accessible via CT's own dashboard — bringing it into Notion meets teams where they already do retrospective documentation.
**Stickiness:** Engineering managers will include the Notion database view in their sprint retrospective template — CT attribution data becomes a standard retro artifact.

---

### 7.6 Security Finding Knowledge Base Auto-Population
**What:** When CT issues a Block verdict or a high-severity Warn verdict, it checks if the triggered policy has an existing Notion page in the team's security knowledge base. If not, CT creates one with: the policy name, a plain-English explanation, example triggering prompts (anonymized), recommended developer responses, and links to related Jira tickets or PRs. If the page exists, it adds a new "Recent Triggers" entry.
**When:** Triggered on Block/high-severity Warn verdicts; de-duplicated so common policies don't generate noise.
**Why:** Developers don't know why policies exist or how to avoid triggering them — this transforms every governance event into a teachable, searchable knowledge base entry.
**Stickiness:** Developers will search the knowledge base before starting work on security-sensitive features — CT becomes the team's institutional security memory.

---

## 8. Confluence

### 8.1 CT Sprint Security Report as Confluence Page
**What:** At the end of each sprint, CT auto-creates a structured Confluence page in the team's space titled `[Sprint N] CT Security Report` with sections for: governance verdict summary, AI attribution breakdown, SCA delta, trust score changes, and a compliance readiness status. The page is formatted using Confluence macros (info panels, tables) for readability.
**When:** Auto-created on sprint end date (synced from Jira sprint data); linked from the sprint's Jira epic.
**Why:** Enterprise teams require sprint-level security documentation for compliance and change advisory board (CAB) reviews — CT generates it automatically instead of making engineers write it manually.
**Stickiness:** The CAB review template will link to this page by default — CT's report becomes the required security artifact for every production change.

---

### 8.2 Inline CT Risk Score on Architecture Decision Records
**What:** A CT Confluence macro (`{ct-risk-score}`) can be embedded in Architecture Decision Records (ADRs) and design documents. When rendered, it shows the current CT risk score for the component or repo referenced in the macro — live data pulled from CT's API. The macro accepts a `repo` or `component` parameter.
**When:** Displayed whenever the Confluence page is viewed; data refreshes on page load from CT's API.
**Why:** ADRs reference specific components — having live risk scores inline means reviewers see current security posture in context, not a stale snapshot from when the ADR was written.
**Stickiness:** Architects will add the macro to every new ADR as a standard section — CT data becomes a permanent, living part of design documentation.

---

### 8.3 Developer Onboarding CT Policy Briefing
**What:** When a new developer is added to a Confluence space (detected via user provisioning or a Jira project membership change), CT auto-creates a personal Confluence page for them titled `Your CT Governance Briefing — [Name]` listing the policies active for their team, example scenarios for each, their starting trust score baseline, and links to the CT session logs and knowledge base.
**When:** Triggered on new user provisioning in CT-enabled teams; the page is created in a personal or team onboarding space.
**Why:** New developers currently have no structured introduction to the team's CT policies — this closes the onboarding gap and reduces first-week Block surprises.
**Stickiness:** New developers will bookmark this page during onboarding week; it becomes their primary reference for understanding CT expectations on the team.

---

### 8.4 SCA Dependency Trust Registry Page
**What:** CT maintains a live Confluence page (auto-updated via the Confluence API) listing all third-party dependencies used across the team's repos, each with CT's current trust score, CVE count, last scan date, and a recommended status (Approved / Under Review / Flagged). The page is searchable and filterable by language, trust score, and CVE severity.
**When:** Updated automatically after each CT SCA scan (triggered by PRs and scheduled scans); the page always reflects the current state of the team's dependency landscape.
**Why:** Enterprise teams need a centralized, auditable dependency registry for compliance — CT generates and maintains it automatically instead of requiring manual catalog maintenance.
**Stickiness:** Security leads will bookmark this page as their dependency governance dashboard; new PRs that introduce flagged dependencies will be caught by developers who check here first.

---

### 8.5 COGS Executive Summary in Finance Space
**What:** CT auto-creates a monthly Confluence page in the team's Finance or FinOps space summarizing CT governance costs: total spend, cost-per-developer, cost-per-PR, cost-per-policy, and a trend chart vs. the previous 3 months. The page includes a one-paragraph CT-generated interpretation: `Governance costs increased 12% this month due to 3 new SCA-intensive PRs in the payments service.`
**When:** Auto-created on the first business day of each month.
**Why:** Governance tooling costs need to be reported to finance and leadership — CT makes this a zero-effort monthly deliverable instead of a manual reporting burden.
**Stickiness:** Finance teams will integrate this page into their monthly engineering cost reports — CT COGS becomes a standard line item in enterprise budget reviews.

---

### 8.6 Policy Audit Trail Space
**What:** CT maintains a dedicated Confluence space (`CT Audit Trail`) where every governance event of record is auto-logged as a structured page: Block verdicts with override details, policy changes, compliance evidence packages, and trust score anomaly events. Each page follows a standardized format and is tagged with developer, date, policy, and severity for cross-space search.
**When:** Populated in real-time as governance events occur; pages are immutable once created (enforced via Confluence page restrictions) to preserve audit integrity.
**Why:** Enterprise compliance requires an immutable, searchable audit trail across all governance activity — Confluence's search and permission model makes it a natural fit for this use case.
**Stickiness:** Compliance officers will use this space as their primary evidence source during audits — CT becomes the system of record for AI governance, not just a monitoring tool.

---

*Document generated: May 29, 2026*
*CognitivTrust Product/UX Research — Expanded Surface Ideas*
