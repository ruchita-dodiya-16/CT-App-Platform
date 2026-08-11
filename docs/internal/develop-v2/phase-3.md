# Phase 3 — Context Graph Drift & Continuous Security Signals

This document is the **authoritative reference** for Phase 3: **what it is**, **why it exists**, **how it is built**, and **how it composes** with Phase 1 (policy + rules engine), Phase 2 (IDE pre/post hooks), and the existing **project analysis** / **PR analysis** pipelines.

**Implementation root:** `backend/ai_engine/phase3/`
**Related:** [Phase-1.md](./Phase-1.md), [Phase-2.md](./Phase-2.md)

**Constraint (verified in code):** Phase 3 does not modify Phase 1, Phase 2, `project_analysis`, or PR analysis modules. It is **additive** and consumes **on-disk artifacts** produced by those systems.

---

## 1. Overview

**Phase 3** turns point-in-time security analysis outputs into a **continuous security intelligence layer**: it compares a project’s **baseline threat posture** (from full project analysis) with **PR-scoped threat deltas** (from PR analysis), computes **drift** (how risk moves), issues a **review recommendation** (approve / review / escalate), and emits **developer-facing** (PR comment) and **stakeholder-facing** (Slack) artifacts.

In one paragraph: Phase 3 **reads** `validated_deduplicated_threat_model.json`, `architecture.mmd`, and `pr_analysis_threat_model.json` from the project workspace, **normalizes** them into stable dataclasses, **computes deterministic drift and risk scores**, **decides** what humans should do next, and **formats** high-signal markdown and Slack text—without changing how upstream agents run or what they write.

**How it extends Phase 1 and Phase 2**

| Layer | Role |
|--------|------|
| **Phase 1** | Org/project rules as YAML; `rules_engine` accessor—**static policy** and structured rules. |
| **Phase 2** | IDE hooks: intent → guidance pre-generation; diff → validation post-generation—**per-edit** enforcement. |
| **Phase 3** | **Repository / PR lifecycle**: baseline vs incremental PR threat model—**posture drift** and operational signals for reviewers and security. |

Phase 3 does **not** consume `org_rules.yaml` / `project_rules.yaml` today; it **complements** policy and IDE hooks by answering: *“Given our stored context graph / threat model, how does this PR change our risk?”*

---

## 2. Motivation & Problem Statement

### 2.1 Limits of Phase 1 and Phase 2 alone

- **Phase 1** captures **what the organization and project say** policies are (distilled rules). It does not, by itself, describe **how a specific repo’s architecture and threats evolve** over many PRs.
- **Phase 2** improves **individual IDE sessions** (guidance before generation, validation after). It does not produce **org-wide or PR-level** summaries for security operations or leadership.

### 2.2 Need for continuous security awareness

Security and platform teams need **repeatable signals** when code merges: not only “does this diff violate a rule?” but “**does this change move the threat model**—new issues, mitigations, or material risk shifts?” Without comparing **baseline** to **PR delta**, those signals stay buried in separate analysis runs.

### 2.3 Why drift detection matters

**Drift** makes change visible: new or reclassified findings, mitigations, and aggregate risk movement. That supports:

- **Developers:** actionable PR comments tied to threat titles and severities.
- **Security:** escalation when critical issues or large risk jumps appear.
- **Leadership:** concise Slack-style summaries without reading JSON.

---

## 3. System Principles

| Principle | Meaning in Phase 3 |
|-----------|-------------------|
| **Additive architecture** | New code lives under `phase3/`; upstream pipelines stay untouched. |
| **Thin wrappers** | Baseline and PR loaders only read and normalize files; they do not call project-analysis SDK agents. |
| **High signal, low noise** | Reporting caps long lists (e.g. findings shown in PR comments), uses short descriptions, and fixed action vocabulary (`approve` / `review` / `escalate`). |
| **Explainability over complexity** | Drift and recommendations are **deterministic** (weighted severity sums, explicit thresholds)—no ML in the core path. |
| **Errors as data** | Loaders and drift accumulate **`errors` lists**; the orchestrator still returns a **`Phase3Result`** when possible (aligned with Phase 2’s “errors collected, not raised” pattern). |

