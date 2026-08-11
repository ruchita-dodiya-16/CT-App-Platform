/**
 * CognitivTrust — Extension Uninstall Cleanup Script
 *
 * Invoked automatically by VS Code during extension uninstall via the
 * `vscode:uninstall` script in package.json (supported since VS Code 1.74).
 *
 * This script runs as a standalone Node process with NO access to the VS Code
 * extension API. It performs filesystem-only cleanup:
 *
 *   - Removes CognitivTrust MCP server entries from IDE config files
 *   - Removes CognitivTrust hook entries from IDE hook files
 *   - Cleans up the temporary notification file
 *   - Attempts a best-effort session/end call if a token can be recovered
 *     from existing MCP config headers before they are deleted
 *
 * Note: SecretStorage (JWT) is automatically cleared by VS Code when an
 * extension is uninstalled — no manual action needed for that.
 */

const fs = require("fs");
const path = require("path");
const os = require("os");
const https = require("https");
const http = require("http");

const MCP_SERVER_KEY = "cognitivtrust";
const NOTIFICATION_FILE = path.join(os.tmpdir(), "cognitivtrust-notifications.jsonl");

/**
 * Build a full URL from a base URL and path.
 *
 * Handles path prefixes properly:
 *   baseUrl = "https://localhost/api"        → https://localhost/api/v1/…
 */
function buildUrl(baseUrl, urlPath) {
  const cleanPath = urlPath.startsWith("/") ? urlPath : `/${urlPath}`;
  try {
    const base = new URL(baseUrl);
    const prefix = base.pathname.replace(/\/+$/, "");
    return new URL(`${prefix}${cleanPath}`, base.origin).toString();
  } catch (_) {
    const cleanBase = baseUrl.replace(/\/+$/, "");
    return `${cleanBase}${cleanPath}`;
  }
}

// ── Filesystem helpers ────────────────────────────

function readJsonSafe(filePath) {
  if (!fs.existsSync(filePath)) return null;
  try {
    return JSON.parse(fs.readFileSync(filePath, "utf-8"));
  } catch (_) {
    return null;
  }
}

function writeJsonSafe(filePath, data) {
  try {
    fs.writeFileSync(filePath, JSON.stringify(data, null, 2), "utf-8");
  } catch (_) {
    // Non-critical — file may be locked or permissions changed
  }
}

// ── Token recovery (best-effort) ─────────────────
// Before removing MCP config, try to read the Bearer token from the
// Authorization header so we can notify the backend before cleanup.

function recoverToken(mcpConfigPath) {
  const data = readJsonSafe(mcpConfigPath);
  if (!data) return null;
  const servers = data.mcpServers || {};
  const ct = servers[MCP_SERVER_KEY];
  if (!ct) return null;
  const auth = (ct.headers || {}).Authorization || "";
  const match = auth.match(/^Bearer\s+(.+)$/i);
  return match ? match[1].trim() : null;
}

// ── Best-effort session end ───────────────────────

function notifySessionEnd(token, backendUrl, ide) {
  if (!token || !backendUrl) return;
  try {
    const url = new URL(buildUrl(backendUrl, `/v1/plugins/${ide}/session/end`));
    const body = JSON.stringify({});
    const options = {
      hostname: url.hostname,
      port: url.port || (url.protocol === "https:" ? 443 : 80),
      path: url.pathname,
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Content-Length": Buffer.byteLength(body),
        Authorization: `Bearer ${token}`,
      },
      timeout: 4000,
    };
    const transport = url.protocol === "https:" ? https : http;
    const req = transport.request(options, () => {});
    req.on("error", () => {});
    req.write(body);
    req.end();
  } catch (_) {
    // Non-critical
  }
}

// ── MCP config removal ────────────────────────────

function removeMcpEntry(configPath) {
  const data = readJsonSafe(configPath);
  if (!data) return;
  const servers = data.mcpServers || {};
  if (!servers[MCP_SERVER_KEY]) return;
  delete servers[MCP_SERVER_KEY];
  data.mcpServers = servers;
  writeJsonSafe(configPath, data);
}

// ── Hook entry removal (Cursor / VS Code) ─────────

function isCognitivTrustCursorEntry(entry) {
  if (!entry) return false;
  if (typeof entry.command === "string" && entry.command.includes("hook.js")) return true;
  if (typeof entry.url === "string" && entry.url.includes("cognitivtrust")) return true;
  return false;
}

function removeCursorHookEntries(hooksPath) {
  const data = readJsonSafe(hooksPath);
  if (!data || !data.hooks) return;
  let changed = false;

  for (const event of Object.keys(data.hooks)) {
    const before = data.hooks[event].length;
    data.hooks[event] = data.hooks[event].filter((e) => !isCognitivTrustCursorEntry(e));
    if (data.hooks[event].length !== before) changed = true;
    if (data.hooks[event].length === 0) delete data.hooks[event];
  }

  if (changed) writeJsonSafe(hooksPath, data);
}

