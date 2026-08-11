---
title: Project Analysis — Overview & Knowledge Integration
tags: [project-analysis, threat-modeling, pr-review, stride-ai, bola, idor, knowledge-distillation]
---

# Project Analysis

Project Analysis is the batch, project-wide threat-modeling pipeline. Unlike the runtime [MCP Security Layer](../mcp-security/overview.md), which injects just-in-time security context into an IDE agent loop, Project Analysis runs **offline** over an entire onboarded project and produces persistent artifacts, including:

- `architecture.mermaid` — project architecture diagram.
- `threat_model.json` — pre-verification threat candidates produced by the Threat Modeler and its six sub-agents.
- `validated_deduplicated_threat_model.json` — post-verification, deduplicated findings produced by the Verification Engine.
- `pr_analysis_threat_model.json` — per-PR delta threat model (new / introduced / modified / mitigated findings) produced by the PR Diff Analysis orchestrator and its four sub-agents.

**Dependency changes on pull requests** can additionally invoke the same deterministic **[SCA engine](../sca/overview.md)** (`verify_dependencies` with `source: "pr"`) for supply-chain gates alongside the diff-scoped threat model.

All artifacts are written under `project_workspace/<project_id>/analysis/` via the `mcp__patools__save_analysis_artifact` tool. The pipeline is designed for recall first: missing a true positive is treated as a worse failure than retaining a weak finding with `needs_manual_review: true`.

## Why this doc exists

This page documents:

1. The current pipeline structure and where each agent's behavioral contract lives in the code.
2. The recent knowledge-integration updates to the **PR analysis** path (`backend/project_analysis/agent_helpers/pr_analysis.py`) — two new inline knowledge blocks and three prompt edits that give the PR sub-agents the same security invariants, BOLA / IDOR grid, and exploitability rubric that the baseline pipeline relies on.
3. The design rules that the updates follow so future edits stay consistent.

The code-level behavioral contract already lives at [`backend/project_analysis/agent_helpers/CONTRACTS.md`](../../../backend/project_analysis/agent_helpers/CONTRACTS.md) — treat this doc as the higher-level explanation and the knowledge-integration record; treat `CONTRACTS.md` as the per-agent schema reference.

## Source Code Access (Zero-Clone VFS)

Analysis agents do not read a local git clone. Instead they use **VFS MCP tools** that retrieve code on-demand from VCS provider APIs, caching results ephemerally in Redis (2-hour TTL). No customer source code is ever written to disk.

| Tool | What agents use it for |
|---|---|
| `vfs_glob` | Enumerate files by pattern (e.g. `**/*.py`) |
| `vfs_grep` | Regex search across the codebase |
| `vfs_read_file` | Read a single file's content |
| `vfs_list_directory` | List directory entries |
| `vfs_read_files_batch` | Read multiple files concurrently |
| `vfs_get_repo_info` | Inspect session metadata (ref, provider, tree size) |
| `vfs_list_repos` | List all repos available in this analysis run |

These tools are registered per-analysis-run via `VFSSessionManager` and backed by `VCSContentService`. Rate limiting against VCS provider APIs is handled automatically by `VCSRateLimiter`.

> **Note:** The `project_workspace/{id}/repos/` directory is no longer created. All source code access uses VFS tools via the VCS API. Existing `repos/` directories from before the zero-clone migration are safe to delete.

For full architecture details see [Zero-Clone VCS Gateway](zero-clone-vcs-gateway.md).

---

## Pipeline stages

| Stage         | Purpose                                                   | Agents (module) |
|---------------|-----------------------------------------------------------|-----------------|
| Extraction    | Structural and runtime-config discovery                   | Meta Orchestrator (`meta_orchestrator.py`), Architecture (`architecture.py`), Runtime Configuration (`runtime_configuration.py`) |
| Hypothesis    | Threat candidate identification                           | Threat Modeler supervisor + six sub-agents (`threat_modeler.py`) |
| Verification  | Validate / override / preserve candidates                 | Verification Engine (`verification_engine.py`) |
| PR analysis   | Diff-scoped delta threat model                            | PR Diff Analysis orchestrator + four sub-agents (`pr_analysis.py`) |

Reasoning archetypes that every candidate finding must map to: **Untrusted Input Flow**, **Authorization Invariant**, **Integrity Boundary**, **Runtime Exposure**, **State Machine**, **Dangerous Capability**. A seventh archetype (AI Surface) is used where the project exposes an LLM / agent surface.

