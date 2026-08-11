---
title: IDE Integration — Developer Guide
tags: [ide, mcp-gateway, hooks, extension-development, nonce, cursor, claude-code, fastapi, plugin]
---

# IDE Integration — Developer Guide

## Architecture

IDE integration has three components:

| Component | Location | Purpose |
|-----------|----------|---------|
| **IDE Extension** | `extension/` | VS Code/Cursor extension — writes hooks and MCP config, manages token lifecycle |
| **MCP Gateway** | `mcp-gateway/` | Node.js service that bridges IDE MCP calls to backend API |
| **IDE Plugin** | `backend/plugins/ide/` | `BaseIDEPlugin` subclass per editor — manages sessions, nonce auth, token refresh |

---

## MCP Gateway

The MCP Gateway (`mcp-gateway/`) runs on port **7001** and serves two roles:

### 1. MCP Server (for IDE AI agents)

The AI agent inside Cursor or Claude Code connects to the MCP server at `https://localhost/mcp/mcp` (via the proxy) and can call:

| MCP Tool | Description |
|----------|-------------|
| `check_policy` | Evaluate an action against org governance policies |
| `get_org_rules` | Retrieve the org's current governance rules |
| `report_violation` | Explicitly report a policy violation from the agent |

The MCP server proxies these calls to `POST /v1/governance/policies/analyze` on the backend.

### 2. Hook Endpoint

Security hooks installed in the editor call:

```
POST https://localhost/mcp/hook/analyze
```

The gateway forwards the hook payload to the backend and returns the verdict to the hook script.

### Running Locally

```bash
cd mcp-gateway
npm install
npm run dev    # starts on :7001 with hot reload
```

Environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `BACKEND_URL` | `http://localhost/api` | Backend API URL |
| `PORT` | `7001` | Port to listen on |

---

## IDE Plugin System (Backend)

IDE integrations use `BaseIDEPlugin` from `plugins/ide/base_ide.py`. This base class provides the full lifecycle automatically:

### Lifecycle Endpoints (auto-provided)

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/v1/plugins/{id}/setup/complete` | POST | Browser OAuth handoff — marks nonce as resolved, issues API key |
| `/v1/plugins/{id}/setup/poll` | GET | Extension polls for token `?nonce=<uuid>` |
| `/v1/plugins/{id}/token/refresh` | POST | Rotate API key (called by extension every 5 min) |
| `/v1/plugins/{id}/heartbeat` | POST | Session heartbeat (called every 60s while editor is open) |
| `/v1/plugins/{id}/sessions` | GET | List active sessions for org |
| `/v1/plugins/{id}/hooks` | GET | Get hook configuration |
| `/v1/plugins/ide/all-hooks` | GET | All IDE hook configs across connected plugins |

### CredentialPolicy for IDE Plugins

```python
credential_policy = CredentialPolicy(
    credential_type=CredentialType.API_KEY,
    supports_refresh=True,
    ttl_seconds=330,           # 5.5 minutes — refresh at 15% TTL remaining
    refresh_threshold_pct=0.15,
)
```

### Creating a New IDE Plugin

Subclass `BaseIDEPlugin` and implement three methods:

```python
from plugins.ide.base_ide import BaseIDEPlugin
from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory

class WindsurfPlugin(BaseIDEPlugin):
    plugin_id = "windsurf"
    display_name = "Windsurf"
    category = PluginCategory.IDE
    capabilities = {
        PluginCapability.SEND_INSTRUCTIONS,
        PluginCapability.RECEIVE_INSTRUCTIONS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.API_KEY,
        supports_refresh=True,
        ttl_seconds=330,
        refresh_threshold_pct=0.15,
    )

    def get_default_hook_config(self):
        return {
            "beforeShellExecution": True,
            "afterFileEdit": True,
            "beforeSubmitPrompt": True,
        }

    def get_token_expiry_minutes(self):
        return 5.5

    async def connect(self, org_id, config, *, user=None):
        return self.persist_connection(
            org_id,
            integration_identifier=f"windsurf-{org_id}",
            config=config,
            connected_by=user["id"] if user else None,
        )

    async def disconnect(self, org_id):
        self.persist_disconnection(org_id)

    async def health_check(self, org_id):
        conn = self.get_connection_status(org_id)
        return {"healthy": conn.get("connected", False)}