---

## 4. High-Level Architecture

### 4.1 Major components

| Component | Module(s) | Responsibility |
|-----------|-----------|----------------|
| **Baseline wrapper** | `phase3.wrappers.baseline_wrapper` | Load baseline threat JSON + architecture Mermaid into `NormalizedBaseline`. |
| **PR analysis wrapper** | `phase3.wrappers.pr_wrapper` | Load PR threat JSON and split findings by `pr_status`. |
| **Output normalizer** | `phase3.wrappers.output_normalizer` | Map raw dicts → `BaselineFinding` / `PRFinding`; safe defaults for bad fields. |
| **Drift engine** | `phase3.drift.drift_engine` | Compute `DriftResult` (lists, severity delta, risk before/after). |
| **Recommendation engine** | `phase3.drift.recommendation_engine` | Map drift → `ReviewRecommendation`. |
| **Risk summarizer** | `phase3.drift.risk_summarizer` | Optional human-readable fragments (used for reusable summaries; PR/Slack generators use `report_formatter` heavily). |
| **Reporting layer** | `phase3.reporting.*` | `pr_comment_generator`, `slack_alert_generator`, `report_formatter`. |
| **Orchestrator** | `phase3.orchestrators.phase3_orchestrator` | Single entry: load → drift → recommend → PR comment + Slack. |

### 4.2 Conceptual flow

```text
Project Analysis (existing)
    → validated_deduplicated_threat_model.json + architecture.mmd
         │
         ▼
    load_baseline ──► NormalizedBaseline
         │
PR Analysis (existing)
    → pr_analysis_threat_model.json
         │
         ▼
    load_pr_analysis ──► NormalizedPRAnalysis
         │
         ▼
    compute_drift ──► DriftResult
         │
         ▼
    generate_recommendation ──► ReviewRecommendation
         │
         ├─► generate_pr_comment ──► PRCommentData
         └─► generate_slack_alert ──► SlackAlertData
```

---

## 5. Detailed Component Design

### 5.1 Baseline wrapper

**Purpose:** Present the **verified project threat model** and **architecture diagram** as a single, typed **baseline snapshot** for drift comparison.

**Inputs**

- **Filesystem:** `project_workspace/<project_id>/analysis/validated_deduplicated_threat_model.json`
- **Filesystem:** `project_workspace/<project_id>/analysis/architecture.mmd`

Path resolution matches the convention used by `project_analysis.workspace.analysis_root` (`Path.cwd() / "project_workspace" / str(project_id) / "analysis"`) via `phase3.utils.file_utils`—**without importing** `project_analysis` (decoupling).

**Output: `NormalizedBaseline`** (`phase3.schemas.baseline`)

- `findings`: list of `BaselineFinding` (title, severity, nested fields normalized).
- `architecture_mermaid`: full Mermaid text (also exposed as `architecture_mermaid_length` in `to_dict()`).
- `severity_distribution`, `total_findings`, `generated_at`, `repositories` from `metadata`.
- `loaded`: `True` if the baseline JSON was loaded; `False` if the threat model file was missing (see failure modes).
- `errors`: e.g. missing diagram, malformed `findings` array, skipped rows.

**Design decisions**

- Missing **diagram** still allows baseline load if JSON exists (warning in `errors`).
- Findings without a **title** are skipped; invalid severities default to **`medium`** in normalization.

### 5.2 PR analysis wrapper

**Purpose:** Turn **PR-scoped threat model JSON** into a structure where each finding is **classified** for drift math.

**Input:** `project_workspace/<project_id>/analysis/pr_analysis_threat_model.json`

**Output: `NormalizedPRAnalysis`**

- `findings`: all normalized PR findings.
- Buckets: `introduced`, `modified`, `mitigated`, `new_findings` derived from `pr_status`.
- `loaded` / `errors` analogous to baseline.