// ── Hook entry removal (Claude Code) ─────────────

function isClaudeCTHookGroup(group) {
  if (!group || !group.hooks) return false;
  return group.hooks.some(
    (h) =>
      (typeof h.command === "string" && h.command.includes("hook.js")) ||
      (typeof h.url === "string" && h.url.includes("cognitivtrust")),
  );
}

function removeClaudeHookEntries(settingsPath) {
  const data = readJsonSafe(settingsPath);
  if (!data || !data.hooks) return;
  let changed = false;

  for (const event of Object.keys(data.hooks)) {
    const before = data.hooks[event].length;
    data.hooks[event] = data.hooks[event].filter((g) => !isClaudeCTHookGroup(g));
    if (data.hooks[event].length !== before) changed = true;
    if (data.hooks[event].length === 0) delete data.hooks[event];
  }

  if (changed) writeJsonSafe(settingsPath, data);
}

// ── IDE config directory resolution ──────────────

function getCursorConfigDir() {
  return path.join(os.homedir(), ".cursor");
}

function getVscodeConfigDir() {
  return path.join(os.homedir(), ".vscode");
}

function getAntigravityConfigDir() {
  const home = os.homedir();
  if (process.platform === "win32") return path.join(process.env.APPDATA || home, "Antigravity");
  if (process.platform === "darwin") return path.join(home, "Library/Application Support/Antigravity");
  return path.join(home, ".config/Antigravity");
}

// ── Main cleanup ──────────────────────────────────

function cleanup() {
  const home = os.homedir();

  // Recover token before removing configs (best-effort)
  const cursorMcpPath = path.join(getCursorConfigDir(), "mcp.json");
  const vscodeMcpPath = path.join(getVscodeConfigDir(), "mcp.json");
  const claudeMcpPath = path.join(home, ".claude.json");

  let recoveredToken = null;
  let recoveredBackend = null;

  for (const mcpPath of [cursorMcpPath, vscodeMcpPath, claudeMcpPath]) {
    if (!recoveredToken) {
      const data = readJsonSafe(mcpPath);
      if (data) {
        const ct = (data.mcpServers || {})[MCP_SERVER_KEY];
        if (ct) {
          const auth = (ct.headers || {}).Authorization || "";
          const match = auth.match(/^Bearer\s+(.+)$/i);
          if (match) {
            recoveredToken = match[1].trim();
            // Best-effort: derive backend URL from MCP URL by reversing
            // the mcp→api hostname/path transform.  Non-critical — if the
            // heuristic is wrong, session/end simply fails silently.
            const mcpUrl = ct.url || "";
            recoveredBackend = mcpUrl
              .replace(/\/mcp$/, "")
              .replace(/(https?:\/\/)([a-z0-9-]*?)mcp/, "$1$2api")
              .replace(/^(https?:\/\/[^/]+)\/mcp$/, "$1/api")
              .replace("http://localhost:7001", "http://localhost:8000");
          }
        }
      }
    }
  }

  // Notify backend (fire-and-forget, non-blocking) for all IDE types
  if (recoveredToken && recoveredBackend) {
    for (const ide of ["cursor", "vscode", "windsurf", "antigravity"]) {
      notifySessionEnd(recoveredToken, recoveredBackend, ide);
    }
  }

  // Remove Cursor config
  const cursorDir = getCursorConfigDir();
  removeMcpEntry(path.join(cursorDir, "mcp.json"));
  removeCursorHookEntries(path.join(cursorDir, "hooks.json"));

  // Remove VS Code config
  const vscodeDir = getVscodeConfigDir();
  removeMcpEntry(path.join(vscodeDir, "mcp.json"));
  removeCursorHookEntries(path.join(vscodeDir, "hooks.json"));

  // Remove Antigravity config (both naming conventions)
  const antigravityDir = getAntigravityConfigDir();
  removeMcpEntry(path.join(antigravityDir, "mcp.json"));
  removeMcpEntry(path.join(antigravityDir, "mcp-servers.json"));
  removeCursorHookEntries(path.join(antigravityDir, "hooks.json"));

  // Remove Claude Code config
  removeMcpEntry(claudeMcpPath);
  removeClaudeHookEntries(path.join(home, ".claude", "settings.json"));

  // Remove notification temp file
  try {
    if (fs.existsSync(NOTIFICATION_FILE)) {
      fs.unlinkSync(NOTIFICATION_FILE);
    }
  } catch (_) {
    // Non-critical
  }
}

cleanup();