```text
Meta Orchestrator
  ├─ Architecture
  ├─ Runtime Configuration
  ├─ Threat Modeler (supervisor)
  │    ├─ UntrustedInputFlow
  │    ├─ AuthorizationInvariant
  │    ├─ IntegrityBoundary
  │    ├─ RuntimeExposure
  │    ├─ StateMachine
  │    └─ DangerousCapability
  └─ Verification Engine → validated_deduplicated_threat_model.json

PR Diff Analysis (on every PR)
  ├─ Diff Structural Impact
  ├─ Threat Impact Analysis
  ├─ Runtime & Config Impact
  └─ Severity Re-evaluation
                                 → pr_analysis_threat_model.json
```

## Baseline analysis (hypothesis + verification)

### Threat Modeler supervisor (`threat_modeler.py`)

The supervisor runs in four phases. Instruction numbering is **sequential 1 → 17** across phases (no `1a / 1b` style). The phases are:

- **Phase 1 — Codebase Manifest Enumeration (items 1-3):** builds a structured file inventory (entry points, middleware, data access, config, services, external integrations, security-sensitive files) using `vfs_glob` / `vfs_grep` / `vfs_read_file` VFS tools across all repos (no local git clone).
- **Phase 2 — Launch Sub-Agents (items 4-6):** launches the six sub-agents in parallel via Task and requires each one to return a coverage report of files examined.
- **Phase 3 — Coverage Gap Analysis (items 7-10):** compares returned coverage against the manifest and launches **supplementary** sub-agent tasks for any uncovered files or components before aggregation.
- **Phase 4 — Aggregation (items 11-17):** dedupes by canonical id / semantic rules, applies category caps, produces the pre-verification threat model, and persists it to `threat_model.json` via `mcp__patools__save_analysis_artifact` (Bash / Write / echo redirection are explicitly forbidden for this artifact).

Each sub-agent is confined to its one reasoning archetype; sub-agents must not verify or override each other's findings.

### Verification Engine (`verification_engine.py`)

Runs in the verification stage only. Its "What you MUST do" list is a sequential **1 → 8** sequence. Key rules baked into the prompt:

- **Preserve-by-default.** A finding is included in `verified_findings` unless it is *provably* a false positive. Minor off-by-a-few-lines or slightly mismatched evidence must be **corrected and kept**, not rejected.
- **`needs_manual_review: true`** replaces rejection whenever exploitability is uncertain.
- **Target rejection rate < 20 %.** Above that, the engine's rejection criteria are too strict by definition.
- **Artifact ownership is strict.** Only the Verification Engine writes `validated_deduplicated_threat_model.json`; only via `mcp__patools__save_analysis_artifact`; always followed by `mcp__patools__list_analysis_outputs`.

### Canonical schemas

All artifacts carry a `schema_version` field:

| Artifact                                         | `schema_version`             |
|--------------------------------------------------|------------------------------|
| Structural / system graph                        | `structural_graph.v1`        |
| Architecture diagram                             | `architecture.v1`            |
| Threat candidate (per sub-agent)                 | `threat_candidate.v1`        |
| Supervisor aggregate                             | `supervisor_aggregate.v1`    |
| Verified threat model                            | `verified_threat_model.v1`   |

Schema strings live in `backend/project_analysis/canonical_schemas.py`.

## PR analysis (`pr_analysis.py`)

The PR Diff Analysis agent receives the git diff, the baseline architecture diagram, and both baseline threat-model artifacts; it runs four sub-agents in parallel, merges their outputs, and persists `pr_analysis_threat_model.json` using the same finding schema as `threat_model.json`.

### Four sub-agents (unchanged surface)

| Sub-agent | Responsibility |
|-----------|----------------|
| `diff_structural_impact` | Maps diff files to architecture nodes; reports impacted components, services, cross-service effects. |
| `threat_impact_analysis` | Decides per-finding `pr_status`: `new` / `introduced` / `modified` / `mitigated`; produces new-finding candidates. |
| `runtime_config_impact` | Reports auth / permission / network-exposure / config changes introduced by the diff. |
| `severity_reevaluation` | Reaggregates severity, applies mitigated / introduced labels, emits the final findings array. |

Only the orchestrator ever calls `save_pr_analysis_artifact`; sub-agents return structured output to the orchestrator and never write artifacts.

### `pr_status` semantics (preserved verbatim)

- `new` — net-new finding, no baseline mapping.
- `introduced` — the PR created a new exploitable instance of a known baseline threat pattern (reference the related baseline finding where possible).
- `modified` — existing baseline finding, but scope / reachability / evidence / exploitability / severity has changed because of the PR.
- `mitigated` — baseline finding fixed or materially reduced by the PR.

## Recent updates — knowledge integration for PR analysis

File edited: `backend/project_analysis/agent_helpers/pr_analysis.py` (this is the only file touched in this change set).

### 1. Two inline knowledge summaries added at module top

These are plain string constants that live next to the prompts they feed. They are not imported from `Knowledge/*.md` — the PR pipeline is intentionally self-contained:

| Constant | Size | Summarizes |
|----------|------|------------|
| `pr_security_checklist` | ~80 lines | Grounding rules (G1-G7), asset tiers (T1-T5), four-check trust-boundary rule, user-journey palette, 19 threat-category invariants, the three-tier × five-vector BOLA / IDOR grid, business-logic classes, mTLS / TLS rules, confused-deputy rules, report-quality rules. |
| `pr_exploitability_rubric` | ~40 lines | Five exploitability dimensions, six numbered FP disqualifiers, eleven non-disqualifiers, five critical rules. |

#### `pr_security_checklist` — major sections

- **Grounding rules G1-G7.** Cite, no invention, explicit uncertainty, ordered evaluation, stay in scope, two-run stability, verbatim evidence. These override any conflicting guidance.
- **Asset tiers T1-T5.** Credentials / regulated data / access-control infra / infra credentials / operational & system data. Severity of any finding must reflect the highest-tier asset affected.
- **Trust boundaries.** Four boundary types (network, process, identity/privilege, data-state); every crossing must be verified against four checks (validation, identity, authorization-for-this-specific-operation, data integrity).
- **19 threat categories.** Authentication, Authorization / IDOR / BOLA, Privilege transitions, Session lifecycle, Token & signature verification, Input validation to dangerous sinks, Egress / SSRF, Dynamic execution, Workflow & state-transition integrity, Concurrency / TOCTOU / atomicity, Quantitative / scheduling-field abuse, Data minimization, Secrets & crypto hygiene, Transport / headers / cookies / CORS, Abuse controls & availability, Audit logging & traceability, Information disclosure & enumeration, Frontend trust boundaries, Dependency & supply-chain hygiene.
- **BOLA / IDOR operational grid.** Three-tier authorization (Authentication → Role → Resource) × five gap vectors (Direct / Indirect / Batch / Nested / Implicit). Each finding must cite the specific tier(s) and vector(s) missing.
- **Business-logic classes.** Race conditions, workflow bypass, state-transition abuse, authority-field trust, idempotency / replay.
- **Transport (mTLS / TLS).** Cert validation, hostname verification, per-service mTLS, TLS ≥ 1.2, rotation / revocation, no private keys in source.
- **Confused deputy.** Identity preservation across hops, per-hop authorization, context integrity, scope limitation.
- **Report quality.** No duplicates, severity reflects asset tier, no speculative findings, no pattern-match-only findings.

#### `pr_exploitability_rubric` — major sections

- **Five dimensions** (evaluated independently): prerequisites, entry point, reliability, impact, likelihood.
- **Classification:** clearly exploitable → TP; borderline → TP with `needs_manual_review: true` (never FP); not exploitable → FP only if a numbered disqualifier applies.
- **Six numbered FP disqualifiers** (the *only* valid FP bases):
  1. Prerequisite is another vulnerability.
  2. Duplicate of higher-severity finding.
  3. Proven dead code.
  4. Vulnerability class inapplicable to this architecture.
  5. Framework auto-prevents the specific attack (generic "framework X is safe" is invalid).
  6. Scanner self-acknowledged as low / no risk.
- **Eleven non-disqualifiers** (common TP-drop mistakes that are explicitly forbidden as FP basis): admin-is-supposed-to-be-powerful, public-by-design, operational-status-is-safe, seed-data-is-dev-only, security-headers-are-best-practice-not-vuln, data-at-rest-is-infra, unreachable-CVE, TOCTOU-is-rare, client-side-check-is-enough, test-file, probably-handled-upstream.
- **Five critical rules:** low exploitability ≠ FP; FP needs a numbered disqualifier; evidence is mandatory (file:line + verbatim snippet); uncertainty defaults to TP with `needs_manual_review: true`; never use a non-disqualifier as FP basis.

### 2. Prompt edits

Three of the five prompts in `pr_analysis.py` were edited; two were left untouched. The existing four sub-agent structure, the four `pr_status` values, and the finding schema are all preserved verbatim.

