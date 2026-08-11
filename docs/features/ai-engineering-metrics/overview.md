# AI Engineering Metrics — Overview

Visibility into how AI coding agents contribute to your software development lifecycle.

## What It Is

AI Engineering Metrics is a data product embedded in the CognitivTrust platform that passively captures every AI agent interaction from the IDE and turns it into actionable engineering intelligence — without requiring developers to change their workflows.

## What It Measures

| Dimension | What It Tracks |
|-----------|----------------|
| **AI Effort** | Tokens consumed, cost per model, sessions per developer |
| **Work Classification** | Feature / bugfix / refactor / testing / docs / infra / security |
| **Session Effectiveness** | Tool calls, file edits, retries, context compactions, effectiveness score |
| **Intent Analysis** | What kind of work was the developer doing (AI-classified) |
| **Pre-PR Activity** | All AI interactions before a pull request is opened |
| **Post-PR Activity** | AI interactions after PR open (review fixes, CI chasing, documentation) |
| **Context Graph** | Typed edges linking sessions → traces → file edits → tool usage |

## Who Uses It

| Persona | Key Questions Answered |
|---------|------------------------|
| **Engineering Manager** | Which features had the most AI assistance? Is AI reducing cycle time? |
| **VP Engineering** | What % of merged code was AI-generated? ROI per model? |
| **Developer** | How effective are my AI sessions? Am I over-using context? |
| **CISO** | Are AI-generated changes introducing security debt post-PR? |

## Architecture

```
IDE Hook (hook.js)
    │  ← captures 30+ fields per event
    ↓
POST /v1/governance/policies/analyze
    │
    ├── PolicyEngine.analyze()  [HOT PATH, <5ms]
    │       ├── deterministic feature tag extraction
    │       ├── deterministic prompt intent classification
    │       ├── deterministic complexity scoring
    │       ├── model pricing cost calculation
    │       ├── AgentTrace INSERT (all columns)
    │       ├── DevSession upsert (counters, mode)
    │       └── TraceRelationship edges (Context Graph seed)
    │
    └── Celery async dispatch  [WARM PATH, non-blocking]
            ├── PromptIntentClassifierAgent (LLM) → updates AgentTrace
            ├── SessionWorkClassifierAgent (LLM)  → updates DevSession
            └── FeatureTagEnricherAgent (LLM)     → updates feature_tag
```

## Implementation Status

| Phase | Status | Branch/PR |
|-------|--------|-----------|
| Phase 1 — Data Foundation | ✅ Completed | `cursor/ai-metrics-phase1-732a` / PR #150 |
| Phase 1 Enhancement — AI Analytics | ✅ Completed | Current |
| Enterprise Dashboard Overhaul | ✅ Completed | Current |
| Phase 2 — Pre/Post PR Visibility | In Progress | — |
| Phase 3 — Context Graph | Planned | — |

## Dashboard Features

The Enterprise Metrics Dashboard provides:

- **Dynamic view tabs** — Engineering, Management, Security, Executive (seeded per org on first visit)
- **AI Impact Banner** — persistent 4-KPI row above the grid (Adoption, Time Saved, Code Durability, Waste Efficiency)
- **22 widgets** — categorised across Productivity, Cost, Quality, Delivery, Efficiency, PR Lifecycle, Team, Activity
- **Customise mode** — drag-and-drop reordering, add/remove widgets, resize, group management
- **Global period selector** — 7d / 30d / 90d (persisted to localStorage)
- **Auto-refresh** — 15s / 30s / 1m / 2m intervals
- **Template layouts** — each tab boots from its template on first visit, then saves personal changes

## Related Documentation

| Document | Purpose |
|---|---|
| [user-guide.md](./user-guide.md) | End-user guide: dashboard layout, all 22 widgets, role-based walkthroughs, and FAQ |
| [troubleshooting-guide.md](./troubleshooting-guide.md) | Diagnose and fix hook, MCP, data, API, and infrastructure issues |
| [developer-guide.md](./developer-guide.md) | Backend data models, services, and how to extend the dashboard |
| [sanity-validation-guide.md](./sanity-validation-guide.md) | Step-by-step post-deployment E2E validation checklist |
| [bug-report-2026-05-17.md](./bug-report-2026-05-17.md) | Bug audit and root-cause analysis from May 2026 QA review |
