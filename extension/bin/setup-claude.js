#!/usr/bin/env node
/**
 * CognitivTrust — Claude Code Setup CLI
 *
 * One-command setup for Claude Code users. Opens the browser for
 * OAuth login, polls for the JWT, then writes Claude Code config
 * files (MCP + hooks) automatically.
 *
 * Usage:
 *   npx cognitivtrust-claude                 # defaults
 *   node setup-claude.js                     # defaults
 *   node setup-claude.js \
 *     --backend  https://dev-api.cognitivtrust.com \
 *     --mcp      https://dev-mcp.cognitivtrust.com \
 *     --frontend https://dev-app.cognitivtrust.com
 *
 * What it configures:
 *   ~/.claude.json           — adds CognitivTrust MCP server
 *   ~/.claude/settings.json  — adds PreToolUse + PostToolUse hooks
 */

"use strict";

const crypto = require("crypto");
const http = require("http");
const https = require("https");
const { URL } = require("url");
const { execSync } = require("child_process");

const {
  configureClaudeCode,
  fetchHookOverrides,
  removeIDEConfig,
} = require("../src/ide_config");

const POLL_INTERVAL_MS = 2000;
const POLL_TIMEOUT_MS = 300000;

/**
 * Build a full URL from a base URL and path.
 *
 * Handles path prefixes properly:
 *   baseUrl = "http://localhost:8000"        → http://localhost:8000/v1/…
 *   baseUrl = "http://localhost:8000/api"    → http://localhost:8000/api/v1/…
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

// ── Arg parsing ──────────────────────────────────

function parseArgs() {
  const args = process.argv.slice(2);
  const opts = {
    backend:
      process.env.COGNITIVTRUST_BACKEND || "https://dev-api.cognitivtrust.com",
    mcp: process.env.COGNITIVTRUST_MCP || "https://dev-mcp.cognitivtrust.com",
    frontend:
      process.env.COGNITIVTRUST_FRONTEND || "https://dev-app.cognitivtrust.com",
    uninstall: false,
    insecure: (process.env.COGNITIVTRUST_INSECURE || "").toLowerCase() === "true",
  };
  for (let i = 0; i < args.length; i += 1) {
    const a = args[i];
    if (a === "--backend") { opts.backend = args[++i]; }
    else if (a === "--mcp" || a === "--mcp-url") { opts.mcp = args[++i]; }
    else if (a === "--frontend") { opts.frontend = args[++i]; }
    else if (a === "--uninstall" || a === "--remove") { opts.uninstall = true; }
    else if (a === "--insecure") { opts.insecure = true; }
    else if (a === "--help" || a === "-h") {
      console.log(`
CognitivTrust — Claude Code Setup

Usage:
  npx cognitivtrust-claude [options]                 # zero-install (recommended)
  cognitivtrust-claude [options]                     # after 'npm i -g cognitivtrust-claude'
  node extension/bin/setup-claude.js [options]       # running from the platform repo

Options:
  --backend  <url>   Backend API URL  (default: https://dev-api.cognitivtrust.com)
  --mcp      <url>   MCP server URL   (default: https://dev-mcp.cognitivtrust.com)
  --frontend <url>   Frontend web URL (default: https://dev-app.cognitivtrust.com)
  --insecure         Skip TLS certificate verification (for IP addresses or
                     self-signed certificates)
  --uninstall        Remove CognitivTrust MCP server and hooks from Claude Code
                     (equivalent: --remove). Skips the login flow.
  --help, -h         Show this help

Environment variables (used when a flag isn't provided):
  COGNITIVTRUST_BACKEND    overrides --backend
  COGNITIVTRUST_MCP        overrides --mcp
  COGNITIVTRUST_FRONTEND   overrides --frontend
  COGNITIVTRUST_INSECURE   set "true" to skip TLS verification

Examples:
  # Default dev environment
  npx cognitivtrust-claude

  # Custom hosted environment
  npx cognitivtrust-claude \\
    --backend  https://api.your-org.com \\
    --mcp      https://mcp.your-org.com \\
    --frontend https://app.your-org.com

  # Local platform (self-signed TLS on localhost is handled automatically)
  npx cognitivtrust-claude \\
    --backend  https://localhost/api \\
    --mcp      https://localhost/mcp \\
    --frontend https://localhost/app

  # Remove CognitivTrust from Claude Code (keeps other MCP servers / hooks)
  npx cognitivtrust-claude --uninstall
`);
      process.exit(0);
    }
  }
  return opts;
}

// ── HTTP helper ──────────────────────────────────

function shouldBypassTLS(urlStr, insecure) {
  if (insecure) return true;
  try {
    const h = new URL(urlStr).hostname;
    return h === "localhost" || h === "127.0.0.1";
  } catch {
    return false;
  }
}

function httpGet(urlStr, insecure) {
  return new Promise((resolve, reject) => {
    const parsed = new URL(urlStr);
    const lib = parsed.protocol === "https:" ? https : http;

    const opts = shouldBypassTLS(urlStr, insecure)
      ? { rejectUnauthorized: false }
      : {};

    lib
      .get(urlStr, opts, (res) => {
        if ((res.statusCode === 301 || res.statusCode === 302) && res.headers.location) {
          return httpGet(new URL(res.headers.location, urlStr).toString(), insecure)
            .then(resolve)
            .catch(reject);
        }
        let body = "";
        res.on("data", (c) => (body += c));
        res.on("end", () => {
          try {
            resolve({ status: res.statusCode, data: JSON.parse(body) });
          } catch {
            resolve({ status: res.statusCode, data: {} });
          }
        });
      })
      .on("error", reject);
  });
}

// ── Browser opener ───────────────────────────────

function openBrowser(url) {
  // Best-effort. The caller ALWAYS prints the URL beforehand, so users on
  // headless/locked-down machines can copy-paste even if this silently fails.
  const platform = process.platform;
  try {
    if (platform === "darwin") execSync(`open "${url}"`, { stdio: "ignore" });
    else if (platform === "win32") execSync(`start "" "${url}"`, { stdio: "ignore" });
    else execSync(`xdg-open "${url}"`, { stdio: "ignore" });
  } catch {
    // Silent — URL was already printed by the caller.
  }
}

// ── Main flow ────────────────────────────────────

async function runUninstall() {
  console.log("\n  CognitivTrust — Claude Code Uninstall\n");
  try {
    removeIDEConfig("claude");
    console.log("  Removed CognitivTrust entries from:");
    console.log("    ~/.claude.json           — MCP server entry");
    console.log("    ~/.claude/settings.json  — hook entries");
    console.log("\n  Other MCP servers and hooks in these files are untouched.");
    console.log("  Restart Claude Code to pick up the change.\n");
    process.exit(0);
  } catch (err) {
    console.error(`\n  Uninstall failed: ${err.message || err}\n`);
    process.exit(1);
  }
}

async function main() {
  const opts = parseArgs();

  if (opts.uninstall) {
    return runUninstall();
  }

  const nonce = crypto.randomBytes(32).toString("hex");

  console.log("\n  CognitivTrust — Claude Code Setup\n");
  console.log(`    Backend:  ${opts.backend}`);
  console.log(`    MCP:      ${opts.mcp}`);
  console.log(`    Frontend: ${opts.frontend}`);
  if (opts.insecure) console.log(`    TLS:      insecure (certificate verification disabled)`);
  console.log();

  const setupUrl = buildUrl(opts.frontend, `/auth?ide_nonce=${nonce}&ide=claude_code`);
  console.log("  Opening browser for login...");
  console.log(`  If the browser didn't open, visit this URL manually:`);
  console.log(`    ${setupUrl}\n`);
  openBrowser(setupUrl);

  console.log("  Waiting for authentication...");

  const pollUrl = buildUrl(opts.backend, `/v1/plugins/claude_code/setup/poll?nonce=${nonce}`);
  const start = Date.now();

  while (Date.now() - start < POLL_TIMEOUT_MS) {
    try {
      const { status, data } = await httpGet(pollUrl, opts.insecure);

      if (status === 410) {
        console.error("\n  Login token expired or already used. Please run again.\n");
        process.exit(1);
      }

      if (status === 200 && data.status === "ready" && data.token) {
        console.log("  Authenticated! Configuring Claude Code...\n");

        const overrides = await fetchHookOverrides(data.token, opts.backend, opts.insecure);
        configureClaudeCode(
          data.token,
          opts.backend,
          overrides && overrides.claude,
          opts.mcp,
        );

        console.log("  Done! CognitivTrust is now configured:\n");
        console.log("    ~/.claude.json           — MCP server added");
        console.log("    ~/.claude/settings.json  — security hooks added");
        console.log("\n  Start Claude Code and your AI actions will be protected.\n");
        process.exit(0);
      }
    } catch {
      // Network error — keep trying
    }

    await new Promise((r) => setTimeout(r, POLL_INTERVAL_MS));
    process.stdout.write(".");
  }

  console.error("\n\n  Timed out waiting for login. Please try again.\n");
  process.exit(1);
}

main();
