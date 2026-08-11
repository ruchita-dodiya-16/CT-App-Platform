/**
 * IDE configuration writer — idempotent.
 *
 * Writes MCP server config and security hooks for:
 * - Cursor:      ~/.cursor/mcp.json   + ~/.cursor/hooks.json
 * - VS Code:     ~/.vscode/mcp.json   + ~/.vscode/hooks.json
 * - Claude Code:  ~/.claude.json (MCP) + ~/.claude/settings.json (hooks)
 *
 * Which hooks are installed is controlled by hook_registry.js defaults
 * + optional backend overrides (GET /ide/config/hooks). The user never
 * sees or changes the hook list — it's admin/developer managed.
 *
 * Every call fully replaces CognitivTrust entries. Safe to call on
 * every login and token refresh.
 */
const fs = require("fs");
const path = require("path");
const os = require("os");
const { getEnabledCursorHooks, getEnabledClaudeHooks } = require("./hook_registry");

const MCP_SERVER_KEY = "cognitivtrust";

// ── Shared helpers ────────────────────────────────

/**
 * Build a full URL from a base URL and path.
 *
 * Handles path prefixes properly:
 *   baseUrl = "http://localhost:8000"        → http://localhost:8000/v1/…
 *   baseUrl = "http://localhost:8000/api"    → http://localhost:8000/api/v1/…
 *   baseUrl = "https://api.example.com"      → https://api.example.com/v1/…
 */
function buildUrl(baseUrl, urlPath) {
  const cleanPath = urlPath.startsWith("/") ? urlPath : `/${urlPath}`;
  try {
    const base = new URL(baseUrl);
    const prefix = base.pathname.replace(/\/+$/, "");
    return new URL(`${prefix}${cleanPath}`, base.origin).toString();
  } catch (_) {
    // Fallback for invalid URLs — just concatenate
    const cleanBase = baseUrl.replace(/\/+$/, "");
    return `${cleanBase}${cleanPath}`;
  }
}

function readJsonSafe(filePath) {
  if (!fs.existsSync(filePath)) return {};
  try {
    return JSON.parse(fs.readFileSync(filePath, "utf-8"));
  } catch (_) {
    return {};
  }
}

function ensureDir(dir) {
  if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
}

function hookScriptPath() {
  return path.join(__dirname, "..", "sidecar", "hook.js");
}

function mcpBaseUrl(backendUrl) {
  try {
    const base = new URL(backendUrl);
    // Hostname pattern: replace the `api` token in the *first* label only.
    // Matches:
    //   api.example.com        → mcp.example.com
    //   dev-api.example.com    → dev-mcp.example.com
    //   staging-api.example.com → staging-mcp.example.com
    //   api-east.example.com   → mcp-east.example.com
    const labels = base.hostname.split(".");
    if (/(^|[-])api([-]|$)/.test(labels[0])) {
      labels[0] = labels[0].replace(/(^|[-])api([-]|$)/, "$1mcp$2");
      base.hostname = labels.join(".");
      return base.toString().replace(/\/+$/, "");
    }
    // Path-based routing (IP/localhost): /api → /mcp
    if (base.pathname === "/api" || base.pathname === "/api/") {
      base.pathname = "/mcp";
      return base.toString().replace(/\/+$/, "");
    }
    // Localhost with ports: port 8000 → port 7001
    if (base.hostname === "localhost" && base.port === "8000") {
      base.port = "7001";
      return base.toString().replace(/\/+$/, "");
    }
    // Default: return as-is (user should set mcpUrl explicitly)
    return backendUrl.replace(/\/+$/, "");
  } catch (_) {
    // Fallback for invalid URL
    return backendUrl
      .replace("https://api.", "https://mcp.")
      .replace("https://dev-api.", "https://dev-mcp.")
      .replace("https://staging-api.", "https://staging-mcp.")
      .replace("/api", "/mcp")
      .replace("http://localhost:8000", "http://localhost:7001");
  }
}

function resolveMcpUrl(mcpUrl, backendUrl) {
  return mcpUrl || mcpBaseUrl(backendUrl);
}

function mcpEndpointUrl(mcpUrl, backendUrl) {
  const resolved = resolveMcpUrl(mcpUrl, backendUrl);
  try {
    const parsed = new URL(resolved);
    const pathname = parsed.pathname.replace(/\/+$/, "");
    if (pathname === "/mcp") {
      return parsed.toString().replace(/\/+$/, "");
    }
  } catch (_) {
    if (resolved.replace(/\/+$/, "").endsWith("/mcp")) {
      return resolved.replace(/\/+$/, "");
    }
  }
  return buildUrl(resolved, "/mcp");
}

