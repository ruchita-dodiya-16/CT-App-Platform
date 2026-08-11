---
title: MCP Security Layer Setup Guide
tags: [ide, mcp, setup, architecture, troubleshooting, cursor, claude-code]
---

# MCP Security Layer Setup Guide

This guide explains how to set up, run, and troubleshoot the Model Context Protocol (MCP) Security Layer locally. It is intended for engineers who need to get the MCP system running end-to-end for development or testing.

For conceptual architecture, tool behavior, and API reference, see the [MCP Security Layer documentation](../mcp-security/overview.md).

## 1. Architecture Overview

The MCP Security Layer acts as a **just-in-time thinking-pattern injector** for AI coding assistants. It intercepts the model's reasoning loop at three specific moments—right before it plans, right before it writes, and right before it commits—and injects security context.

### High-Level System Design

The system consists of three main components:

1. **IDE Extension (Cursor/VS Code)**: Intercepts AI actions and forwards them to the local MCP Gateway.
2. **MCP Gateway (Node.js)**: A local server running internally on port `7001` that exposes the MCP security tools (`secure_intent`, `secure_plan_check`, `verify_dependencies`, `secure_diff_review`, `secure_graph_review`, `record_security_decision`) to the IDE via the proxy.
3. **Backend API (FastAPI)**: The core intelligence engine that evaluates the actions against organizational policies, threat models, and PERIL scoring rules.

### How It Integrates

```
Developer prompts AI in IDE
            │
            ▼
AI Agent calls MCP tool (e.g., secure_intent)
            │
            ▼
MCP Gateway (via proxy) proxies request
            │
            ▼
Backend API (localhost:8000/v1/mcp_security/*)
            │
            ▼
Backend evaluates context, rules, and LLM critique
            │
            ▼
AI Agent receives security brief and adjusts plan
```

## 2. Setup Guide (Step-by-Step)

### Prerequisites

* Node.js (v18+)
* Python 3.10+
* Docker (for the backend database)
* Cursor or VS Code

### Installation Steps

1. **Clone the repository and install backend dependencies:**
   ```bash
   git clone <repo-url>
   cd platform/backend
   pip install -r requirements.txt
   ```

2. **Install MCP Gateway dependencies:**
   ```bash
   cd ../mcp-gateway
   npm install
   ```

3. **Install IDE Extension dependencies:**
   ```bash
   cd ../cognitivtrust-1.0.0/extension
   npm install
   ```

### Environment Variables

You must enable the MCP Security Layer feature flags in both the backend and the gateway.

**Backend (`backend/.env`):**
```env
MCP_SECURITY_V1_ENABLED=true
POLICY_INTELLIGENCE_MODEL_SECURE_INTENT_CLASSIFIER=claude-haiku-4-5
POLICY_INTELLIGENCE_MODEL_SECURE_PLAN_CRITIC=claude-haiku-4-5
POLICY_INTELLIGENCE_MODEL_SECURE_DIFF_CANDIDATE_GENERATOR=claude-haiku-4-5
POLICY_INTELLIGENCE_MODEL_SECURE_GRAPH_VERIFIER=claude-haiku-4-5
```

**MCP Gateway (`mcp-gateway/.env`):**
```env
MCP_SECURITY_V1_ENABLED=true
MCP_SECURITY_SCA_ENABLED=true
BACKEND_URL=http://localhost:8000
PORT=7001
BRAIN_DIRECT_TOOLS_ENABLED=false
```

`MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED` and `MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED` default to **on** when unset (`true`). **`MCP_SECURITY_SCA_ENABLED`** defaults to **off** unless set to `true` on **both** the gateway and the backend — required for **`verify_dependencies`**. Set either sub-flag to `false` to omit that tool from `tools/list` while keeping the master flag on. `BRAIN_DIRECT_TOOLS_ENABLED` defaults to **off** so Cursor sees only the platform MCP tools; Brain context still flows internally through `secure_intent`, `secure_plan_check`, `secure_diff_review`, and `verify_dependencies`. Those responses include `brain_context.developer_guidance`, a ranked developer-facing summary that tells the agent which Brain signals matter and how they should affect the plan, tests, dependency choice, or review. Turn direct Brain tools on only for advanced diagnostics or smoke tests that intentionally need `brain.*` tools. See [MCP Security overview](../mcp-security/overview.md#configuration) and [SCA overview](../sca/overview.md).

### How to Run Locally

To run the system end-to-end, you must start the services in the following order:

1. **Start the Backend API:**
   ```bash
   cd backend
   uvicorn api.app:app --reload --port 8000
   ```

2. **Start the MCP Gateway:**
   ```bash
   cd mcp-gateway
   npm run dev
   ```
   *The gateway should log that it is listening on port 7001 and has registered the MCP security tools (count depends on sub-flags; with SCA enabled, up to six tools including `verify_dependencies`).*

3. **Install and Connect the IDE Extension:**
   * Build the extension: `cd cognitivtrust-1.0.0/extension && npm run package`
   * Install the generated `.vsix` file in Cursor/VS Code.
   * The extension will automatically connect to `https://localhost/mcp`.

## MCP Gateway URL by Deployment Mode

The MCP gateway is a separate service from the backend API. Use the correct URL for your deployment:

| Deployment Mode | MCP URL to use in IDE config |
|----------------|------------------------------|
| **Local (IP mode, no domain)** | `https://localhost/mcp` |
| **VM with IP only** | `https://<vm-ip>/mcp` |
| **Domain mode** (`DOMAIN_MCP` set) | `https://mcp.<yourdomain>/mcp` |
| **Direct (Docker network only)** | `http://mcp-gateway:7001/mcp` |

!!! warning "Do not use the API URL for MCP"
    The MCP gateway is NOT the same as the backend API. Using `https://api.yourdomain.com/mcp` or `{API_BASE}/mcp` will return 404. Always use `MCP_GATEWAY_URL` or the path-based `/mcp` on the proxy host.

The `/ide-config` API endpoint (`GET /api/v1/governance/ide-config`) now returns the correct MCP URL automatically when `mcp_url` is passed or `MCP_GATEWAY_URL` is configured.

## 3. Troubleshooting

If the MCP system is not working as expected, check the following common failure modes:

### 1. Tools Not Showing Up in IDE

* **Symptom:** The AI agent says it cannot find the `secure_intent` tool.
* **Cause:** The `MCP_SECURITY_V1_ENABLED` flag is missing or set to `false` in the `mcp-gateway/.env` file.
* **Fix:** Ensure the flag is set to `true` and restart the gateway.

### 2. Gateway Cannot Connect to Backend

* **Symptom:** The IDE shows a "Connection Refused" error when calling an MCP tool.
* **Cause:** The backend is not running, or the `BACKEND_URL` in the gateway's `.env` is incorrect.
* **Fix:** Verify the backend is running on port 8000. Check the gateway logs for `ECONNREFUSED`.

### 3. Backend Returns 404 for MCP Routes

* **Symptom:** The gateway logs show a 404 error from the backend when proxying a tool call.
* **Cause:** The `MCP_SECURITY_V1_ENABLED` flag is missing or set to `false` in the `backend/.env` file. The router is not included.
* **Fix:** Ensure the flag is set to `true` in the backend and restart Uvicorn.

### 4. Context Not Found Error

* **Symptom:** The `secure_plan_check` tool returns a `ContextNotFoundError`.
* **Cause:** The `context_id` provided by the model has expired or does not exist.
* **Fix:** The model must call `secure_intent` first to generate a valid `context_id`. If testing manually, ensure you use a fresh `context_id`.

### Logs and Signals to Check

* **Gateway Logs:** Run `npm run dev` in the `mcp-gateway` directory to see all incoming tool calls and their payloads.
* **Backend Logs:** Check the Uvicorn output for FastAPI request logs, LLM prompt generation, and Pydantic validation errors.
* **IDE Output Panel:** In Cursor/VS Code, open the Output panel and select the "CognitivTrust" channel to view extension-level logs and connection status.

### MCP returns 404

1. Verify the `mcp-gateway` container is running: `docker compose ps mcp-gateway`
2. Check container logs: `docker compose logs mcp-gateway`
3. Verify you are NOT using the API host URL (`/api/...`) — use `MCP_GATEWAY_URL` instead
4. Check proxy health: `curl -k https://<host>/health/mcp` — should return `{"ok":true}`
5. If on an older proxy version, the `/mcp/` rewrite may strip the path prefix — update the proxy container (fixed in v4.0.1)
