---
title: MCP Security Layer
tags: [mcp, ide, security, policy, stride, peril, cursor, vscode, environment, configuration, api, rest, reference]
---

# MCP Security Layer

The **MCP Security Layer** is a Model Context Protocol (MCP) feature set that runs alongside the CognitivTrust IDE extension and MCP gateway. It injects structured security context into the model's workflow **before planning**, **after planning**, **before finalizing a diff**, and **before finalizing multi-file changes** — so the assistant reasons about ownership, state, trust boundaries, and cross-file flows while code is still being shaped.

Step-by-step local setup lives in the [IDE MCP setup guide](../ide-integration/mcp-setup.md).

---

## Why It Exists

Most LLM-generated weaknesses are less about missing security knowledge than about **missing attention** at the right moment. The layer does not try to replace secure coding training or exhaustive SAST. Instead it acts as a **just-in-time thinking-pattern injector**: short, task-scoped briefs and gates that align with STRIDE-AI style threat framing, deterministic triage and scoring, and bounded LLM use where natural-language reasoning is required.

---

## Major Components

| Component | Role |
|-----------|------|
| **IDE (Cursor / VS Code)** | Invokes MCP tools in the agent loop; ships inline file payloads for graph review when needed |
| **MCP gateway** (`mcp-gateway`) | Registers security tools, validates payloads (including UTF-8 byte limits), forwards authenticated requests to the backend |
| **Backend** (`backend/services/mcp_security`, `backend/services/sca`) | Orchestrates intent classification, plan critique, diff review, graph review, decision persistence, and **dependency verification (SCA)**; loads YAML knowledge; applies triage, PERIL, and FP suppression |

```text
Developer → IDE agent → MCP tool call
              → MCP gateway (port 7001 locally; often via reverse proxy)
              → POST /v1/mcp_security/…
              → Services + optional policy-intelligence LLM calls
              → Structured response to the agent
```

---

## MCP Tools (v1)