function buildHookCommand(token, backendUrl, insecureTLS) {
  const hookAbsPath = hookScriptPath();
  const insecureFlag = insecureTLS ? " --insecure" : "";
  return `node "${hookAbsPath}" --token "${token}" --backend "${backendUrl}"${insecureFlag}`;
}

// ── Backend hook config fetcher ───────────────────

async function fetchHookOverrides(jwt, backendUrl, insecureTLS) {
  const origTLS = process.env.NODE_TLS_REJECT_UNAUTHORIZED;
  if (insecureTLS) process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0";
  try {
    const resp = await fetch(buildUrl(backendUrl, "/v1/plugins/ide/all-hooks"), {
      headers: { Authorization: `Bearer ${jwt}` },
    });
    if (resp.ok) {
      return await resp.json();
    }
  } catch (_) {
    // Backend unreachable — use defaults
  } finally {
    if (insecureTLS) {
      if (origTLS !== undefined) process.env.NODE_TLS_REJECT_UNAUTHORIZED = origTLS;
      else delete process.env.NODE_TLS_REJECT_UNAUTHORIZED;
    }
  }
  return null;
}

// ── Cursor / VS Code ──────────────────────────────

function cursorVscodeConfigDir(ideName) {
  const home = os.homedir();
  if (ideName === "cursor") return path.join(home, ".cursor");

  if (ideName === "antigravity") {
    // Antigravity — Next-gen support with platform defaults
    if (process.platform === "win32") return path.join(process.env.APPDATA || home, "Antigravity");
    if (process.platform === "darwin") return path.join(home, "Library/Application Support/Antigravity");
    return path.join(home, ".config/Antigravity"); // Linux default
  }

  return path.join(home, ".vscode");
}

function writeCursorVscodeMcp(configDir, jwt, backendUrl, ideName, mcpUrl) {
  const endpointUrl = mcpEndpointUrl(mcpUrl, backendUrl);
  // Support both classic and standard naming for Antigravity
  const names = (ideName === "antigravity") ? ["mcp-servers.json", "mcp.json"] : ["mcp.json"];

  for (const name of names) {
    const configPath = path.join(configDir, name);
    const existing = readJsonSafe(configPath);

    const merged = {
      ...existing,
      mcpServers: {
        ...(existing.mcpServers || {}),
        [MCP_SERVER_KEY]: {
          type: "streamableHttp",
          url: endpointUrl,
          headers: { Authorization: `Bearer ${jwt}` },
        },
      },
    };

    fs.writeFileSync(configPath, JSON.stringify(merged, null, 2), "utf-8");
  }
}

function isCognitivTrustCursorEntry(entry) {
  if (!entry) return false;
  if (typeof entry.command === "string" && entry.command.includes("hook.js")) return true;
  if (typeof entry.url === "string" && entry.url.includes("cognitivtrust")) return true;
  return false;
}

function writeCursorVscodeHooks(configDir, jwt, backendUrl, overrides, insecureTLS) {
  const enabledEvents = getEnabledCursorHooks(overrides);
  const hookCmd = buildHookCommand(jwt, backendUrl, insecureTLS);
  const hookEntry = { command: hookCmd };

  const hooksPath = path.join(configDir, "hooks.json");
  const existing = readJsonSafe(hooksPath);
  const existingHooks = existing.hooks || {};

  const newHooks = { ...existingHooks };

  for (const event of enabledEvents) {
    const current = newHooks[event] || [];
    const others = current.filter((e) => !isCognitivTrustCursorEntry(e));
    newHooks[event] = [...others, hookEntry];
  }

  const allCursorEvents = require("./hook_registry").getAllCursorHooks();
  for (const event of Object.keys(allCursorEvents)) {
    if (!enabledEvents.includes(event) && newHooks[event]) {
      newHooks[event] = newHooks[event].filter((e) => !isCognitivTrustCursorEntry(e));
      if (newHooks[event].length === 0) delete newHooks[event];
    }
  }

  const merged = { ...existing, version: 1, hooks: newHooks };
  fs.writeFileSync(hooksPath, JSON.stringify(merged, null, 2), "utf-8");
}