| Prompt (variable name) | Change | Why |
|------------------------|--------|-----|
| `pr_diff_analysis_prompt` (orchestrator) | (a) Inserts `{pr_security_checklist}` between `## Inputs you receive` and `## What you MUST do`. (b) Adds a new step 3 to `What you MUST do` requiring the orchestrator to verify — *before saving* — that Threat Impact Analysis covered both (i) every baseline finding whose location is touched by the diff, for possible mitigation / modification, and (ii) every diff-touched file, for possible new / introduced threats using the threat categories, BOLA / IDOR grid, trust boundaries, confused-deputy rules, transport rules. Remaining steps renumbered 4-8. | The orchestrator is the only component that sees both baseline findings and diff scope; it is the right place to enforce coverage gates. |
| `threat_impact_analysis_prompt` | (a) Inserts `{pr_security_checklist}` immediately before the existing `Status semantics` block. (b) Adds one binding sentence: *"Use the invariants above when deciding which of the four statuses (`new` / `introduced` / `modified` / `mitigated`) applies to each finding."* (c) The four status definitions are preserved byte-for-byte. | This sub-agent is the single decision point for per-finding `pr_status`; the invariants are the test it applies per status. |
| `severity_reevaluation_prompt` | (a) Inserts `{pr_exploitability_rubric}` immediately after the intro line and before `## Objective`. (b) Adds one rule: *"Only mark a finding as a false positive if one of the numbered disqualifiers above applies and you cite the evidence (file:line + verbatim snippet) for it. Never use any item from the non-disqualifier list as the basis for an FP decision."* | FP drops are the single biggest TP-recall risk; this is where they are made. |
| `diff_structural_impact_prompt` | **Unchanged.** | Pure structural mapping; does not need security invariants. |
| `runtime_config_impact_prompt` | **Unchanged.** | Enumerates auth / permission / network / config deltas; does not produce findings. |

### 3. What was NOT changed

- No new `pr_status` values.
- No new sub-agents, no new orchestration.
- No new canonical schema fields.
- No imports from `Knowledge/knowledge.py`; no references to `Knowledge/distillations/*.md` at runtime — the two inline constants are fully self-contained prompt text.
- No changes to `pr_orchestrator_agent.py`, `pr_canonical_schemas.py`, `pr_diff_service.py`, `tasks/pr_analysis_tasks.py`, or any pipeline wiring.
- No schema changes anywhere.

### 4. How to iterate on the knowledge blocks

`pr_security_checklist` and `pr_exploitability_rubric` are module-level strings in `pr_analysis.py`. To edit:

1. Edit the string content in place (keep grounding rules G1-G7 and the numbered FP disqualifiers list intact — the rest of the prompt refers to them by name).
2. Restart the backend so the agent registration sees the new prompt text.
3. Re-run PR analysis on a representative PR and diff the resulting `pr_analysis_threat_model.json` against the prior run.

Verification after any prompt edit:

```bash
# syntax
python3 -c "import ast; ast.parse(open('backend/project_analysis/agent_helpers/pr_analysis.py').read())"

# interpolation (all five prompts render without KeyError)
cd backend && python3 -c "
from project_analysis.agent_helpers import pr_analysis as m
for n in ['pr_diff_analysis_prompt','diff_structural_impact_prompt','threat_impact_analysis_prompt','runtime_config_impact_prompt','severity_reevaluation_prompt']:
    print(n, len(getattr(m, n)))
"
```

## Design rules for future edits

These rules are why the above edits look the way they do; follow them in any future change to this feature:

1. **Recall over precision.** Never add a rule that would let a sub-agent silently drop a finding. If a finding is uncertain, it must be emitted with `needs_manual_review: true`.
2. **Grounding is mandatory.** Every claim must have `file_path`, `line`, and a verbatim evidence snippet. Pattern-match-only findings are not acceptable.
3. **Sequential numbering.** "What you MUST do" lists are numbered 1, 2, 3 … with no `1a / 1b`.
4. **Numbered FP disqualifiers are closed set.** Six — no more, no less. Anything outside them is a non-disqualifier.
5. **Do not split artifact ownership.** Only the Threat Modeler writes `threat_model.json`. Only the Verification Engine writes `validated_deduplicated_threat_model.json`. Only the PR orchestrator writes `pr_analysis_threat_model.json`. Each uses `mcp__patools__save_analysis_artifact` then `mcp__patools__list_analysis_outputs`; Bash / Write / echo redirection are forbidden for analysis artifacts.
6. **Status semantics are contract, not text.** The four `pr_status` values (`new` / `introduced` / `modified` / `mitigated`) and their definitions are a public contract shared with consumers of `pr_analysis_threat_model.json`. Do not rewrite them without a schema migration.
7. **Knowledge lives with the prompt that uses it.** Inline knowledge in the prompt module (as done in `pr_analysis.py`); do not add hidden imports from `Knowledge/` at runtime.

## Related documentation

- [`backend/project_analysis/agent_helpers/CONTRACTS.md`](../../../backend/project_analysis/agent_helpers/CONTRACTS.md) — per-agent behavioral contract, required metadata, archetype mapping.
- [Zero-Clone VCS Gateway](zero-clone-vcs-gateway.md) — VCS Content Gateway, VFS tools, rate limiting, caching, and compliance details.
- [MCP Security Layer — Overview](../mcp-security/overview.md) — runtime / IDE-side sibling feature.
- [Architecture](../../platform/architecture.md) — where project_analysis fits in the overall service topology.
- [Background Tasks](../background-tasks/overview.md) — how `project_analysis` and `pr_analysis` jobs are queued and executed.