**How deltas are normalized**

- `pr_status` is lowercased; must be one of `introduced`, `modified`, `mitigated`, `new` to stay in that bucket.
- **Unknown or empty** `pr_status` is treated as **`new`** (conservative): normalized to `""` internally, then categorized into `new_findings` via the `else` branch in `_categorize`.

### 5.3 Drift computation engine

**Purpose:** Answer: *What changed between baseline aggregate risk and this PR’s categorized findings?*

**How drift is calculated** (`compute_drift`)

- **Added drift findings:** `introduced` + `new_findings` (mapped to `DriftFinding`, sorted by severity score descending).
- **Modified:** `modified` → `modified_findings`.
- **Mitigated:** `mitigated` → `mitigated_findings`.
- **`has_drift`:** `True` if any of added, modified, or mitigated lists is non-empty (`DriftResult.has_drift` property).

**Risk scores** (`phase3.utils.severity_utils`)

- Per-severity weights align with `project_analysis.constants` intent: `critical=5`, `high=4`, `medium=3`, `low=2`, `info=1`.
- **`risk_score_before`:** sum of scores over **baseline** findings.
- **Net delta:** `added_risk + modified_risk - mitigated_risk` where each term sums `severity_score` over the respective PR finding lists.
- **`risk_score_after`:** `max(risk_before + net_delta, 0)`.
- **`risk_direction`:** `"increased"` / `"decreased"` / `"stable"` from the sign of `net_delta`.

**Severity delta (`SeverityDelta`)**

- For each severity bucket, **increments** for findings in `introduced + new_findings + modified`, **decrements** for `mitigated`. This is a **simple ledger** over PR buckets—not a full diff of baseline vs PR distributions.

**What constitutes “risk change”**

- Any non-empty categorized PR activity (new/modified/mitigated) contributes to **`has_drift`**.
- **Material** risk movement is reflected in **`net_risk_delta`** and the **severity** of **added** findings (used by the recommendation engine).

### 5.4 Recommendation engine

**Purpose:** Map `DriftResult` → **`approve`**, **`review`**, or **`escalate`** with **reasons** and **confidence**.

**Constants** (`recommendation_engine.py`)

- `ESCALATE_RISK_THRESHOLD = 8`
- `REVIEW_RISK_THRESHOLD = 3`

**Decision logic** (`_decide_action`)—implementation order:

1. **No drift** (`not drift.has_drift`): **`approve`** with summary “No security-relevant changes detected” (handled early in `generate_recommendation`).
2. **Any new `critical` in added findings:** **`escalate`**.
3. **`net_risk_delta >= ESCALATE_RISK_THRESHOLD`:** **`escalate`**.
4. **Any new `high` in added findings:** **`review`**.
5. **`net_risk_delta >= REVIEW_RISK_THRESHOLD`:** **`review`**.
6. **`added_count > 0`:** **`review`**.
7. **Only mitigations, no additions:** **`approve`** (`mitigated_count > 0` and `added_count == 0`).
8. **`net_risk_delta <= 0`:** **`approve`**.
9. **Else:** **`review`**.

**Severity delta in reasons:** If `severity_delta.has_critical_increase` (net critical count > 0 in the ledger), a reason line is appended; risk thresholds add explanatory strings.

**Explainability**

- **`reasons`:** human-readable list (counts, thresholds).
- **`summary`:** one line per action class (escalation vs review vs proceed).
- **`confidence`:** mean of `confidence` across **all** drift findings (added + modified + mitigated), clamped to `[0, 1]`, rounded to 2 decimals; if none, `1.0`.

**Exported helpers on `ReviewRecommendation`:** `needs_human_review`, `is_escalation` (included in `to_dict()`).

### 5.5 Reporting layer

#### 5.5.1 PR comment generator (`pr_comment_generator.py`)

**Structure (`PRCommentData`):** `title`, `risk_summary`, `added_section`, `mitigated_section`, `recommendation_section`, **`full_comment`** (assembled markdown).