plugin = WindsurfPlugin()
```

No router changes needed — the plugin is auto-discovered and all lifecycle endpoints are served automatically.

---

## Nonce Auth Flow (detail)

```
Extension                Backend               Browser
    │                       │                     │
    │─ generate UUID nonce ─▶│                     │
    │                       │ store in             │
    │                       │ ide_setup_tokens      │
    │─ open browser ──────────────────────────────▶│
    │   {FRONTEND_URL}/ide-setup?nonce=<uuid>       │ (OAuth login)
    │                       │◀─ POST setup/complete─│
    │                       │   { nonce, user_token }
    │                       │ generate API key     │
    │                       │ mark nonce resolved  │
    │◀─ GET setup/poll?nonce=<uuid> (every 2s) ────│
    │◀─ { token: "<api-key>" } ────────────────────│
    │ store token                                   │
    │ write mcp.json + hooks.json                   │
```

Nonce expiry: **5 minutes**. The `ide_setup_tokens` table has a `expires_at` column; expired tokens are cleaned up by the Celery Beat task `clean_expired_ide_tokens` (every 5 minutes).

---

## Hook Architecture

Security hooks are JavaScript/shell scripts written to the editor's config directory. The extension writes them on login and regenerates on each token refresh.

### Hook Events (Cursor / VS Code)

| Hook | When it fires |
|------|---------------|
| `beforeShellExecution` | Before a shell command runs |
| `afterShellExecution` | After a shell command completes |
| `beforeMCPExecution` | Before an MCP tool is called |
| `afterMCPExecution` | After an MCP tool returns |
| `beforeReadFile` | Before a file is read by the agent |
| `afterFileEdit` | After a file is written |
| `beforeSubmitPrompt` | Before a prompt is submitted to the AI |
| `stop` | When the agent session ends |

### Hook Events (Claude Code)

| Hook | When it fires |
|------|---------------|
| `PreToolUse` | Before any tool use |
| `PostToolUse` | After any tool use |
| `PostToolUseFailure` | After a tool use failure |
| `UserPromptSubmit` | When the user submits a prompt |
| `Stop` | Session end |
| `SessionStart` | Session begins |
| `SessionEnd` | Session terminates |

### Hook Script Behavior

Each hook calls `POST {MCP_GATEWAY}/hook/analyze` with the event payload. On receiving `"verdict": "block"`, the hook script exits with code `1`, which the IDE interprets as "prevent this action." For `"allow"` or `"warn"`, it exits with `0`.

---

## Extension Development

The VS Code / Cursor extension source is in `extension/`. Key files:

| File | Purpose |
|------|---------|
| `extension/src/extension.ts` | Entry point — registers commands, handles lifecycle |
| `extension/src/auth.ts` | Nonce generation, token polling, login flow |
| `extension/src/hooks.ts` | Hook config generation and writing |
| `extension/src/mcp.ts` | MCP config generation |
| `extension/bin/setup-claude.js` | Claude Code setup script |

### Local Development

```bash
cd extension
npm install
npm run compile    # TypeScript compilation
# Press F5 in VS Code to launch Extension Development Host
```

---

## Session Tracking

Active IDE sessions are tracked in the `ide_sessions` table:

| Column | Description |
|--------|-------------|
| `user_id` | The logged-in user |
| `org_id` | Active organization |
| `ide_type` | `cursor`, `vscode`, or `claude_code` |
| `extension_version` | Version string from the extension |
| `last_heartbeat` | Timestamp of last heartbeat |

Sessions are considered stale after 5 minutes without a heartbeat. The `GET /v1/plugins/{id}/sessions` endpoint only returns active sessions.

---

---

## Cursor Plugin (Backend)

The Cursor plugin (`plugins/ide/cursor/plugin.py`) extends `BaseIDEPlugin` and provides the full IDE lifecycle: nonce auth, token refresh, session heartbeats, and hook configuration.

### Plugin Properties

```python
plugin_id = "cursor"
display_name = "Cursor"
category = PluginCategory.IDE
capabilities = {
    PluginCapability.SEND_INSTRUCTIONS,
    PluginCapability.RECEIVE_INSTRUCTIONS,
    PluginCapability.RECEIVE_EVENTS,
}
credential_policy = CredentialPolicy(
    credential_type=CredentialType.API_KEY,
    supports_refresh=True,
    ttl_seconds=330,          # 5.5 minutes
    refresh_threshold_pct=0.15,
)
```

### Default Hook Configuration

```python
def get_default_hook_config(self):
    return {
        "beforeShellExecution": True,
        "afterShellExecution": True,
        "beforeMCPExecution": True,
        "afterMCPExecution": True,
        "beforeReadFile": True,
        "afterFileEdit": True,
        "beforeSubmitPrompt": True,
        "stop": True,
    }