The backend mounts `/v1/mcp_security` only when `MCP_SECURITY_V1_ENABLED=true`. The gateway registers the **core** tools whenever that flag is `true`; **`secure_diff_review`** and **`secure_graph_review`** are additionally gated (see [Configuration](#configuration)). **`verify_dependencies`** is registered only when **`MCP_SECURITY_SCA_ENABLED=true`** on the gateway, and the backend HTTP route returns **403** unless the same flag is **true** there.

| Tool | Phase | LLM role |
|------|--------|----------|
| `secure_intent` | Start of non-trivial work | Single structured call: classify task → assemble brief and `context_id` |
| `secure_plan_check` | After plan, before code | Single call: check plan against required controls from context |
| `verify_dependencies` | **Before package installs** (MCP) or PR dependency changes | **No LLM**; deterministic SCA — OSV + registries, version-aware matching, trust scorecard |
| `secure_diff_review` | Before surfacing a diff | Proposes **candidate** findings; triage, PERIL, and verdict are deterministic |
| `secure_graph_review` | After diff review, when multiple files matter | Deterministic graph + rules; LLM **verifies** top findings only |
| `record_security_decision` | On accept / suppress / defer | No LLM; persists decisions for later suppression |

For how diff review and graph review differ, see [Diff review vs graph review](diff-vs-graph-review.md).

For SCA behavior, caps, request/response fields, and PR reuse, see [SCA — Dependency verification](../sca/overview.md).

---

## Configuration

The MCP Security Layer is controlled primarily by **`MCP_SECURITY_V1_ENABLED`**. It must be set consistently on the **backend** and the **MCP gateway** for tools to register and routes to mount.

### Feature flag and models

| Variable | Default | Description |
|----------|---------|-------------|
| `MCP_SECURITY_V1_ENABLED` | `false` | Master switch for v1 security tools and `/v1/mcp_security` routes |
| `MCP_SECURITY_SCA_ENABLED` | `false` | **Backend and gateway:** exactly `true` enables **`verify_dependencies`** (MCP registration + HTTP). |
| `MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED` | `true` when unset (gateway) | Gateway only: when `false`, `secure_diff_review` is not registered |
| `MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED` | `true` when unset (gateway) | Gateway only: when `false`, `secure_graph_review` is not registered |
| `POLICY_INTELLIGENCE_MODEL_SECURE_INTENT_CLASSIFIER` | `claude-haiku-4-5` | Model for intent classification JSON |
| `POLICY_INTELLIGENCE_MODEL_SECURE_PLAN_CRITIC` | `claude-haiku-4-5` | Model for plan critique JSON |
| `POLICY_INTELLIGENCE_MODEL_SECURE_DIFF_CANDIDATE_GENERATOR` | `claude-haiku-4-5` | Model for diff candidate generation JSON |
| `POLICY_INTELLIGENCE_MODEL_SECURE_GRAPH_VERIFIER` | `claude-haiku-4-5` | Model for per-finding graph verification JSON |

### Context and diff limits

| Variable | Default | Description |
|----------|---------|-------------|
| `MCP_SECURITY_CONTEXT_TTL_HOURS` | `24` | TTL for cached security contexts keyed by `context_id` |
| `MCP_SECURITY_DIFF_MAX_LINES_PER_HUNK` | `400` | Max lines per diff hunk sent into review |
| `MCP_SECURITY_DIFF_MAX_HUNKS_PER_REVIEW` | `5` | Max hunks processed per `secure_diff_review` call |
| `MCP_SECURITY_PERIL_BLOCK_THRESHOLD` | `8` | Minimum total PERIL score to emit a **block** verdict |
| `MCP_SECURITY_PERIL_WARN_THRESHOLD` | `7` | Minimum total PERIL score to emit a **warn** verdict |

### Graph review limits

| Variable | Default | Description |
|----------|---------|-------------|
| `MCP_SECURITY_GRAPH_MAX_FILES` | `64` | Max inline files per `secure_graph_review` request |
| `MCP_SECURITY_GRAPH_MAX_FILE_BYTES` | `16384` | Max UTF-8 bytes per file (16 KiB) |
| `MCP_SECURITY_GRAPH_MAX_TOTAL_BYTES` | `524288` | Max UTF-8 bytes across all files (512 KiB) |
| `MCP_SECURITY_GRAPH_MAX_LLM_CALLS` | `20` | Cap on verifier LLM calls per review (top-by-PERIL) |
| `MCP_SECURITY_GRAPH_SLICE_BUDGET_BYTES` | `12288` | Subgraph slice byte budget passed to the verifier (12 KiB) |

### Gateway connectivity

| Variable | Typical local value | Description |
|----------|---------------------|-------------|
| `BACKEND_URL` | `http://localhost:8000` | Base URL for FastAPI (gateway forwards tool calls here) |
| `PORT` | `7001` | Port the MCP gateway listens on |

---

## API Reference

Router prefix: **`/v1/mcp_security`**. Routes are included only when `MCP_SECURITY_V1_ENABLED=true`. Callers must be authenticated; intent, plan check, diff review, and graph review require **`governance:analyze`**; **`verify_dependencies`** requires **`governance:analyze`** and **`MCP_SECURITY_SCA_ENABLED=true`** on the backend; recording decisions requires **`governance:write`**.

### HTTP Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/v1/mcp_security/intent` | Run `secure_intent`; returns brief and `context_id` |
| `POST` | `/v1/mcp_security/plan_check` | Run `secure_plan_check` against a prior context |
| `POST` | `/v1/mcp_security/diff_review` | Run `secure_diff_review` on a unified diff |
| `POST` | `/v1/mcp_security/graph_review` | Run `secure_graph_review` on inline files |
| `POST` | `/v1/mcp_security/verify_dependencies` | Run deterministic SCA (`verify_dependencies`) |
| `POST` | `/v1/mcp_security/decisions` | Persist `record_security_decision` (HTTP 201 on success) |

For request and response field definitions, see `backend/api/v1/schemas/mcp_security.py`.

### MCP Gateway Tools

The gateway registers MCP tools whose names match the user-facing tool IDs. Each tool forwards to the corresponding backend route.

| MCP tool name | Backend route |
|---------------|----------------|
| `secure_intent` | `POST /v1/mcp_security/intent` |
| `secure_plan_check` | `POST /v1/mcp_security/plan_check` |
| `secure_diff_review` | `POST /v1/mcp_security/diff_review` |
| `secure_graph_review` | `POST /v1/mcp_security/graph_review` |
| `verify_dependencies` | `POST /v1/mcp_security/verify_dependencies` |
| `record_security_decision` | `POST /v1/mcp_security/decisions` |

Implementation entry points:

- Gateway: `mcp-gateway/src/mcpServer.ts`
- Routes: `backend/api/v1/routes/mcp_security.py`
- Services: `backend/services/mcp_security/`, `backend/services/sca/`

### Error Model

Typed errors inherit from `MCPSecurityError` and map to HTTP or to **successful fallbacks** depending on the tool (for example, missing or cross-tenant `context_id` may yield a synthetic context path instead of a 404). The only error that should surface as **500** is a broken knowledge YAML set (`KnowledgeLoadError`).

Gateway-side validation failures are returned as MCP tool errors (`isError: true` with a short message).

---

## Platform Context vs Zero Config

With org and project workspaces, rules and signals can sharpen briefs and scoring. Without them, the services still return useful defaults (universal controls, default briefs, file-backed decisions under `.cognitivetrust/`). Merge order for rules is **defaults → org → project**.

---

## See Also

- [SCA — Dependency verification](../sca/overview.md)
- [Diff review vs graph review](diff-vs-graph-review.md)
- [Developer Guide — repo layout, testing, security notes](developer-guide.md)
- [MCP Setup (IDE)](../ide-integration/mcp-setup.md)
- [Environment Variables](../../development/environment-variables.md)
