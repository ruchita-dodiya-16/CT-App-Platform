---
title: IDE Integration — Troubleshooting
tags: [ide, troubleshooting, cursor, vscode, claude-code, hooks, mcp]
---

# IDE Integration — Troubleshooting

!!! info "Scope"
    This page covers **IDE extension and hook issues**: login, hooks not firing, MCP server visibility, token refresh, and TLS errors.
    For **VCS and Chat integration issues** (GitHub App, Slack, Azure DevOps), see [Integrations Troubleshooting](../integrations/troubleshooting.md).

## Login Window Doesn't Open

**Cause**: The extension cannot open the browser, or the browser is blocked.

**Fix**:
- Check your default browser settings
- Ensure your firewall allows outbound HTTPS to your CognitivTrust backend
- Try running **CognitivTrust: Log In** from the command palette again
- If using Claude Code: the CLI always prints the login URL to the terminal
  before trying to launch a browser. Copy and paste that URL into any
  browser on the same machine (or a remote browser via SSH tunnel) — it
  works identically whether or not `open` / `xdg-open` succeeded.

---

## Extension Shows Warning in Status Bar

**Cause**: The API key has expired or the backend is unreachable.

**Fix**:
- Run **CognitivTrust: Log In** to re-authenticate
- Verify the backend is reachable: `curl {BACKEND_URL}/health`
- For VS Code/Cursor, API keys auto-refresh every 5 minutes — a persistent warning means the backend is down

---

## Hooks Are Not Firing

**Symptom**: AI actions complete but no traces appear in **Governance → Traces**.

**Cursor**:
- Verify `~/.cursor/hooks.json` exists and contains CognitivTrust entries
- Run **CognitivTrust: Configure IDE** to regenerate the file
- Check that hooks are enabled in Cursor settings

**Claude Code**:
- Run `/hooks` in Claude Code — PreToolUse, PostToolUse, UserPromptSubmit should show CognitivTrust entries
- Re-run the setup CLI if entries are missing:
  - `npx cognitivtrust-claude` (npm)
  - `cognitivtrust-claude` (global install)
  - `node extension/bin/setup-claude.js` (from the repo)
- To wipe CognitivTrust config and start clean: `cognitivtrust-claude --uninstall`, then re-run setup.

**All editors**:
- Verify the MCP Gateway is running: `curl -k https://localhost/health/mcp`
- Check MCP Gateway logs: `docker compose logs mcp-gateway`
- Hooks fail open by default — if the gateway is down, hooks allow the action silently

---

## MCP Server Not Visible in IDE

**Symptom**: Cursor doesn't show `cognitivtrust` as a connected MCP server; `/mcp` in Claude Code shows nothing.

**Fix**:
- Verify `~/.cursor/mcp.json` (or `~/.claude.json`) contains the `cognitivtrust` server entry
- Check that the MCP Gateway is running: `docker compose ps mcp-gateway`
- Restart the IDE after modifying `mcp.json`
- For Claude Code: the server must use `"type": "http"`, not `"streamableHttp"`

---

## Nonce Expired During Login

**Cause**: More than 5 minutes elapsed between opening the browser and completing login.

**Fix**: Run **CognitivTrust: Log In** again. The extension generates a fresh nonce.

---

## Token Not Refreshing Automatically

**Symptom**: VS Code/Cursor extension starts showing auth errors after a few minutes.

**Fix**:
- The auto-refresh runs every 5 minutes. If it fails, the extension retries with exponential backoff
- Check backend logs: `docker compose logs backend | grep token/refresh`
- Re-run login if the refresh cycle is permanently broken

**Claude Code**:
- Claude Code uses a static 30-day token — it does not auto-refresh
- Re-run the setup CLI to get a new token:
  `npx cognitivtrust-claude`, `cognitivtrust-claude`, or `node extension/bin/setup-claude.js`
- The CLI is idempotent — re-running it replaces the token in place without
  duplicating MCP or hook entries.

---

## MCP Gateway Cannot Reach Backend

**Symptom**: IDE actions fail with connection errors in MCP Gateway logs.

**Fix**:
```bash
# Check gateway logs
docker compose logs mcp-gateway

# Verify backend is reachable from the gateway container
docker compose exec mcp-gateway wget -qO- http://backend:8000/health

# Check BACKEND_URL is set correctly in gateway config
docker compose exec mcp-gateway env | grep BACKEND_URL
```

---

## Hooks Fire But Actions Are Blocked Unexpectedly

**Cause**: A governance blocklist pattern is matching commands you expect to be allowed.

**Fix**:
1. Check **Governance → Traces** for the blocked action — the trace shows which pattern matched
2. Review your blocklist patterns at **Governance → Settings → Admin Blocklist**
3. Narrow the pattern or remove it if it's too broad
4. See [Governance Troubleshooting](../governance/troubleshooting.md) for blocklist debugging

---

---

## TLS / Self-Signed Certificate Errors

**Symptom**: "fetch failed", "certificate verify failed", or "SSL error" in the extension host console or CLI output.

TLS is automatically bypassed for `localhost` and `127.0.0.1`. For any other host (IP address or domain) with a self-signed or private certificate, you need to explicitly enable insecure TLS.

**Cursor / VS Code extension:**

1. Open Settings (`⌘,`)
2. Search for **CognitivTrust**
3. Enable **Allow Insecure TLS** (`ctrust.allowInsecureTLS`)
4. Run **CognitivTrust: Configure IDE** to regenerate hooks with the `--insecure` flag embedded

**Claude Code CLI:**

```bash
# Add --insecure flag
npx cognitivtrust-claude --insecure \
  --backend  https://192.168.1.10/api \
  --mcp      https://192.168.1.10/mcp \
  --frontend https://192.168.1.10/app

# Or use env var
COGNITIVTRUST_INSECURE=true npx cognitivtrust-claude \
  --backend  https://govern.internal/api \
  --mcp      https://govern.internal/mcp \
  --frontend https://govern.internal/app
```

**Hook sidecar (if hooks fail after login):**

If the extension was configured before `ctrust.allowInsecureTLS` was enabled, the hook commands in `~/.cursor/hooks.json` or `~/.claude/settings.json` may be missing `--insecure`. Fix by running **CognitivTrust: Configure IDE** from the command palette (Cursor/VS Code) or re-running the CLI setup.

Alternatively, set `CT_INSECURE_TLS=true` as a system environment variable — the hook sidecar reads it automatically.

---

## See Also

- [IDE Integration User Guide](user-guide.md)
- [IDE Integration Developer Guide](developer-guide.md)
- [Governance Troubleshooting](../governance/troubleshooting.md)
- [Operations Troubleshooting](../../operations/troubleshooting.md)
- [VCS / Chat Integration Troubleshooting](../integrations/troubleshooting.md)
