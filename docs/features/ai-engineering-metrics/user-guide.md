# AI Engineering Metrics — User Guide

How to get value from the AI Engineering Metrics dashboard as an end user.

---

## Contents

1. [Who This Guide Is For](#1--who-this-guide-is-for)
2. [Getting Started](#2--getting-started)
3. [Dashboard Layout](#3--dashboard-layout)
4. [The AI Impact Banner](#4--the-ai-impact-banner)
5. [Dashboard Views (Tabs)](#5--dashboard-views-tabs)
6. [Period Selector and Auto-Refresh](#6--period-selector-and-auto-refresh)
7. [All 22 Widgets Explained](#7--all-22-widgets-explained)
8. [Customising Your Dashboard](#8--customising-your-dashboard)
9. [Role-Specific Walkthroughs](#9--role-specific-walkthroughs)
10. [Understanding the Data](#10--understanding-the-data)
11. [Frequently Asked Questions](#11--frequently-asked-questions)

---

## 1 · Who This Guide Is For

This guide is written for anyone who uses the AI Engineering Metrics dashboard — not developers building it. No coding knowledge required.

| Persona | Primary Goal |
|---------|-------------|
| **Engineering Manager** | Track feature-level AI usage, cycle time, and team efficiency |
| **VP Engineering** | Understand AI ROI, adoption trends, and code quality impact |
| **Developer** | See your own AI session productivity and acceptance rate |
| **CISO / Security Lead** | Identify AI-generated code quality and potential waste patterns |

---

## 2 · Getting Started

### Prerequisites

Before you can see data in the dashboard, two things must be in place:

1. **CognitivTrust IDE extension is installed** on at least one developer's machine and actively recording AI interactions.
2. **You have a CognitivTrust account** with access to your organisation.

### Logging In

1. Open a browser and go to `https://localhost` (or your deployed platform URL).
2. Click **Sign in** and enter your credentials.
3. On first login you will be taken through a short onboarding flow — complete it to reach your dashboard.

### Navigating to the Dashboard

After login, the left sidebar contains:

- **Dashboard** — main AI Engineering Metrics view
- **Settings** — API keys, team management, integrations

Click **Dashboard** to open the metrics view.

---

## 3 · Dashboard Layout

```
┌──────────────────────────────────────────────────────────────┐
│  Header: Logo · Nav · Period Selector · Auto-Refresh         │
├──────────────────────────────────────────────────────────────┤
│  AI Impact Banner (4 top-level KPIs — always visible)        │
├──────────────────────────────────────────────────────────────┤
│  View Tabs:  Engineering · Management · Security · Executive │
├──────────────────────────────────────────────────────────────┤
│                                                              │
│   Widget Grid (drag-and-drop layout, customisable)           │
│                                                              │
└──────────────────────────────────────────────────────────────┘
```

The page has three main zones:

- **AI Impact Banner** — always-on headline numbers at the top.
- **View Tabs** — four preset views, each with its own widget layout. Switch between them freely; your customisations per tab are saved individually.
- **Widget Grid** — the main workspace where all metric widgets live.

---

## 4 · The AI Impact Banner

The banner is pinned above the widget grid and shows four KPIs for the selected period.

| KPI | What It Means |
|-----|---------------|
| **AI Adoption** | Percentage of active developers who used an AI assistant at least once |
| **Time Saved** | Estimated developer hours saved based on tokens generated versus manual typing benchmarks |
| **Code Durability** | Percentage of AI-generated lines that survived to the next review cycle without being reverted or significantly reworked |
| **Waste Efficiency** | Inverse of the waste ratio — lower waste means the team is accepting and using more AI output productively |

These numbers update whenever you change the period selector.

---

## 5 · Dashboard Views (Tabs)

The dashboard ships with four pre-built views, each optimised for a different audience.

| View | Optimised For | Default Widgets Shown |
|------|--------------|----------------------|
| **Engineering** | Day-to-day eng team review | Acceptance Rate, Lead Time, Defect Rate, Code Turnover, Workflow Funnel, PR Lifecycle |
| **Management** | Weekly 1:1s and sprint reviews | Team Summary, Developer Spotlight, Task Usage, Impact Insights, Waste Patterns |
| **Security** | AI risk and code quality | Waste Report, Defect Rate, Code Attribution, AI Adoption Scorecard |
| **Executive** | Board and leadership reporting | Spend Trend, Cost Per Feature, Spend Breakdown, Impact Insights |

**Switching tabs** saves your position. Each tab has its own layout — changes to one tab do not affect another.

**First visit:** Each tab is seeded from a default template. After that, any customisation you make is saved to your personal layout.

---

## 6 · Period Selector and Auto-Refresh

### Period Selector

Located in the top-right area of the header. Three options:

| Option | Data Range |
|--------|-----------|
| **7d** | Last 7 days |
| **30d** | Last 30 days (default) |
| **90d** | Last 90 days |

Changing the period updates every widget and the AI Impact Banner simultaneously.

### Auto-Refresh

Next to the period selector, set how often the dashboard polls for new data:

| Interval | Use Case |
|----------|---------|
| **Off** | Reviewing historical data, no live updates needed |
| **15s** | Live monitoring during active development |
| **30s** | Active workday monitoring |
| **1m** | Background tab, moderate frequency |
| **2m** | Low-priority background refresh |

---

## 7 · All 22 Widgets Explained

### Productivity Widgets

#### Acceptance Rate
Shows the percentage of AI-generated code suggestions that were accepted (kept) by developers versus rejected or discarded.

- **Good signal:** Rising acceptance rate indicates developers trust AI output.
- **Concern signal:** Very high acceptance (>95%) without rising code quality metrics may indicate rubber-stamping.

#### Lead Time
Tracks the time from the first AI interaction on a feature branch to the PR being merged. Broken into Pre-PR and Post-PR phases.

- **Pre-PR:** AI activity before the pull request was opened (core development).
- **Post-PR:** AI activity after opening (review fixes, CI resolution, docs).

#### Workflow Funnel
Visualises the conversion of AI sessions through stages: Initiated → In-Progress → Completed → Merged.

#### AI Adoption Scorecard
A per-team breakdown of how many developers are actively using AI tools. Shows adoption percentage, trend direction, and comparison to the org average.

---

### Cost Widgets

#### Spend Trend
Line chart of daily or weekly AI spend (USD) broken down by model. Helps identify cost spikes and model usage shifts.

#### Cost Per Feature
Compares the AI spend attributed to each feature tag or project. Useful for understanding which initiatives are driving AI costs.

#### Spend Breakdown
Donut/pie chart of total spend by model. Reveals concentration risk (e.g. over-reliance on a single expensive model).

---

### Quality Widgets

#### Defect Rate
Percentage of merged PRs that were associated with post-merge bug reports or reverts. Lower is better.

#### Code Turnover
Measures how much of the AI-generated code was subsequently replaced or deleted within the same sprint/period. High turnover suggests low-quality output.

#### Waste Report
Aggregated waste patterns: repeated prompts, abandoned sessions, rejected suggestions, and inefficient context usage. Grouped by pattern type.

#### Waste Pattern Card
A summary card for the most prominent single waste pattern in the selected period, with an inline explanation.

---

### Delivery Widgets

#### PR Lifecycle Compare
Side-by-side comparison of PR cycle time for AI-assisted versus non-AI-assisted pull requests. Highlights the velocity delta.

#### PR Lineage Chain
Visual chain showing how one PR's changes influenced subsequent PRs in the same feature or fix branch sequence.

#### Review Time
Average time a PR spent in the review stage. Broken out by reviewer load and AI-generated annotation presence.

---

### Efficiency Widgets

#### Impact Insights
A curated set of AI-generated insight cards summarising notable efficiency patterns — positive and negative — detected in the period.

#### Task Usage
Breakdown of AI tool usage by task type: code generation, debugging, refactoring, testing, documentation, etc.

---

### Team Widgets

#### Team Summary
Org-level aggregate: total sessions, total cost, tokens used, unique developers, and top work categories — for the whole selected period.

#### Developer Spotlight
Leaderboard of individual developers ranked by AI usage, acceptance rate, or efficiency score. Metric used is configurable.

---

### Activity Widgets

#### Code Attribution
Shows which code files and commits have AI-generated content and the percentage of attributed lines. Useful for auditing AI code coverage per repository.

---

### PR Widgets

#### PR Lifecycle Compare *(also listed under Delivery)*
See above.

#### PR Lineage Chain *(also listed under Delivery)*
See above.

---

### AI Summary Widgets

#### AI Adoption Scorecard *(also listed under Productivity)*
See above.

---

## 8 · Customising Your Dashboard

### Entering Edit Mode

Click the **Customise** button (pencil icon) in the top-right area of the widget grid. The grid enters edit mode and a toolbar appears.

### Adding Widgets

1. In edit mode, click **Add Widget** in the toolbar.
2. A widget catalogue panel opens on the right.
3. Browse by category or search by name.
4. Click a widget to add it to the bottom of the current tab's grid.

### Removing Widgets

In edit mode, each widget shows an **×** icon in the top-right corner. Click it to remove the widget from the current tab. The widget is not deleted — it can be added back from the catalogue at any time.

### Reordering Widgets

In edit mode, drag a widget by its title bar to reorder it within the grid.

### Saving Changes

Click **Save Layout** in the edit mode toolbar. Your layout is saved per-tab and persists across sessions and devices (it is stored server-side under your user preferences).

### Resetting to Default

Click **Reset to Default** in the edit mode toolbar. This restores the current tab to the default template layout. **This action cannot be undone.**

---

## 9 · Role-Specific Walkthroughs

### Engineering Manager: Weekly Team Review

1. Open the **Management** tab.
2. Set period to **30d**.
3. Check the **AI Impact Banner** for adoption and time-saved trends.
4. Open **Team Summary** — review total sessions and cost versus last period.
5. Open **Developer Spotlight** — identify team members with unusually high or low acceptance rates.
6. Open **Impact Insights** — read the AI-generated insight cards for this period.
7. Open **Waste Patterns** — check whether any recurring inefficiencies have emerged.

### VP Engineering: Monthly ROI Review

1. Open the **Executive** tab.
2. Set period to **90d**.
3. Review **Spend Trend** for cost trajectory and model distribution.
4. Review **Cost Per Feature** — map spend to product initiatives.
5. Switch to the **Engineering** tab and check **Lead Time** for velocity impact.
6. Check **Defect Rate** to confirm quality is not degrading with AI adoption.
7. Screenshot or export relevant widgets for your leadership report.

### Developer: Improving Your Own Productivity

1. Open the **Engineering** tab.
2. Check **Acceptance Rate** for the current 7d period.
3. Check **Workflow Funnel** to see how many of your sessions fully completed versus were abandoned.
4. Check **Task Usage** to understand which AI work categories you are spending time on.
5. If acceptance rate is low, review **Waste Report** for patterns like repeated prompts (may indicate unclear prompting).

### CISO: Security and Code Quality Review

1. Open the **Security** tab.
2. Set period to **30d**.
3. Review **Defect Rate** and **Code Turnover** for quality regression signals.
4. Review **Waste Report** for abandoned sessions involving security-sensitive files.
5. Check **Code Attribution** to understand the percentage of AI-generated code in critical repositories.

---

## 10 · Understanding the Data

### Where Does the Data Come From?

All data originates from three sources:

| Source | What It Records |
|--------|----------------|
| **IDE Hook** | Every AI agent event fired in Cursor/VS Code: file edits, tool calls, shell executions, agent starts/stops |
| **MCP Tool** | Programmatic trace submissions from agent workflows via `report_agent_trace` |
| **VCS Webhooks** | Pull request events from GitHub or Azure DevOps: opened, merged, closed, deployed, reverted |

### How Quickly Does Data Appear?

| Data Type | Latency |
|-----------|---------|
| IDE hook events (tokens, cost, session) | Near real-time (~seconds after the event) |
| PR events (lead time, review time) | Within seconds of the webhook firing |
| MetricsSnapshot categories (spend, defect rate) | Updated every 6 hours by Celery Beat |
| Waste patterns | Updated every 6 hours |
| LLM-enriched intent/complexity | 1–5 minutes after the hook event (async) |

If you just inserted test data or the team recently started using AI tools, data in MetricsSnapshot-backed widgets may take up to 6 hours to fully appear. Widgets backed by live queries (Acceptance Rate, Lead Time, PR Lifecycle) update immediately.

### Why Does a Widget Show "No Data"?

A widget shows an empty state when there is no data matching the current filter combination (org + period + optional team/developer filter). Common causes:

- The selected period precedes when the extension was installed.
- The IDE hook is not configured or not firing events.
- A required data type (e.g. PR webhooks) is not set up.
- Celery Beat has not yet run its materialisation cycle (for snapshot-backed widgets).

See the [Troubleshooting Guide](./troubleshooting-guide.md) for resolution steps.

### Data Filters

Some widgets support additional filtering beyond the global period selector. When available, a filter icon appears in the widget header:

- **Team filter** — limit to a specific team (Team Summary, Developer Spotlight)
- **Developer filter** — limit to a single developer (Developer Spotlight)
- **Repository filter** — limit to a specific repo (Code Attribution, PR Lineage)

---

## 11 · Frequently Asked Questions

**Q: My acceptance rate is showing 0% even though I have been accepting suggestions.**

The acceptance rate is derived from `generation_outcome` values in the `agent_traces` table. This requires the IDE hook to correctly capture and report accept/reject events. Check that the hook version is up to date and the `cognitivtrust.enabled` setting is `true`.

**Q: Spend numbers look much lower than what our billing shows.**

The platform computes cost from token counts using its own model pricing table. This is an estimate and will differ from actual provider billing (which may include batching discounts, enterprise agreements, or overage charges). The platform is not designed to replace billing — it is designed for relative comparison and trend analysis.

**Q: Why is "Lead Time" zero for some PRs?**

Lead time is calculated from the first `agent_trace` on the feature branch to the PR merge time. If no IDE hook events were recorded for that branch (e.g. the developer did not use AI), the lead time will be zero or `null` and the PR may appear grayed-out in the PR Lifecycle Compare widget.

**Q: How do I add a new team member's data to the dashboard?**

Data appears automatically once the team member installs the CognitivTrust extension, configures it with the correct `apiUrl` and `apiKey`, and starts using AI tools. There is no manual step — their traces will begin populating as soon as their first hook event fires.

**Q: Can I export dashboard data?**

Currently, the dashboard does not have a built-in CSV/PDF export. The underlying data is available via the API at `GET /api/v1/metrics/engineering`. Contact your platform admin for access credentials.

**Q: What does "Waste Efficiency" in the AI Impact Banner mean precisely?**

Waste Efficiency = `1 − (wasted_tokens / total_tokens)` for the period. Wasted tokens are those belonging to sessions that were abandoned, whose outputs were entirely rejected, or which were identified as repeated/redundant prompts. A score of 85% means 15% of tokens were wasted.

**Q: I reset my tab to the default layout and lost my customisations — can I recover them?**

No. The reset operation replaces your saved layout with the system template and the previous layout is not retained. We recommend using the **Save Layout** button regularly and being cautious with **Reset to Default**.