```

### MCP Configuration Written to Editor

After login, the extension writes `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "cognitivtrust": {
      "type": "streamableHttp",
      "url": "https://localhost/mcp/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

### Session and Token Lifecycle

| Event | Interval | Endpoint |
|-------|----------|----------|
| Token refresh | Every 5 min | `POST /v1/plugins/cursor/token/refresh` |
| Session heartbeat | Every 60s | `POST /v1/plugins/cursor/heartbeat` |
| Hook config refresh | On each token refresh | `GET /v1/plugins/cursor/hooks` |

### hook.js TLS Handling

When using `https://localhost` with a self-signed certificate, `hook.js` sets `rejectUnauthorized: false` automatically for `localhost` / `127.0.0.1` / `::1`. For all other hosts (IP addresses, remote domains), TLS verification is active by default.

To bypass TLS for non-localhost hosts, the extension embeds `--insecure` in the hook command when `ctrust.allowInsecureTLS` is enabled. The hook also respects `CT_INSECURE_TLS=true` as an environment variable.

If you still see **`Backend unreachable — handshake failed`**, verify:
- The API is reachable from the same machine
- `--backend` in `hooks.json` matches your API URL including any path prefix (e.g. `/api`)
- `ctrust.allowInsecureTLS` is enabled if using a non-localhost HTTPS endpoint

### Automated Protocol Tests

```bash
cd extension/tests/hook-protocol
node run-cursor-scenarios.js          # mock — deterministic
node run-cursor-real-backend.js       # live API — needs JWT in ~/.cursor/mcp.json
node run-all.js                       # Cursor mock + Claude mock regression
```

Full detail: [Hook Protocol Testing Guide](hook-protocol-testing.md).

---

## Claude Code Plugin (Backend)

The Claude Code plugin (`plugins/ide/claude_code/plugin.py`) extends `BaseIDEPlugin`, providing the same lifecycle as the Cursor plugin but configured for the Claude Code CLI.

### Plugin Properties

```python
plugin_id = "claude_code"
display_name = "Claude Code"
category = PluginCategory.IDE
credential_policy = CredentialPolicy(
    credential_type=CredentialType.API_KEY,
    supports_refresh=True,
    ttl_seconds=2_592_000,    # 30 days (static token, not auto-refreshed)
)
```

### What Gets Written

**`~/.claude.json`** — MCP server:

```json
{
  "mcpServers": {
    "cognitivtrust": {
      "type": "http",
      "url": "https://localhost/mcp/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

**`~/.claude/settings.json`** — security hooks for `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `SessionStart`, `SessionEnd`.

---

## See Also

- [IDE Integration Overview](overview.md)
- [IDE Integration User Guide](user-guide.md)
- [Hook Protocol Testing Guide](hook-protocol-testing.md)
- [Plugin System — building new plugins](../plugin-system/developer-guide.md)
- [Governance — hook event evaluation](../governance/developer-guide.md)
- [Platform Architecture](../../platform/architecture.md)
