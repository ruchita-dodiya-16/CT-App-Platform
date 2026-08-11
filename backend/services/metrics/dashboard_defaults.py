"""Dashboard view templates and widget catalog (Phase 3 + dynamic views).

Provides:
- WIDGET_CATALOG: full catalog with enterprise-grade info fields for all 21 widgets
- SYSTEM_TEMPLATES: list of seeding templates for new view creation
- get_template(template_key): returns default layout for a template
- seed_default_views(db, org_id, created_by_user_id): creates 3 default org views
  on first visit when no views exist for the org

Backward compat: get_persona_default(persona) remains as an alias for get_template().
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# ── Widget catalog ─────────────────────────────────────────────────────────────

WIDGET_CATALOG: List[Dict[str, Any]] = [
    {
        "type": "ai_adoption_scorecard",
        "title": "AI Adoption Scorecard",
        "description": "Letter grade (A–F) from 4 weighted signals: adoption, quality, efficiency, waste.",
        "category": "Productivity",
        "default_size": "full",
        "sizes": ["large", "full"],
        "required_permission": "metrics:read",
        "icon": "Award",
        "info": {
            "summary": (
                "Computes an A–F adoption maturity grade from four weighted sub-scores — "
                "AI adoption breadth, code quality delta, acceptance efficiency, and waste control. "
                "Inspired by Cortex Scorecards and Swarmia benchmarks."
            ),
            "benefits": [
                "Instant 'health check' visible to CTOs and investors in under 10 seconds",
                "Identifies which of the 4 pillars needs attention with a specific recommendation",
                "Provides an industry-benchmarked grade so teams can track improvement over time",
            ],
            "key_metrics": [
                "Overall adoption grade (A–F)",
                "Adoption breadth (agent_contribution_pct)",
                "Code quality delta (AI vs manual revert rate)",
                "Efficiency (ide_acceptance_rate)",
                "Waste control (1 - waste/spend ratio)",
            ],
            "best_for": "Engineering leadership, CTOs, and board-level reviews",
            "data_source": "Computed from /engineering and /waste-report — no additional data required",
        },
    },
    {
        "type": "impact_insights",
        "title": "AI Impact",
        "description": "Link AI usage to throughput, quality, and delivery speed.",
        "category": "Productivity",
        "default_size": "medium",
        "sizes": ["small", "medium", "large", "full"],
        "required_permission": "metrics:read",
        "icon": "TrendingUp",
        "info": {
            "summary": (
                "Shows how AI coding tools are influencing your team's throughput, "
                "code quality, and delivery speed using real SDLC signals — not "
                "self-reported surveys."
            ),
            "benefits": [
                "Justify AI tooling investment with hard numbers tied to PRs, merge rates, and delivery velocity",
                "Identify whether AI-assisted PRs ship faster and with fewer reverts than manual ones",
                "Give leadership a single view that answers 'Is AI actually helping?'",
            ],
            "key_metrics": [
                "AI-assisted vs manual PR count",
                "AI contribution % (LOC)",
                "Prompt-to-PR conversion rate",
                "Quality delta (revert rate comparison)",
            ],
            "best_for": "Engineering leadership evaluating AI ROI",
            "data_source": "Correlated from agent_traces, PR analysis runs, and VCS webhooks",
        },
    },
    {
        "type": "workflow_funnel",
        "title": "Workflow Funnel",
        "description": "Intent distribution across AI sessions.",
        "category": "Productivity",
        "default_size": "large",
        "sizes": ["medium", "large", "full"],
        "required_permission": "metrics:read",
        "icon": "GitBranch",
        "info": {
            "summary": (
                "Visualizes how developers use AI across different work types — code "
                "generation, debugging, refactoring, testing, and more — so you can see "
                "where AI is adding value and where adoption gaps exist."
            ),
            "benefits": [
                "Spot underutilized AI capabilities (e.g., teams not using AI for testing)",
                "Track adoption patterns across work categories over time",
                "Guide training and enablement by showing where developers default to manual work",
            ],
            "key_metrics": [
                "Intent distribution (code_gen, debug, refactor, test, docs, architecture, devops, security)",
                "Session count per intent category",
                "Trend over selected period",
            ],
            "best_for": "Engineering managers tracking AI adoption breadth",
            "data_source": "Prompt intent classification from agent_traces (deterministic keyword classifier)",
        },
    },
    {
        "type": "acceptance_rate",
        "title": "Acceptance Rate",
        "description": "IDE code acceptance and outcome distribution.",
        "category": "Productivity",
        "default_size": "small",
        "sizes": ["small", "medium"],
        "required_permission": "metrics:read",
        "icon": "CheckCircle",
        "info": {
            "summary": (
                "Tracks what percentage of AI-generated code is accepted, modified, or "
                "abandoned by developers — a direct measure of AI output quality from the "
                "developer's perspective."
            ),
            "benefits": [
                "Measure real AI effectiveness — high acceptance means AI is generating useful code",
                "Detect declining quality early (acceptance drops may signal model issues or prompt degradation)",
                "Compare acceptance rates across teams, models, or time periods",
            ],
            "key_metrics": [
                "Overall acceptance rate %",
                "Outcome breakdown: accepted / modified / abandoned / no output",
                "Trend over period",
            ],
            "best_for": "Engineering managers measuring AI code quality",
            "data_source": "Outcome inference from agent_trace sequences (file edits, commits, session patterns)",
        },
    },
    {
        "type": "task_usage",
        "title": "Task Usage",
        "description": "AI event type distribution over time.",
        "category": "Productivity",
        "default_size": "medium",
        "sizes": ["small", "medium", "large"],
        "required_permission": "metrics:read",
        "icon": "Activity",
        "info": {
            "summary": (
                "Shows the volume and distribution of AI coding events over time — "
                "prompts submitted, code generated, tools executed, files edited — "
                "giving you a real-time pulse on AI activity across the org."
            ),
            "benefits": [
                "Monitor AI adoption trends — is usage growing, plateauing, or declining?",
                "Identify peak usage periods and correlate with delivery outcomes",
                "Detect anomalies like sudden usage drops (tooling issues) or spikes (deadline crunches)",
            ],
            "key_metrics": [
                "Event count by type (prompt, file_edit, tool_use, shell_execution)",
                "Daily/weekly event volume trend",
                "Active developer count",
            ],
            "best_for": "Engineering managers tracking adoption and activity levels",
            "data_source": "Real-time event counts from agent_traces",
        },
    },
    {
        "type": "code_turnover",
        "title": "Code Turnover",
        "description": "AI code survival at 30/60/90-day intervals.",
        "category": "Quality",
        "default_size": "medium",
        "sizes": ["small", "medium", "large"],
        "required_permission": "metrics:read",
        "icon": "RefreshCw",
        "info": {
            "summary": (
                "Measures how long AI-generated code survives in the codebase at 30, 60, "
                "and 90-day intervals. Code that gets deleted or rewritten quickly may "
                "indicate quality issues or unnecessary generation."
            ),
            "benefits": [
                "Distinguish high-value AI contributions (code that lasts) from throwaway generation",
                "Identify patterns where AI code is consistently replaced — signals for prompt or model improvement",
                "Provide a quality signal that goes beyond initial acceptance into long-term code health",
            ],
            "key_metrics": [
                "30-day survival rate %",
                "60-day survival rate %",
                "90-day survival rate %",
                "Lines surviving vs total attributed",
            ],
            "best_for": "Engineering leads and quality-focused teams",
            "data_source": "Git blame analysis on code_attributions at 30/60/90-day checkpoints",
        },
    },
    {
        "type": "spend_breakdown",
        "title": "Spend Breakdown",
        "description": "AI cost breakdown by model, team, or feature.",
        "category": "Cost",
        "default_size": "medium",
        "sizes": ["medium", "large", "full"],
        "required_permission": "metrics:read",
        "icon": "DollarSign",
        "info": {
            "summary": (
                "Breaks down AI tooling costs by model, team, feature, or time period — "
                "essential for understanding where your AI budget is going and optimizing spend."
            ),
            "benefits": [
                "Identify cost-heavy models or teams before budgets are exceeded",
                "Compare cost efficiency across models (e.g., is the expensive model justified by better output?)",
                "Allocate AI budgets by team or project with real usage data",
            ],
            "key_metrics": [
                "Total spend (USD)",
                "Spend by model",
                "Spend by team/user",
                "Input vs output token cost split",
            ],
            "best_for": "VP Engineering and finance stakeholders managing AI budgets",
            "data_source": "Per-trace cost calculation from input/output tokens × MODEL_PRICING rates",
        },
    },
    {
        "type": "spend_trend",
        "title": "Spend Trend",
        "description": "AI spend over time with week-over-week delta.",
        "category": "Cost",
        "default_size": "large",
        "sizes": ["large", "full"],
        "required_permission": "metrics:read",
        "icon": "BarChart2",
        "info": {
            "summary": (
                "Plots AI spend over time with week-over-week change indicators. "
                "Helps you catch runaway costs early and forecast future spend based on "
                "current trajectory."
            ),
            "benefits": [
                "Detect cost trends before they become budget problems",
                "Correlate spend changes with team events (new hires, project deadlines, model switches)",
                "Provide data for budget forecasting and capacity planning",
            ],
            "key_metrics": [
                "Weekly/monthly spend over time",
                "Week-over-week delta %",
                "Cumulative spend for period",
                "Projected spend at current rate",
            ],
            "best_for": "VP Engineering and finance for budget monitoring",
            "data_source": "Aggregated estimated_cost_usd from agent_traces over time",
        },
    },
    {
        "type": "cost_per_feature",
        "title": "Cost per Feature",
        "description": "Dev + fix cost breakdown per feature tag.",
        "category": "Cost",
        "default_size": "medium",
        "sizes": ["medium", "large", "full"],
        "required_permission": "metrics:read",
        "icon": "Tag",
        "info": {
            "summary": (
                "Shows the total AI cost invested in each feature or initiative, including "
                "both the initial development cost and post-merge fix costs — helping you "
                "understand the true cost of AI-assisted delivery."
            ),
            "benefits": [
                "Understand the real cost of delivering features with AI (dev + rework)",
                "Identify features where AI cost outweighs benefit",
                "Compare cost efficiency across different types of work",
            ],
            "key_metrics": [
                "Total cost per feature tag",
                "Development phase cost vs fix phase cost",
                "Cost per merged PR",
                "Feature count",
            ],
            "best_for": "VP Engineering evaluating cost efficiency per initiative",
            "data_source": "Feature-tagged agent_traces joined with PR lineage cost data",
        },
    },
    {
        "type": "feature_velocity",
        "title": "Feature Velocity",
        "description": "Features shipped per period with AI contribution.",
        "category": "Delivery",
        "default_size": "medium",
        "sizes": ["medium", "large"],
        "required_permission": "metrics:read",
        "icon": "Zap",
        "info": {
            "summary": (
                "Tracks how many features ship per period and what percentage involved AI "
                "assistance — connecting AI usage directly to delivery outcomes."
            ),
            "benefits": [
                "Measure whether AI is accelerating feature delivery",
                "Track AI-assisted vs manual feature completion rates over time",
                "Identify bottlenecks: features with high AI usage but slow delivery may have other blockers",
            ],
            "key_metrics": [
                "Features shipped per period",
                "AI-assisted feature %",
                "Average time to ship (AI vs manual)",
                "Trend over time",
            ],
            "best_for": "VP Engineering tracking delivery performance",
            "data_source": "Feature tags from agent_traces correlated with merged PRs",
        },
    },
    {
        "type": "lead_time",
        "title": "Lead Time",
        "description": "Average time from first trace to deployment.",
        "category": "Delivery",
        "default_size": "large",
        "sizes": ["medium", "large", "full"],
        "required_permission": "metrics:read",
        "icon": "Clock",
        "info": {
            "summary": (
                "Measures the full pipeline time from first AI prompt to production "
                "deployment. Breaks down each stage (coding, PR creation, review, merge, "
                "deploy) so you can identify where time is spent."
            ),
            "benefits": [
                "Find the slowest stages in your delivery pipeline",
                "Measure the real impact of AI on end-to-end delivery speed",
                "Set data-driven improvement targets for each pipeline stage",
            ],
            "key_metrics": [
                "Total lead time (first trace to deploy)",
                "Time per stage: coding, PR open, review, merge, deploy",
                "AI-assisted vs manual lead time comparison",
            ],
            "best_for": "Engineering leadership focused on DORA metrics",
            "data_source": "Trace correlation engine joining agent_traces, PRs, and deployment events",
        },
    },
    {
        "type": "review_time",
        "title": "Review Time",
        "description": "AI vs manual PR review time comparison.",
        "category": "Delivery",
        "default_size": "small",
        "sizes": ["small", "medium"],
        "required_permission": "metrics:read",
        "icon": "Eye",
        "info": {
            "summary": (
                "Compares PR review times for AI-assisted pull requests versus manually "
                "written ones. Reveals whether AI-generated code takes more or less review effort."
            ),
            "benefits": [
                "Understand if AI code requires extra review scrutiny or speeds up reviews",
                "Identify review bottlenecks specific to AI-generated PRs",
                "Quantify the hidden cost of AI in the review phase",
            ],
            "key_metrics": [
                "Avg review time: AI-assisted PRs vs manual PRs",
                "Time to first review",
                "Review rounds count",
                "Comments per PR",
            ],
            "best_for": "Engineering managers optimizing code review processes",
            "data_source": "VCS plugin PR review timeline data (GitHub/Azure DevOps)",
        },
    },
    {
        "type": "defect_rate",
        "title": "Defect Rate",
        "description": "Defect rate per 1000 LOC: AI vs human.",
        "category": "Quality",
        "default_size": "medium",
        "sizes": ["medium", "large"],
        "required_permission": "metrics:read",
        "icon": "AlertTriangle",
        "info": {
            "summary": (
                "Compares defect rates between AI-generated and human-written code per "
                "1000 lines — the critical quality metric for determining whether AI code "
                "is production-safe."
            ),
            "benefits": [
                "Provide evidence-based answers to 'Is AI code safe for production?'",
                "Detect if AI is introducing more bugs than humans in specific areas",
                "Track quality trends as AI models and usage patterns evolve",
            ],
            "key_metrics": [
                "Defects per 1000 LOC: AI-generated",
                "Defects per 1000 LOC: human-written",
                "Security alerts by code origin",
                "Revert rate by code origin",
            ],
            "best_for": "Security teams and quality-focused engineering leads",
            "data_source": "Defect correlation engine: VCS security alerts + reverts mapped to code_attributions",
        },
    },
    {
        "type": "waste_report",
        "title": "Waste Report",
        "description": "8-pattern waste detection with estimated cost.",
        "category": "Efficiency",
        "default_size": "large",
        "sizes": ["large", "full"],
        "required_permission": "metrics:read",
        "icon": "Trash2",
        "info": {
            "summary": (
                "Scans for 8 common AI waste patterns — abandoned sessions, retry storms, "
                "model overkill, unused generations, and more — with estimated dollar cost "
                "for each pattern."
            ),
            "benefits": [
                "Recover wasted AI spend by addressing the costliest patterns",
                "Guide developers toward more efficient AI usage habits",
                "Provide actionable recommendations (not just data) for each waste type",
            ],
            "key_metrics": [
                "Waste patterns detected (count and type)",
                "Estimated cost of each pattern",
                "Top 3 recommendations",
                "Total recoverable spend",
            ],
            "best_for": "Engineering managers and cost-conscious leaders",
            "data_source": "8-pattern waste scanner analyzing agent_traces and dev_sessions",
        },
    },
    {
        "type": "waste_pattern_card",
        "title": "Waste Pattern Card",
        "description": "Single waste pattern highlight with action.",
        "category": "Efficiency",
        "default_size": "small",
        "sizes": ["small", "medium"],
        "required_permission": "metrics:read",
        "icon": "AlertCircle",
        "info": {
            "summary": (
                "Highlights a single waste pattern with its frequency, estimated cost, "
                "and a recommended fix — useful for focused attention on one specific inefficiency."
            ),
            "benefits": [
                "Draw attention to the most impactful single waste pattern",
                "Provide a clear, actionable next step for improvement",
                "Track a specific pattern over time to measure improvement",
            ],
            "key_metrics": [
                "Pattern name and description",
                "Occurrence count",
                "Estimated cost",
                "Recommended action",
            ],
            "best_for": "Sprint retrospectives and targeted improvement initiatives",
            "data_source": "Individual pattern from the 8-pattern waste scanner",
        },
    },
    {
        "type": "pre_pr_summary",
        "title": "Pre-PR Summary",
        "description": "AI activity metrics before PR creation.",
        "category": "PR Lifecycle",
        "default_size": "medium",
        "sizes": ["medium", "large"],
        "required_permission": "metrics:read",
        "icon": "GitPullRequest",
        "info": {
            "summary": (
                "Aggregates all AI activity that happens before a PR is created — the "
                "development phase. Shows how much AI effort goes into initial code "
                "creation, experimentation, and iteration."
            ),
            "benefits": [
                "Understand the AI investment during the creative/development phase",
                "Compare pre-PR effort across features to identify complexity patterns",
                "Measure development efficiency: traces and cost per PR created",
            ],
            "key_metrics": [
                "Pre-PR trace count",
                "Pre-PR total spend",
                "Pre-PR session count",
                "Avg traces per PR",
            ],
            "best_for": "Engineering managers analyzing development efficiency",
            "data_source": "Agent traces with pr_phase='pre_pr' (backfilled by PR phase labeling)",
        },
    },
    {
        "type": "post_pr_summary",
        "title": "Post-PR Summary",
        "description": "Fixes and enhancements after PR merge.",
        "category": "PR Lifecycle",
        "default_size": "medium",
        "sizes": ["medium", "large"],
        "required_permission": "metrics:read",
        "icon": "GitMerge",
        "info": {
            "summary": (
                "Tracks AI activity after PR merge — bug fixes, hotfixes, and enhancements. "
                "High post-merge AI activity may signal quality issues in the original delivery."
            ),
            "benefits": [
                "Detect features that require excessive post-merge fixes (quality signal)",
                "Measure the 'true cost' of delivery by including rework",
                "Identify patterns where AI-assisted PRs need more or fewer post-merge fixes",
            ],
            "key_metrics": [
                "Post-PR fix count",
                "Post-PR spend",
                "Fix PR percentage",
                "Time to first fix",
            ],
            "best_for": "Engineering managers tracking post-delivery quality",
            "data_source": "PR lineage service detecting fix/enhancement PRs linked to parent features",
        },
    },
    {
        "type": "pr_lifecycle_compare",
        "title": "PR Lifecycle Compare",
        "description": "Pre-PR vs Post-PR efficiency comparison.",
        "category": "PR Lifecycle",
        "default_size": "large",
        "sizes": ["large", "full"],
        "required_permission": "metrics:read",
        "icon": "Columns",
        "info": {
            "summary": (
                "Side-by-side comparison of pre-PR (development) and post-PR (maintenance) "
                "metrics. Reveals the balance between building and fixing — a key indicator "
                "of sustainable delivery."
            ),
            "benefits": [
                "Visualize whether your team spends more on building or fixing",
                "Track the build-vs-fix ratio over time as a health metric",
                "Identify teams or features with unhealthy fix-to-build ratios",
            ],
            "key_metrics": [
                "Pre-PR vs Post-PR: trace count, spend, session count",
                "Build-to-fix ratio",
                "Trend comparison over period",
            ],
            "best_for": "VP Engineering evaluating sustainable delivery practices",
            "data_source": "Combined pre-PR and post-PR metrics from PR lifecycle engine",
        },
    },
    {
        "type": "pr_lineage_chain",
        "title": "PR Lineage Chain",
        "description": "Feature PR chain with fix/enhancement links.",
        "category": "PR Lifecycle",
        "default_size": "large",
        "sizes": ["large", "full"],
        "required_permission": "metrics:read",
        "icon": "Link",
        "requires_settings": {"pr_number": "integer"},
        "info": {
            "summary": (
                "Visualizes the full chain of related PRs for a feature — the original "
                "feature PR plus all subsequent fix and enhancement PRs — showing the true "
                "lifecycle of a delivered feature."
            ),
            "benefits": [
                "See the complete story of a feature from initial PR through all follow-up work",
                "Identify features with long fix chains (quality or scope issues)",
                "Understand the real cost and timeline of feature delivery end-to-end",
            ],
            "key_metrics": [
                "Feature PR chain (parent + child PRs)",
                "Lineage type (fix vs enhancement)",
                "Confidence score per link",
                "Total feature cost across chain",
            ],
            "best_for": "Engineering leads doing feature retrospectives",
            "data_source": "3-layer PR lineage detection: IDE traces, PR metadata matching, diff overlap analysis",
        },
    },
    {
        "type": "developer_spotlight",
        "title": "Developer Spotlight",
        "description": "Per-developer usage, spend, and acceptance.",
        "category": "Team",
        "default_size": "medium",
        "sizes": ["medium", "large"],
        "required_permission": "metrics:read",
        "icon": "User",
        "requires_settings": {"user_id": "integer"},
        "info": {
            "summary": (
                "Deep-dive into a single developer's AI usage patterns — traces, sessions, "
                "spend, and acceptance rate. Use for 1:1s, performance discussions, or "
                "self-assessment."
            ),
            "benefits": [
                "Provide objective data for developer growth conversations",
                "Help developers understand their own AI usage effectiveness",
                "Identify coaching opportunities (low acceptance, high retry rates)",
            ],
            "key_metrics": [
                "Total traces and sessions",
                "AI spend",
                "Acceptance rate",
                "Primary work types",
            ],
            "best_for": "Engineering managers during 1:1s and performance reviews",
            "data_source": "Per-developer aggregation from agent_traces",
        },
    },
    {
        "type": "team_summary",
        "title": "Team Summary",
        "description": "Team-level aggregated metrics.",
        "category": "Team",
        "default_size": "medium",
        "sizes": ["medium", "large"],
        "required_permission": "metrics:read",
        "icon": "Users",
        "requires_settings": {"group_id": "string"},
        "info": {
            "summary": (
                "Aggregated AI metrics for a team — total activity, spend, and average "
                "effectiveness. Compare teams or track a single team's AI adoption over time."
            ),
            "benefits": [
                "Compare AI adoption and effectiveness across teams",
                "Identify teams that could benefit from AI enablement or training",
                "Track team-level spend against budgets",
            ],
            "key_metrics": [
                "Member count",
                "Total traces",
                "Total spend",
                "Average acceptance rate",
            ],
            "best_for": "Engineering managers and VP Engineering comparing team performance",
            "data_source": "Team-grouped aggregation from agent_traces by org members",
        },
    },
    {
        "type": "session_activity",
        "title": "Session Activity",
        "description": "Recent AI coding sessions heatmap.",
        "category": "Activity",
        "default_size": "medium",
        "sizes": ["medium", "large", "full"],
        "required_permission": "metrics:read",
        "icon": "Calendar",
        "info": {
            "summary": (
                "Heatmap of recent AI coding sessions showing when and how intensively "
                "developers use AI tools. Reveals usage patterns, peak hours, and adoption trends."
            ),
            "benefits": [
                "Understand when AI tools are used most (time-of-day, day-of-week patterns)",
                "Detect adoption trends — growing, stable, or declining usage",
                "Correlate activity patterns with delivery outcomes",
            ],
            "key_metrics": [
                "Session heatmap (day × hour)",
                "Active session count per period",
                "Average session duration",
                "Peak activity windows",
            ],
            "best_for": "Engineering managers tracking adoption and work patterns",
            "data_source": "Session timestamps from dev_sessions",
        },
    },
]

# Build a quick lookup by type
WIDGET_CATALOG_BY_TYPE: Dict[str, Dict[str, Any]] = {w["type"]: w for w in WIDGET_CATALOG}

# ── System templates ───────────────────────────────────────────────────────────

SYSTEM_TEMPLATES: List[Dict[str, Any]] = [
    {
        "key": "engineering",
        "label": "Engineering",
        "icon": "Code2",
        "description": (
            "Productivity, acceptance rates, code turnover, and PR lifecycle metrics. "
            "Ideal for day-to-day engineering management."
        ),
    },
    {
        "key": "management",
        "label": "Management",
        "icon": "TrendingUp",
        "description": (
            "AI impact, spend analytics, feature velocity, and lead time. "
            "Designed for strategic oversight and budget decisions."
        ),
    },
    {
        "key": "security",
        "label": "Security",
        "icon": "ShieldCheck",
        "description": (
            "Defect rates, waste detection, and security spend analysis. Built for quality and compliance oversight."
        ),
    },
    {
        "key": "executive",
        "label": "Executive",
        "icon": "LayoutDashboard",
        "description": (
            "Board-level overview: 6 tiles max, business language only. "
            "Designed for CTOs, investors, and board reviews. Instant health grade visible in under 10 seconds."
        ),
    },
    {
        "key": "blank",
        "label": "Blank",
        "icon": "LayoutDashboard",
        "description": "Start with an empty dashboard and add your own widgets.",
    },
]


# ── Layout helpers ─────────────────────────────────────────────────────────────


def _make_widget(
    wid: str,
    wtype: str,
    title: str,
    size: str,
    x: int,
    y: int,
    w: int,
    h: int,
    group_id: str,
    settings: Optional[Dict] = None,
) -> Dict[str, Any]:
    return {
        "layout": {"i": wid, "x": x, "y": y, "w": w, "h": h, "minW": 2, "minH": 2},
        "widget": {
            "id": wid,
            "type": wtype,
            "title": title,
            "size": size,
            "settings": settings or {"period_days": 30},
            "groupId": group_id,
            "height": "default",
            "visibility": {"mode": "all"},
        },
    }


# ── Template builders ──────────────────────────────────────────────────────────


def _engineering_template() -> Dict[str, Any]:
    """Engineering (Operational Layer) — day-to-day signals for eng teams.

    Leads with the AI Adoption Scorecard for instant health context,
    then drills into adoption, quality, PR lifecycle, and efficiency.
    """
    items = [
        _make_widget("w-eng-1", "ai_adoption_scorecard", "AI Adoption Score", "full", 0, 0, 12, 5, "g-grade"),
        _make_widget("w-eng-2", "impact_insights", "AI Impact", "medium", 0, 5, 6, 3, "g-adoption"),
        _make_widget("w-eng-3", "acceptance_rate", "Acceptance Rate", "medium", 6, 5, 6, 3, "g-adoption"),
        _make_widget("w-eng-4", "workflow_funnel", "Workflow Insights", "full", 0, 8, 12, 4, "g-workflow"),
        _make_widget("w-eng-6", "pre_pr_summary", "Pre-PR Activity", "medium", 0, 12, 6, 3, "g-prlc"),
        _make_widget("w-eng-7", "post_pr_summary", "Post-PR Fixes", "medium", 6, 12, 6, 3, "g-prlc"),
        _make_widget("w-eng-8", "waste_report", "Waste Report", "full", 0, 15, 12, 4, "g-eff"),
        _make_widget("w-eng-9", "defect_rate", "Defect Rate", "medium", 0, 19, 4, 3, "g-quality"),
        _make_widget("w-eng-10", "review_time", "Review Time", "medium", 4, 19, 4, 3, "g-quality"),
        _make_widget("w-eng-5", "code_turnover", "Code Durability", "medium", 8, 19, 4, 3, "g-quality"),
    ]
    layout = [i["layout"] for i in items]
    widgets = [i["widget"] for i in items]
    groups = [
        {"id": "g-grade", "title": "Health Score", "order": 0, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-adoption", "title": "Adoption", "order": 1, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-workflow", "title": "Workflow", "order": 2, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-prlc", "title": "PR Lifecycle", "order": 3, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-eff", "title": "Efficiency", "order": 4, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-quality", "title": "Code Quality", "order": 5, "collapsed": False, "visibility": {"mode": "all"}},
    ]
    return {"layout": layout, "widgets": widgets, "groups": groups, "template_key": "engineering"}


def _management_template() -> Dict[str, Any]:
    """Management (Strategic Layer) — delivery, spend, and team view for VP Eng / CTO.

    Leads with scorecard, then ROI/impact, then cost control, then team comparison.
    """
    items = [
        _make_widget("w-mgmt-1", "ai_adoption_scorecard", "AI Adoption Score", "full", 0, 0, 12, 5, "g-grade"),
        _make_widget("w-mgmt-2", "impact_insights", "AI Impact", "medium", 0, 5, 6, 3, "g-impact"),
        _make_widget("w-mgmt-3", "feature_velocity", "Feature Velocity", "medium", 6, 5, 6, 3, "g-impact"),
        _make_widget("w-mgmt-4", "spend_breakdown", "Spend Breakdown", "medium", 0, 8, 4, 3, "g-cost"),
        _make_widget("w-mgmt-5", "spend_trend", "Spend Trend", "medium", 4, 8, 4, 3, "g-cost", {"period_days": 90}),
        _make_widget("w-mgmt-6", "cost_per_feature", "Cost per Feature", "medium", 8, 8, 4, 3, "g-cost"),
        _make_widget("w-mgmt-7", "lead_time", "Lead Time", "medium", 0, 11, 6, 3, "g-delivery"),
        _make_widget("w-mgmt-8", "pr_lifecycle_compare", "Pre vs Post-PR", "medium", 6, 11, 6, 3, "g-delivery"),
        _make_widget("w-mgmt-9", "team_summary", "Team Summary", "full", 0, 14, 12, 4, "g-team"),
    ]
    layout = [i["layout"] for i in items]
    widgets = [i["widget"] for i in items]
    groups = [
        {"id": "g-grade", "title": "Health Score", "order": 0, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-impact", "title": "ROI & Impact", "order": 1, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-cost", "title": "Cost & Efficiency", "order": 2, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-delivery", "title": "Delivery", "order": 3, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-team", "title": "Team Comparison", "order": 4, "collapsed": False, "visibility": {"mode": "all"}},
    ]
    return {"layout": layout, "widgets": widgets, "groups": groups, "template_key": "management"}


def _security_template() -> Dict[str, Any]:
    """Security (Risk Layer) — code quality, waste, and compliance signals.

    Leads with scorecard for executive context, then drills into risk metrics.
    """
    items = [
        _make_widget("w-sec-1", "ai_adoption_scorecard", "AI Adoption Score", "full", 0, 0, 12, 5, "g-grade"),
        _make_widget("w-sec-2", "defect_rate", "Defect Rate", "medium", 0, 5, 6, 3, "g-security"),
        _make_widget(
            "w-sec-3", "spend_breakdown", "Spend by Team", "medium", 6, 5, 6, 3, "g-security", {"groupBy": "team"}
        ),
        _make_widget("w-sec-4", "waste_report", "Waste Detection", "full", 0, 8, 12, 4, "g-risk"),
        _make_widget("w-sec-5", "code_turnover", "Code Durability", "medium", 0, 12, 6, 3, "g-risk"),
        _make_widget("w-sec-6", "acceptance_rate", "Code Acceptance", "medium", 6, 12, 6, 3, "g-risk"),
    ]
    layout = [i["layout"] for i in items]
    widgets = [i["widget"] for i in items]
    groups = [
        {"id": "g-grade", "title": "Health Score", "order": 0, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-security", "title": "Security", "order": 1, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-risk", "title": "Risk & Quality", "order": 2, "collapsed": False, "visibility": {"mode": "all"}},
    ]
    return {"layout": layout, "widgets": widgets, "groups": groups, "template_key": "security"}


def _executive_template() -> Dict[str, Any]:
    """Executive (Board Layer) — 6 tiles max. Business language only.

    Per Oobeya: 'If your board-level dashboard requires scrolling, it is too dense.'
    Designed for CTOs, investors, and board reviews.
    """
    items = [
        _make_widget("w-exec-1", "ai_adoption_scorecard", "AI Adoption Score", "full", 0, 0, 12, 5, "g-grade"),
        _make_widget("w-exec-2", "impact_insights", "AI Business Impact", "medium", 0, 5, 4, 3, "g-kpi"),
        _make_widget("w-exec-3", "lead_time", "Time to Market", "medium", 4, 5, 4, 3, "g-kpi"),
        _make_widget("w-exec-4", "spend_breakdown", "AI Investment", "medium", 8, 5, 4, 3, "g-kpi"),
        _make_widget("w-exec-5", "defect_rate", "Code Quality", "medium", 0, 8, 6, 3, "g-risk"),
        _make_widget("w-exec-6", "waste_report", "Recoverable Waste", "medium", 6, 8, 6, 3, "g-risk"),
    ]
    layout = [i["layout"] for i in items]
    widgets = [i["widget"] for i in items]
    groups = [
        {"id": "g-grade", "title": "Overall Health", "order": 0, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-kpi", "title": "Business Metrics", "order": 1, "collapsed": False, "visibility": {"mode": "all"}},
        {"id": "g-risk", "title": "Risk & Efficiency", "order": 2, "collapsed": False, "visibility": {"mode": "all"}},
    ]
    return {"layout": layout, "widgets": widgets, "groups": groups, "template_key": "executive"}


def _blank_template() -> Dict[str, Any]:
    """Blank template — empty layout for user to build from scratch."""
    return {"layout": [], "widgets": [], "groups": [], "template_key": None}


# ── Public API ─────────────────────────────────────────────────────────────────

_TEMPLATE_BUILDERS = {
    "engineering": _engineering_template,
    "management": _management_template,
    "security": _security_template,
    "executive": _executive_template,
    "blank": _blank_template,
}


def get_template(template_key: Optional[str]) -> Dict[str, Any]:
    """Return the default widget layout for a given template key.

    Args:
        template_key: One of 'engineering', 'management', 'security', 'blank'.
            Falls back to 'engineering' for unknown or None.

    Returns dict with keys: layout, widgets, groups, template_key.
    """
    builder = _TEMPLATE_BUILDERS.get((template_key or "").lower(), _engineering_template)
    return builder()


def get_persona_default(persona: str) -> Dict[str, Any]:
    """Backward-compat alias for get_template().

    Maps old persona keys: em -> engineering, vp -> management, ciso -> security.
    Injects the original persona key back into the result for callers that need it.
    """
    mapping = {"em": "engineering", "vp": "management", "ciso": "security"}
    result = get_template(mapping.get(persona.lower(), persona.lower()))
    result["persona"] = persona.lower()
    return result


def seed_default_views(db: Any, org_id: int, created_by_user_id: Optional[int]) -> List[Any]:
    """Seed default org-scoped views for an org on first use only.

    Creates Engineering, Management, Security, and Executive views from system templates.
    Only runs when the org has ZERO org-scoped views (true first-time setup).
    Once any org view exists (default or custom), seeding is skipped entirely so that
    admin/owner deletions of default views are respected.

    Returns the list of newly created DashboardView instances.
    """
    from database.models.metrics_models import DashboardView

    existing_count = (
        db.query(DashboardView.id).filter(DashboardView.org_id == org_id, DashboardView.scope == "org").count()
    )

    if existing_count > 0:
        return []

    seeds = [
        ("engineering", "Engineering", "Code2", 0),
        ("management", "Management", "TrendingUp", 1),
        ("security", "Security", "ShieldCheck", 2),
        ("executive", "Executive", "LayoutDashboard", 3),
    ]

    views = []
    for template_key, label, icon, order in seeds:
        slug = _slugify(label)
        view = DashboardView(
            org_id=org_id,
            owner_user_id=None,
            slug=slug,
            label=label,
            icon=icon,
            scope="org",
            sort_order=order,
            template_key=template_key,
            visibility_json={"roles": ["owner", "admin", "manager", "developer", "viewer"], "member_ids": []},
            created_by=created_by_user_id,
        )
        db.add(view)
        views.append(view)

    if views:
        try:
            db.flush()
        except Exception:
            db.rollback()
            raise

    return views


def _slugify(label: str) -> str:
    """Convert a label to a URL-safe slug."""
    slug = label.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_-]+", "-", slug)
    slug = re.sub(r"^-+|-+$", "", slug)
    return slug or "view"