**Content philosophy**

- **Scannable:** `##` title with risk direction indicator from `report_formatter.risk_direction_indicator`.
- **Quantitative:** risk score before/after, stats line (`format_stats_line`), baseline finding count.
- **Detailed but bounded:** up to **`max_findings_shown`** (default 10) for new threats; truncated “and N more”.
- **Modified:** separate section (up to 5 lines) for modified findings.
- **Footer:** baseline context and `computed_at` timestamp.

#### 5.5.2 Slack alert generator (`slack_alert_generator.py`)

**Structure (`SlackAlertData`):** `headline`, `risk_indicator`, `findings_summary`, `action_required`, **`full_message`**.

**Audience-aware formatting**

- Short **headline** (`Security Update | <repo> PR #n` when provided).
- **Risk line** with direction and signed net delta.
- **Bulleted** top threats (default 3 lines) with severity tags.
- **Action** block: indicator + summary + optional **PR URL**.

**Format:** Plain text with simple emphasis (`*...*`); suitable for Slack **mrkdwn** or pasting into blocks; not Block Kit JSON (extension point for Phase 4+).

#### 5.5.3 Report formatter (`report_formatter.py`)

Shared **badges** and one-liners for PR and Slack: risk direction, action (`[APPROVED]` / `[REVIEW REQUIRED]` / `[ESCALATION REQUIRED]`), severity badges, finding lines, risk delta line.

### 5.6 Phase 3 orchestrator

**Primary entry:** `run_phase3_pipeline(project_id, repo_name="", pr_number=0, pr_url="", base_branch="main")` → **`Phase3Result`**

**End-to-end flow**

1. `load_baseline(project_id)`
2. `load_pr_analysis(project_id)`
3. `compute_drift(baseline, pr_analysis)` — errors extended from both sides inside `DriftResult`
4. `generate_recommendation(drift)`
5. `generate_pr_comment(...)` and `generate_slack_alert(...)`
6. Merge and **deduplicate** error strings; return serializable dicts via `.to_dict()` on nested objects.

**Additional entrypoints**

- **`run_drift_only(project_id)`:** baseline + PR + drift + recommendation only (no PR/Slack bodies).
- **`run_baseline_only(project_id)`:** normalized baseline dict only.

**Integration with existing systems**

- **No imports** of `meta_orchestrator_agent` or `create_agents`; Phase 3 assumes artifacts already exist on disk from those flows.
- **`base_branch`** is accepted for **call-site context** but is **not** passed into reporting generators in the current implementation (reserved for future report text or API metadata).

**Execution lifecycle**

- Synchronous, single-threaded Python; suitable to wrap in Celery, FastAPI, or a PR webhook handler later.

---

## 6. Data Flow & Lifecycle

1. **Project onboarding → baseline creation**
   Project analysis runs (meta orchestrator pipeline). Verification engine writes **`validated_deduplicated_threat_model.json`**; architecture agent writes **`architecture.mmd`**.

2. **PR raised → PR analysis**
   PR analysis pipeline writes **`pr_analysis_threat_model.json`** into the same **`analysis/`** directory for that `project_id` (consuming process cwd must match where artifacts were written).

3. **Wrapper normalization**
   JSON → `BaselineFinding` / `PRFinding`; PR findings split by `pr_status`; distributions and metadata filled.

4. **Drift computation**
   Lists, severity ledger, risk before/after, direction.

5. **Recommendation**
   Thresholds and severities of **added** findings determine approve vs review vs escalate.

6. **Output generation**
   Markdown PR comment and Slack message strings for posting via GitHub/Slack APIs (out of scope for Phase 3 core).

---

## 7. Data Contracts / Schemas

Aligned with **`phase3.schemas.*`** and **`to_dict()`** outputs.

### 7.1 `NormalizedBaseline` (excerpt)