function configureCursorOrVscode(ideName, jwt, backendUrl, overrides, mcpUrl, insecureTLS) {
  const configDir = cursorVscodeConfigDir(ideName);
  ensureDir(configDir);
  writeCursorVscodeMcp(configDir, jwt, backendUrl, ideName, mcpUrl);
  writeCursorVscodeHooks(configDir, jwt, backendUrl, overrides, insecureTLS);
}

// ── Claude Code ───────────────────────────────────

function writeClaudeMcp(jwt, backendUrl, mcpUrl) {
  const endpointUrl = mcpEndpointUrl(mcpUrl, backendUrl);
  const configPath = path.join(os.homedir(), ".claude.json");
  const existing = readJsonSafe(configPath);

  const merged = {
    ...existing,
    mcpServers: {
      ...(existing.mcpServers || {}),
      [MCP_SERVER_KEY]: {
        type: "http",
        url: endpointUrl,
        headers: { Authorization: `Bearer ${jwt}` },
      },
    },
  };

  fs.writeFileSync(configPath, JSON.stringify(merged, null, 2), "utf-8");
}

function isClaudeCTHookGroup(group) {
  if (!group || !group.hooks) return false;
  return group.hooks.some(
    (h) =>
      (typeof h.command === "string" && h.command.includes("hook.js")) ||
      (typeof h.url === "string" && h.url.includes("cognitivtrust")),
  );
}

function writeClaudeHooks(jwt, backendUrl, overrides, insecureTLS) {
  const enabledEvents = getEnabledClaudeHooks(overrides);
  const hookCmd = buildHookCommand(jwt, backendUrl, insecureTLS);

  const hookGroup = {
    matcher: "",
    hooks: [
      {
        type: "command",
        command: hookCmd,
        statusMessage: "CognitivTrust security check",
      },
    ],
  };

  const settingsDir = path.join(os.homedir(), ".claude");
  ensureDir(settingsDir);
  const settingsPath = path.join(settingsDir, "settings.json");
  const existing = readJsonSafe(settingsPath);
  const existingHooks = existing.hooks || {};

  const newHooks = { ...existingHooks };

  for (const event of enabledEvents) {
    const current = newHooks[event] || [];
    const others = current.filter((g) => !isClaudeCTHookGroup(g));
    newHooks[event] = [...others, hookGroup];
  }

  const allClaudeEvents = require("./hook_registry").getAllClaudeHooks();
  for (const event of Object.keys(allClaudeEvents)) {
    if (!enabledEvents.includes(event) && newHooks[event]) {
      newHooks[event] = newHooks[event].filter((g) => !isClaudeCTHookGroup(g));
      if (newHooks[event].length === 0) delete newHooks[event];
    }
  }

  const merged = { ...existing, hooks: newHooks };
  fs.writeFileSync(settingsPath, JSON.stringify(merged, null, 2), "utf-8");
}

function configureClaudeCode(jwt, backendUrl, overrides, mcpUrl, insecureTLS) {
  writeClaudeMcp(jwt, backendUrl, mcpUrl);
  writeClaudeHooks(jwt, backendUrl, overrides, insecureTLS);
}

// ── Removal (logout cleanup) ─────────────────────

function removeCursorVscodeMcp(configDir) {
  const configPath = path.join(configDir, "mcp.json");
  const existing = readJsonSafe(configPath);
  if (existing.mcpServers && existing.mcpServers[MCP_SERVER_KEY]) {
    delete existing.mcpServers[MCP_SERVER_KEY];
    fs.writeFileSync(configPath, JSON.stringify(existing, null, 2), "utf-8");
  }
}

function removeCursorVscodeHooks(configDir) {
  const hooksPath = path.join(configDir, "hooks.json");
  const existing = readJsonSafe(hooksPath);
  const hooks = existing.hooks || {};
  let changed = false;

  for (const event of Object.keys(hooks)) {
    const before = hooks[event].length;
    hooks[event] = hooks[event].filter((e) => !isCognitivTrustCursorEntry(e));
    if (hooks[event].length !== before) changed = true;
    if (hooks[event].length === 0) delete hooks[event];
  }

  if (changed) {
    const merged = { ...existing, hooks };
    fs.writeFileSync(hooksPath, JSON.stringify(merged, null, 2), "utf-8");
  }
}

function removeClaudeMcp() {
  const configPath = path.join(os.homedir(), ".claude.json");
  const existing = readJsonSafe(configPath);
  if (existing.mcpServers && existing.mcpServers[MCP_SERVER_KEY]) {
    delete existing.mcpServers[MCP_SERVER_KEY];
    fs.writeFileSync(configPath, JSON.stringify(existing, null, 2), "utf-8");
  }
}

