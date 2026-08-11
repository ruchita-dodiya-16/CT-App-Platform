---
title: MCP Security Layer — Developer guide
tags: [mcp, development, backend, mcp-gateway, testing]
---

# Developer guide

This page is for engineers extending, debugging, or testing the MCP Security Layer. Product-oriented setup steps are in [MCP setup](../ide-integration/mcp-setup.md); conceptual overview is in [Overview](overview.md). Dependency scanning is documented in [SCA — Dependency verification](../sca/overview.md).

## Repository layout

| Area | Path | Notes |
|------|------|--------|
| MCP gateway tools and Zod validation | `mcp-gateway/src/mcpServer.ts` | Feature-gated registrations; UTF-8 byte refinements for large strings. |
| Gateway tests | `mcp-gateway/src/mcpSecurity.test.ts` | Tool list, schema edge cases, auth forwarding. |
| HTTP router | `backend/api/v1/routes/mcp_security.py` | `/v1/mcp_security/*`, RBAC, `AgentTrace` persistence. |
| Request/response schemas | `backend/api/v1/schemas/mcp_security.py` | Strict Pydantic models for all MCP security operations, including `verify_dependencies`. |
| Core services | `backend/services/mcp_security/` | Intent, plan check, diff review, graph review, decision, stores, triage, PERIL, FP suppression, diff pre-scan, brief renderer, rules merger, LLM JSON contracts. |
| SCA engine | `backend/services/sca/` | Deterministic `verify_dependencies` (OSV + registries, versioning, trust scorecard); shared by MCP and PR paths. |
| Graph indexer and rules | `backend/services/mcp_security/graph_review/` | Virtual repo, AST indexers, detector catalog, subgraph slicing. |
| YAML knowledge | `backend/services/mcp_security/knowledge/` | Question packs, controls, triage tree, PERIL config, FP rules, E.8 checklist. |
| LLM system prompts | `backend/ai_engine/policy_intelligence/agent_helpers/` | `secure_*` classifier, critic, candidate generator, graph verifier modules. |
| Agent registration | `backend/ai_engine/policy_intelligence/agent_definitions.py`, `sdk_runner.py` | Model keys and `PolicyAgentKey` literal. |
| API integration tests | `backend/tests/api/test_mcp_security_routes.py` | End-to-end HTTP coverage (includes `verify_dependencies`). |
| Service unit tests | `backend/tests/services/mcp_security/` | Deterministic components and orchestrators. |
| SCA tests | `backend/tests/services/sca/` | Engine, versioning, PR pipeline, metrics, and no-network fixtures. |

## Local development workflow

1. **Backend:** enable `MCP_SECURITY_V1_ENABLED` and model env vars (see [Configuration in Overview](overview.md#configuration)), run the API on port `8000`.
2. **Gateway:** set the same flag, `BACKEND_URL`, and `PORT=7001`, then `npm run dev` in `mcp-gateway`.
3. **IDE:** build and install the extension VSIX so the agent targets your gateway (see [MCP setup](../ide-integration/mcp-setup.md)).

When switching between a deployed dev stack and localhost, align extension constants for `API_BASE_URL` / `FRONTEND_URL` with the environment you are testing.

## Iterating on knowledge artifacts

Rules, STRIDE-AI packs, triage definitions, and PERIL tables live under **`backend/services/mcp_security/knowledge/`** as YAML. The loader caches parsed content.

1. Edit the relevant YAML (for example `stride_ai_question_packs.yaml` or `peril_scoring.yaml`).
2. **Restart the FastAPI process** so the cache reloads.
3. Exercise the tool from the IDE or call the HTTP API directly.

## Iterating on LLM prompts

Prompt bodies and descriptions live in **`backend/ai_engine/policy_intelligence/agent_helpers/`** in the `secure_*` modules.

1. Edit the prompt template or description string.
2. Restart the backend.
3. Inspect logs for the JSON contract returned by `run_json_agent`; invalid JSON falls back per service (see each orchestrator).

## Determinism and test seams

Automated tests typically stub:

- `policy_intelligence.agent_json.run_json_agent` (or the shared fixture used in graph review tests).
- File-backed `context_store` and `decision_store` where isolation matters.
- Knowledge getters after `reload_knowledge()` in unit tests.

Graph review tests may override database-related autouse fixtures when the service under test does not touch Postgres.

## Security and privacy notes

- **Authentication and RBAC:** Routes use `get_current_user` and `require_org_permission`; do not bypass these when adding endpoints.
- **Multi-tenant file paths:** Context and decision stores resolve paths under org/project workspace roots (or `.cognitivetrust` for zero-config). Path handling must remain safe on **Windows** (including long `\\?\` paths) — use the same normalization patterns as existing store code when extending I/O.
- **Gateway bounds:** Prefer **UTF-8 byte** limits in the gateway for user-controlled strings so Zod `max()` on JavaScript string length cannot under-estimate payload size.
- **LLM containment:** Verdict authority for diff review stays in deterministic triage and PERIL; the LLM proposes structured candidates only. Graph review uses the LLM as a **per-finding verifier** on a bounded slice.
- **Defense in depth:** Consider redaction/masking for any new code paths that send large free-text fields to external models.

## Implementation status

v1 ships with the six tools in [Overview](overview.md) when all sub-flags are on (**`verify_dependencies`** only if **`MCP_SECURITY_SCA_ENABLED=true`** on gateway and backend), graph review indexer/detector, gateway registration behind the master flag, and suites under `backend/tests/services/mcp_security/` and `backend/tests/services/sca/`. Tier-2 graph rules that need richer analysis may exist as catalog placeholders until indexer capabilities land; consult `graph_review` module comments for current behavior.