| Field | Notes |
|--------|------|
| `project_id` | int |
| `generated_at` | From `metadata.generated_at` |
| `repositories` | `[{ "name", "commit" }]` |
| `findings` | `BaselineFinding` list |
| `architecture_mermaid` | Raw Mermaid string |
| `severity_distribution` | Counts per `critical`…`low` |
| `total_findings` | len(findings) |
| `loaded` | Whether baseline JSON loaded |
| `errors` | List of strings |

`to_dict()` exposes `architecture_mermaid_length` instead of full Mermaid body.

### 7.2 `NormalizedPRAnalysis` (excerpt)

| Field | Notes |
|--------|------|
| `introduced` / `modified` / `mitigated` / `new_findings` | Splits by `pr_status` |
| `to_dict()` | Includes `introduced_count`, `modified_count`, `mitigated_count`, `new_count` |

### 7.3 `DriftResult`

| Field | Notes |
|--------|------|
| `added_findings` / `modified_findings` / `mitigated_findings` | `DriftFinding` lists |
| `severity_delta` | `SeverityDelta` |
| `risk_score_before` / `risk_score_after` / `net_risk_delta` | Integers |
| `risk_direction` | `increased` \| `decreased` \| `stable` |
| `computed_at` | ISO UTC timestamp |
| `has_drift`, `added_count`, `mitigated_count` | Included in `to_dict()` |

### 7.4 `ReviewRecommendation`

| Field | Notes |
|--------|------|
| `action` | `approve` \| `review` \| `escalate` (see `ACTION_*` in `schemas/alerts.py`) |
| `reasons`, `summary`, `confidence` | |
| `needs_human_review`, `is_escalation` | In `to_dict()` |

### 7.5 `PRCommentData` / `SlackAlertData`

| Type | Role |
|------|------|
| `PRCommentData` | Structured sections + `full_comment` markdown |
| `SlackAlertData` | Headline + indicators + `full_message` |

### 7.6 `Phase3Result`

| Field | Notes |
|--------|------|
| `project_id` | |
| `drift` / `recommendation` / `pr_comment` / `slack_alert` | Dicts from `.to_dict()` |
| `errors` | Pipeline-level duplicates removed |

---

## 8. Integration with Phase 1 & Phase 2

| Concern | How it fits |
|---------|-------------|
| **Rules (Phase 1)** | Still the source of truth for **policy text** and **`get_combined_rules`**. Phase 3 does not query them today; a future phase could correlate drift findings with rule IDs or tags. |
| **IDE hooks (Phase 2)** | **`run_pre_generation` / `run_post_generation`** remain the right layer for **in-editor** compliance. Phase 3 targets **PR merge** and **async** review workflows. |
| **Composability** | Same `org_id` / `project_id` workspace story: Phase 1 writes rules under `organisation_workspace/…`; project analysis uses `project_workspace/<id>/…`. Phase 3 only reads **`project_workspace/<project_id>/analysis/`** artifacts. |
| **No replacement** | Phase 3 **does not** replace rules or hooks; it **layers** operational intelligence on top of **threat model artifacts**. |

---

## 9. Design Decisions & Trade-offs

| Decision | Rationale |
|----------|-----------|
| **Wrappers instead of modifying analysis** | Faster iteration, clear ownership, and stable contracts: project/PR analysis keep writing the same JSON; Phase 3 only reads. |
| **No `project_analysis` import in path helpers** | Reduces coupling to internal refactors; paths mirror `workspace.analysis_root` behavior explicitly. |
| **Deterministic drift and recommendations** | Auditable for security/compliance; easy to tune thresholds; debuggable in production. |
| **Modified findings add full severity weight** | Simple; avoids needing baseline-side severity for the same finding ID. **Trade-off:** may overstate delta if “modified” only weakly changes risk. |
| **Severity delta ledger** | Explainable per bucket; **not** a full graph diff—**trade-off:** does not capture baseline-only severity shifts without PR-tagged findings. |
| **Signal vs noise** | Caps on listed findings and short descriptions reduce spam; **trade-off:** very large PRs may still produce many omitted lines (“and N more”). |
| **Modular orchestrator** | Subsystems callable alone (baseline-only, drift-only) for tests and partial integrations. |

