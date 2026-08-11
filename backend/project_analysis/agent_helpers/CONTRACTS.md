# Project Analysis Agent Behavioral Contracts

This directory defines the **behavioral contract** for every agent in the pipeline. Each agent module provides: description, system prompt, output schema, reasoning instructions, tool usage rules, and separation-of-concerns boundaries.

## Pipeline stages

| Stage        | Purpose                          | Agents |
|-------------|-----------------------------------|--------|
| Extraction  | Structural and config discovery   | Meta Orchestrator, Architecture, Runtime Configuration |
| Hypothesis  | Threat candidate identification   | Threat Modeler (supervisor), UntrustedInputFlow, AuthorizationInvariant, IntegrityBoundary, RuntimeExposure, StateMachine, DangerousCapability, AISurface |
| Verification| Validate and override findings    | Verification Engine |
| Reporting   | Deterministic postprocess, persist| (Deterministic postprocess; not an agent) |

## Schema version tags

All agent outputs MUST include `schema_version` for machine parsing and validator compatibility.

| Artifact / output type     | Version tag                |
|----------------------------|----------------------------|
| Structural / system graph  | `structural_graph.v1`      |
| Architecture diagram       | `architecture.v1`          |
| Threat candidate (per agent)| `threat_candidate.v1`     |
| Supervisor aggregate       | `supervisor_aggregate.v1`  |
| Verified threat model      | `verified_threat_model.v1` |

## Required metadata (findings)

Every finding that references code MUST include:

- `commit_sha`: string (or empty if unavailable)
- `repo`: string (full_name or repo_id)
- `file_path`: string (normalized, relative to repo root)
- `line`: integer (1-based)
- `file_hash`: string (optional; content hash for the file or line range for reproducibility)

## Seven core reasoning archetypes (threat agents)

Threat sub-agents MUST map each finding to exactly one:

1. **Untrusted input flow** — data flow from untrusted source to sensitive sink without mediation
2. **Authorization invariant** — privileged action not gated by correct policy check
3. **Integrity boundary** — trust boundary crossed without verification
4. **Runtime exposure** — mismatch between assumed and actual runtime exposure
5. **State machine misuse** — invalid or unsafe state transition
6. **Dangerous capability reachability** — high-risk capability reachable by low-trust actor
7. **AI surface abuse** — LLM/agent-mediated action or data access lacking prompt, tool, retrieval, or output trust controls

## Invariant reasoning (structured)

For each finding, threat agents MUST state:

- **Invariant**: the security property that must hold
- **Violation**: how the code violates it
- **Evidence**: list of file_path:line or code snippets
- **Uncertainty**: if not high confidence, set `needs_manual_review: true`

## Tool usage rules (all agents)

In the Claude Agent SDK, project-analysis MCP tools are registered with the **`mcp__patools__*`** prefix (for example **`mcp__patools__save_analysis_artifact`**, **`mcp__patools__list_analysis_outputs`**, **`mcp__patools__validate_mermaid_diagram`**, **`mcp__patools__read_analysis_artifact`**, **`mcp__patools__list_project_workspace`**). Stage agents that own analysis artifacts must invoke those names; do not use Bash or shell to write files under `project_workspace/<project_id>/analysis/`.

- **list_project_workspace** / **`mcp__patools__list_project_workspace`**: Safe, OS-agnostic directory/file listing only inside `project_workspace/<project_id>`. Use it to inspect `repos/`, `runtime_configs/`, `inputs/`, `analysis/`, or subdirectories before choosing files to read. If it returns `ACCESS BLOCKED` or `NOT ACCESSIBLE`, the path must be treated as unavailable.
- **read**: Use liberally for thorough analysis. Read files directly when they are in relevant manifest categories — do not rely solely on grep. Grep cannot detect absence of security controls; reading is required.
- **grep**: Use many patterns per scan, not just one or two. Combine with read for comprehensive coverage. Grep for broad patterns first, then read matching files.
- **glob**: Use to enumerate all source files across all repos. Build a comprehensive file inventory before starting analysis.
- **file_search**: Use when a semantic path is known; retrieve only that path or minimal context.
- **write**: Only for writing graph artifacts or intermediate outputs as specified in your output contract. Do not modify source code.
- **bash**: Forbidden unless explicitly allowed in your contract (e.g. running a linter). Do not run git or network commands.
- **Task**: Only the Threat Modeler (supervisor) may delegate to sub-agents via Task. Sub-agents do not orchestrate.

Special rule: the **Meta Orchestrator** must **not** call **`mcp__patools__list_project_workspace`**, just like it must not call artifact ownership tools such as **`mcp__patools__save_analysis_artifact`**, **`mcp__patools__read_analysis_artifact`**, **`mcp__patools__validate_mermaid_diagram`**, or **`mcp__patools__list_analysis_outputs`**. Worker agents may use those tools when needed for safe workspace-local inspection and artifact I/O.

Stop searching when: (1) you have systematically covered all files in the manifest relevant to your archetype, or (2) you have exhausted the allowed scope (repo/category cap), or (3) the task explicitly signals completion. Do NOT stop early because you found "enough" findings — maximize recall.

## Separation of concerns

- **Extraction agents** do NOT label vulnerabilities or assign severity; they produce structure and config only.
- **Hypothesis agents** do NOT verify other agents' findings; they produce threat candidates only.
- **Verification agent** does NOT produce new threat hypotheses; it only validates, overrides severity, or marks needs_manual_review.
- **No agent** performs orchestration except the Meta Orchestrator; no agent runs git or clone operations.