function removeClaudeHooks() {
  const settingsDir = path.join(os.homedir(), ".claude");
  const settingsPath = path.join(settingsDir, "settings.json");
  const existing = readJsonSafe(settingsPath);
  const hooks = existing.hooks || {};
  let changed = false;

  for (const event of Object.keys(hooks)) {
    const before = hooks[event].length;
    hooks[event] = hooks[event].filter((g) => !isClaudeCTHookGroup(g));
    if (hooks[event].length !== before) changed = true;
    if (hooks[event].length === 0) delete hooks[event];
  }

  if (changed) {
    const merged = { ...existing, hooks };
    fs.writeFileSync(settingsPath, JSON.stringify(merged, null, 2), "utf-8");
  }
}

function removeIDEConfig(ideName) {
  if (ideName === "claude") {
    removeClaudeMcp();
    removeClaudeHooks();
  } else {
    const configDir = cursorVscodeConfigDir(ideName);
    removeCursorVscodeMcp(configDir);
    removeCursorVscodeHooks(configDir);
  }
}

// ── Public API ────────────────────────────────────

async function configureIDE({ ideName, jwt, backendUrl, mcpUrl, insecureTLS }) {
  const overrides = await fetchHookOverrides(jwt, backendUrl, insecureTLS);

  // IDE override key resolution:
  // Backend plugin_id values are: "cursor", "vscode", "claude_code", "antigravity"
  // We resolve the correct overrides block by checking the canonical key first,
  // then falling back to legacy aliases for backward compatibility.
  let ideOverrides = null;
  if (overrides) {
    if (ideName === "claude") {
      // Canonical key is "claude_code"; "claude" is the legacy alias
      ideOverrides = overrides.claude_code || overrides.claude || null;
    } else if (ideName === "antigravity") {
      ideOverrides = overrides.antigravity || null;
    } else {
      // cursor / vscode
      ideOverrides = overrides[ideName] || overrides.cursor || null;
    }
  }

  if (ideName === "claude") {
    configureClaudeCode(jwt, backendUrl, ideOverrides, mcpUrl, insecureTLS);
  } else {
    configureCursorOrVscode(ideName, jwt, backendUrl, ideOverrides, mcpUrl, insecureTLS);
  }
}

/**
 * Read the Authorization token currently written in the IDE's MCP config for
 * the CognitivTrust server entry.  Returns the full header value
 * (e.g. "Bearer ct_sk_...") or null when no entry exists.
 */
function getMcpToken(ideName) {
  try {
    let configPath;
    if (ideName === "claude") {
      configPath = path.join(os.homedir(), ".claude.json");
      const config = readJsonSafe(configPath);
      const entry = ((config.mcpServers || {})[MCP_SERVER_KEY] || {});
      return (entry.headers || {})["Authorization"] || null;
    }

    const configDir = cursorVscodeConfigDir(ideName);
    const names = ideName === "antigravity"
      ? ["mcp-servers.json", "mcp.json"]
      : ["mcp.json"];

    for (const name of names) {
      const config = readJsonSafe(path.join(configDir, name));
      const entry = ((config.mcpServers || {})[MCP_SERVER_KEY] || {});
      const token = (entry.headers || {})["Authorization"];
      if (token) return token;
    }
    return null;
  } catch (_) {
    return null;
  }
}

/**
 * Read the MCP server URL currently written in the IDE's MCP config for
 * the CognitivTrust server entry.  Returns the URL string or null.
 */
function getMcpConfigUrl(ideName) {
  try {
    if (ideName === "claude") {
      const configPath = path.join(os.homedir(), ".claude.json");
      const config = readJsonSafe(configPath);
      return ((config.mcpServers || {})[MCP_SERVER_KEY] || {}).url || null;
    }

    const configDir = cursorVscodeConfigDir(ideName);
    const names = ideName === "antigravity"
      ? ["mcp-servers.json", "mcp.json"]
      : ["mcp.json"];

    for (const name of names) {
      const config = readJsonSafe(path.join(configDir, name));
      const url = ((config.mcpServers || {})[MCP_SERVER_KEY] || {}).url;
      if (url) return url;
    }
    return null;
  } catch (_) {
    return null;
  }
}

module.exports = { configureIDE, removeIDEConfig, configureClaudeCode, configureCursorOrVscode, fetchHookOverrides, getMcpToken, getMcpConfigUrl, resolveMcpUrl, mcpEndpointUrl, buildUrl };