---

## 10. Failure Modes & Edge Cases

| Scenario | Behavior |
|----------|----------|
| **Missing baseline JSON** | `load_baseline` returns `loaded=False`, empty findings; pipeline may still run; drift treats baseline risk as **0**; PR findings appear as **additions**. |
| **Missing architecture file** | Error string; baseline can still load if JSON exists. |
| **Missing PR analysis** | `loaded=False`, empty findings; **`has_drift`** false → recommendation tends to **approve** (“no changes”) with errors recorded. |
| **Incomplete PR analysis** | Missing `findings` array → empty lists + error; same as sparse PR. |
| **`pr_status` missing or unknown** | Treated as **`new`** after normalization (conservative). |
| **Invalid severity strings** | Normalized to **`medium`** in wrappers; scoring may treat unknown as **0** in `severity_score`. |
| **Conflicting signals** | Mitigations and additions together: recommendation uses **rule order** (critical / net delta / high / thresholds / added count); not a full constraint solver. |
| **Large PRs / noisy diffs** | Drift uses **threat model outputs**, not raw diff size; comment generator **truncates** displayed findings. |
| **Cwd mismatch** | Paths are **`Path.cwd()`-relative**; deployment must run Phase 3 with the same working directory convention as analysis writers. |

---

## 11. Future Improvements (Phase 4+)

- **Persistence:** Store `DriftResult` per PR / commit for **trend lines** and dashboards.
- **Richer risk models:** Weight by exploitability, asset criticality, or rule alignment—not only severity sums.
- **Rule-aware drift:** Join Phase 1 **`SourcedRule`** / Phase 2 violations with drift findings for **unified** PR comments.
- **Feedback loops:** Human labels on false positives to tune thresholds or suppressions.
- **API layer:** FastAPI webhook → `run_phase3_pipeline` → GitHub/Slack clients.
- **Block Kit / richer Slack:** Optional structured payloads while keeping plain-text fallback.
- **Use `base_branch`:** Include target branch in reports and gate thresholds by branch policy.

---

## Appendix A — Package layout (`backend/ai_engine/phase3/`)

```text
phase3/
├── __init__.py
├── orchestrators/
│   └── phase3_orchestrator.py    # run_phase3_pipeline, run_drift_only, run_baseline_only
├── wrappers/
│   ├── baseline_wrapper.py
│   ├── pr_wrapper.py
│   └── output_normalizer.py
├── drift/
│   ├── drift_engine.py
│   ├── recommendation_engine.py
│   └── risk_summarizer.py
├── reporting/
│   ├── pr_comment_generator.py
│   ├── slack_alert_generator.py
│   └── report_formatter.py
├── schemas/
│   ├── baseline.py
│   ├── pr_analysis.py
│   ├── drift.py
│   └── alerts.py
└── utils/
    ├── file_utils.py
    └── severity_utils.py
```

---

## Appendix B — Agent & orchestration context (read-only)

- **`backend/project_analysis/helpers/create_agents.py`** defines **project** and **PR** analysis agents (`meta_orchestrator`, threat sub-agents, PR diff pipeline, etc.). Phase 3 **does not** register agents here; it consumes **artifacts** those runs produce.
- **`backend/project_analysis/meta_orchestrator_agent.py`** orchestrates staged project analysis and defines where **`validated_deduplicated_threat_model.json`** and **`architecture.mmd`** are saved under the project workspace—Phase 3 **aligns** with that layout via `file_utils.analysis_dir`.
- **Policy intelligence** agents (`policy_intelligence.agent_definitions` + `sdk_runner`) power Phase 1/2; same **pattern** (thin orchestrators, typed schemas, errors as lists) is mirrored in Phase 3 for consistency.

---

*This document reflects the Phase 3 implementation under `backend/ai_engine/phase3/`. For the lowest-level behavior, prefer reading `phase3_orchestrator.py`, `drift_engine.py`, `recommendation_engine.py`, and `wrappers/` alongside this file.*
