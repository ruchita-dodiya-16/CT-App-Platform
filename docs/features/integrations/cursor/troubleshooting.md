---
title: Cursor Integration — Troubleshooting
tags: [cursor, troubleshooting, extension, hooks, mcp, authentication, governance]
description: Diagnose and fix common Cursor IDE integration problems — connection, hooks, MCP, and governance verdicts.
---

# Cursor Integration — Troubleshooting

## Installation Issues

### Extension Not Found in Marketplace

**Cause:** The extension may not be published publicly, or is distributed as a `.vsix` file.

**Fix:** Ask your admin for the `.vsix` file, then install via:
- Extensions panel → **"..."** menu → **Install from VSIX...**

---

### Extension Installed but Not Activating

**Cause:** Cursor version incompatibility or Node.js missing.

**Fix:**
1. Verify Cursor is up to date
2. Check the **Output** panel (View → Output → select "CognitivTrust" from dropdown) for error messages
3. Reload Cursor: `Ctrl+Shift+P` / `Cmd+Shift+P` → **Developer: Reload Window**

---

## Authentication Issues

### Browser Doesn't Open for Login

**Fix:** The extension prints the login URL to the **Output** panel. Copy-paste it manually into your browser.

### "Plugin 'cursor' not found" During Login

**Cause:** The backend is not running, the `ctrust.backendUrl` is wrong, or the cursor plugin is not configured on the backend.

**Fix:**
1. Verify the backend URL: check `ctrust.backendUrl` in Settings
2. Test connectivity:
   ```bash
   curl https://your-backend-url/v1/health
   ```
3. Ensure `cursor` appears in the plugin list:
   ```bash
   curl https://your-backend-url/v1/plugins
   ```

---

### Token Poll Times Out (5 Minutes)

**Cause:** Login was not completed in the browser within 5 minutes.

**Fix:** Re-run the sign-in process from the Cursor status bar → **Sign In**. Complete the browser login promptly after the URL opens.

---

### TLS Certificate Error

| Scenario | Fix |
|----------|-----|
| `localhost` URL | Automatically handled — no action needed |
| IP address (e.g. `192.168.1.10`) | Add `"ctrust.insecure": true` to settings.json |
| Domain with self-signed cert | Add `"ctrust.insecure": true` to settings.json |

!!! warning
    `ctrust.insecure` disables all TLS certificate validation. Only use on private/internal networks.

---

### Status Bar Shows "Disconnected" After Login

**Cause:** The API key stored by the extension is invalid or expired.

**Fix:**
1. Click the status bar item → **Sign Out**
2. Click again → **Sign In**
3. Complete the fresh login flow

---

## Governance Hook Issues

### Hooks Not Firing

**Symptom:** Prompts and tool calls aren't being evaluated; no governance notices appear in Cursor.

**Fix:**
1. Open Command Palette → **CognitivTrust: Check Hook Status**
2. If hooks show as unregistered, run: **CognitivTrust: Reinstall Hooks**
3. Reload Cursor: **Developer: Reload Window**

**Verify hooks are present:**

Check that the Cursor hook config includes CognitivTrust entries. Hook configurations are written to VS Code / Cursor settings automatically.

---

### All Verdicts Are "Allow" (Monitor Mode)

**Cause:** Your org's governance mode is set to **Monitor** (log only, no blocking).

**Fix:** An org admin must switch to **Enforce** mode:
1. Log in to the CognitivTrust dashboard
2. Go to **Governance → Configuration**
3. Change **Enforcement Mode** to **Enforce**
4. Save

---

### Prompt Blocked Incorrectly (False Positive)

**Cause:** The governance constitution matches a pattern in your prompt that is not actually a violation.

**Fix:**
1. In the Cursor chat panel, click **[Report false positive]** on the block message
2. The report is sent to your org admin for review
3. The admin can adjust the constitution rule causing the false positive

---

### Hooks Causing Cursor to Be Slow

**Cause:** The CognitivTrust backend is slow or unreachable, causing hook timeout delays.

**Diagnose:**
```bash
curl -w "@curl-format.txt" -s https://api.yourdomain.com/v1/governance/policies/analyze \
  -X POST -H "Content-Type: application/json" -d '{}'
```

**Fix:**
1. Verify the backend is healthy: `https://api.yourdomain.com/v1/health`
2. Check backend latency — hooks have a timeout; if the backend is over the threshold, hooks fail-open (allow)
3. Ensure Celery workers are healthy: `docker compose logs celery-worker`

---

## MCP Issues

### MCP Tools Not Available in Cursor Chat

**Symptom:** `check_policy`, `get_org_rules`, or `report_violation` don't appear as suggested tools.

**Fix:**
1. Verify `ctrust.mcpUrl` is set correctly in Cursor settings
2. Check the MCP server config was written:

   ```bash
   # Look for cognitivtrust entry
   cat ~/.cursor/mcp.json
   ```

3. If missing, re-run the extension setup: **CognitivTrust: Reinstall Hooks**
4. Reload Cursor: **Developer: Reload Window**

---

### MCP Server "Connection refused"

**Cause:** `ctrust.mcpUrl` points to a URL that isn't running the MCP server.

**Fix:**
1. Verify the MCP server is running at the configured URL
2. Test: `curl https://mcp.yourdomain.com/v1/health`
3. Update `ctrust.mcpUrl` if the address changed

---

## Dashboard Issues

### Session Not Appearing in Dashboard

**Cause:** Session events are sent asynchronously — there may be a short delay.

**Fix:** Wait a few minutes, then refresh the **Governance → Sessions** page.

If sessions are consistently missing:
1. Check the Cursor Output panel for hook errors
2. Verify the backend is reachable from the machine running Cursor
3. Check backend logs: `docker compose logs backend | grep cursor`

---

## Advanced Diagnostics

### Check Extension Output

1. Open **View → Output** in Cursor
2. Select **CognitivTrust** from the dropdown
3. All hook activity, API calls, and errors are logged here

### View Stored API Key

The API key is stored in the VS Code / Cursor secure credential store. To view metadata (not the key itself):

Open Command Palette → **CognitivTrust: Show Connection Info**

### Test Backend Connectivity from Cursor

Open Cursor's Terminal (View → Terminal) and run:
```bash
curl -s https://api.yourdomain.com/v1/health
curl -s https://mcp.yourdomain.com/v1/health
```

Both should return `{"status": "ok"}`.

---

## See Also

- [Overview & Features](overview.md)
- [Setup Guide](setup.md)
- [User Guide](user-guide.md)
- [IDE Integration Developer Guide](../../ide-integration/developer-guide.md)
- [Hook Protocol Testing](../../ide-integration/hook-protocol-testing.md)
