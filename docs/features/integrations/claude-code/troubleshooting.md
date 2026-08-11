---
title: Claude Code Integration — Troubleshooting
tags: [claude-code, troubleshooting, hooks, mcp, npm, authentication, governance, tls]
description: Diagnose and fix common Claude Code integration problems — installation, authentication, hooks, MCP, and governance verdicts.
---

# Claude Code Integration — Troubleshooting

## Installation Issues

### "Plugin 'claude_code' not found" During Setup

**Cause:** The backend URL is wrong, or the backend is not running.

**Fix:**
1. Verify the `--backend` URL is correct
2. Test connectivity:
   ```bash
   curl -s https://api.yourdomain.com/v1/health
   ```
3. If using `localhost`, try:
   ```bash
   curl -s https://localhost/api/v1/health
   ```
4. Ensure `claude_code` appears in the plugin list:
   ```bash
   curl -s https://api.yourdomain.com/v1/plugins | grep claude_code
   ```

---

### "Cannot find module" Error

**Cause:** Running `node extension/bin/setup-claude.js` from the wrong directory.

**Fix:** Run from the repository root:
```bash
cd /path/to/platform
node extension/bin/setup-claude.js --backend ... --mcp ... --frontend ...
```

---

### `npx` Fails to Download Package

**Cause:** npm registry issue or Node.js version too old.

**Fix:**
1. Verify Node.js version: `node --version` — must be ≥ 24 for the npm package
2. Try with explicit package scope:
   ```bash
   npx @cognitivtrust/cognitivtrust-claude --backend ...
   ```
3. If on a private registry, install globally first:
   ```bash
   npm install -g cognitivtrust-claude
   cognitivtrust-claude --backend ...
   ```

---

## Authentication Issues

### Browser Doesn't Open

**Fix:** The CLI prints the full login URL to the terminal. Copy-paste it manually:
```text
If the browser didn't open, visit this URL manually:
  https://app.yourdomain.com/auth?ide_nonce=…&ide=claude_code
```

---

### Token Poll Times Out (5 Minutes)

**Cause:** Login was not completed in the browser within the 5-minute window.

**Fix:** Re-run the setup command and complete the browser login promptly.

---

### TLS Certificate Error

| Scenario | Fix |
|----------|-----|
| `localhost` / `127.0.0.1` | Automatically handled — no action needed |
| IP address (e.g. `https://192.168.1.10/api`) | Add `--insecure` flag |
| Domain with self-signed cert | Add `--insecure` flag or `COGNITIVTRUST_INSECURE=true` |

```bash
# For IP addresses or self-signed certs on non-localhost hosts
COGNITIVTRUST_INSECURE=true npx cognitivtrust-claude \
  --backend  https://192.168.1.10/api \
  --mcp      https://192.168.1.10/mcp \
  --frontend https://192.168.1.10/app
```

---

## Hook Issues

### Hooks Not Firing

**Symptom:** No governance evaluation happens; no notices injected into Claude's responses.

**Diagnose:**
```bash
# Check hooks are present in settings
cat ~/.claude/settings.json | grep -A 3 cognitivtrust

# Check MCP is present
cat ~/.claude.json | grep -A 5 cognitivtrust
```

**Fix:** Re-run setup:
```bash
npx cognitivtrust-claude \
  --backend  https://api.yourdomain.com \
  --mcp      https://mcp.yourdomain.com \
  --frontend https://app.yourdomain.com
```

Then restart Claude Code to pick up the config changes.

---

### All Verdicts Are "Allow" (Monitor Mode)

**Cause:** Your org's governance mode is set to **Monitor** — log only, no blocking.

**Fix:** An org admin must enable Enforce mode:
1. Log in to the CognitivTrust web app
2. Go to **Governance → Configuration**
3. Set **Enforcement Mode** to **Enforce**
4. Save

---

### Hook Blocked Something Incorrectly (False Positive)

**Fix:**
1. Note the block reason shown by Claude
2. In the Claude Code terminal, you can include `[report false positive]` in your next message
3. Or report it in the CognitivTrust web app under **Governance → Sessions → [session] → Flag**

Your org admin can adjust the governance constitution to reduce false positives.

---

### Hooks Slow Down Claude Noticeably

**Cause:** The CognitivTrust backend is taking too long to respond to hook evaluations.

**Diagnose:**
```bash
# Test hook endpoint latency
time curl -s -X POST https://api.yourdomain.com/v1/governance/policies/analyze \
  -H "Content-Type: application/json" \
  -d '{"event_type":"UserPromptSubmit","prompt":"test"}'
```

**Fix:**
1. Verify backend health: `curl https://api.yourdomain.com/v1/health`
2. Check Celery workers: `docker compose logs celery-worker`
3. Hooks are designed to fail-open (allow) if the timeout threshold is exceeded — normal Claude operation continues

---

## MCP Issues

### MCP Tools Not Available in Claude

**Symptom:** `check_policy`, `get_org_rules`, `report_violation` aren't available.

**Fix:**
1. Verify the MCP config was written:
   ```bash
   cat ~/.claude.json | python3 -m json.tool | grep -A 5 cognitivtrust
   ```
2. Test MCP server connectivity:
   ```bash
   curl -s https://mcp.yourdomain.com/v1/health
   ```
3. Re-run setup if `~/.claude.json` is missing the entry
4. Restart Claude Code: close all Claude windows and reopen

---

### MCP Server "Connection refused" or 404

**Cause:** `--mcp` URL is pointing to the wrong server.

**Fix:**
1. Verify the MCP server URL is the dedicated MCP server (not the main API):
   ```bash
   curl -s https://mcp.yourdomain.com/v1/health
   # Should return: {"status": "ok"}
   ```
2. Update your setup with the correct MCP URL and re-run

---

## Session Issues

### Session Not Appearing in Dashboard

**Cause:** Session events are delivered asynchronously — there may be a short delay.

**Fix:** Wait 1–2 minutes and refresh the **Governance → Sessions** page.

If sessions are consistently missing:
1. Verify the hook is firing:
   ```bash
   # Check recent hook log entries
   grep "cognitivtrust" ~/.claude/settings.json
   ```
2. Verify backend connectivity from your machine
3. Check backend logs: `docker compose logs backend | grep claude_code`

---

## Advanced Diagnostics

### Inspect What Was Written

```bash
# Full MCP config
cat ~/.claude.json

# Full settings (hooks)
cat ~/.claude/settings.json
```

### Manual Hook Test

```bash
# Simulate a UserPromptSubmit hook call
curl -X POST https://api.yourdomain.com/v1/governance/policies/analyze \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{"event_type": "UserPromptSubmit", "prompt": "Write a function to hash passwords"}'
```

Expected response: JSON with `verdict` field (`allow`, `warn`, or `block`).

### Re-run Setup (Idempotent)

Always safe to re-run:
```bash
npx cognitivtrust-claude \
  --backend  https://api.yourdomain.com \
  --mcp      https://mcp.yourdomain.com \
  --frontend https://app.yourdomain.com
```

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [Detailed Installation Guide](../claude-install.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
- [Hook Protocol Testing](../../ide-integration/hook-protocol-testing.md)
