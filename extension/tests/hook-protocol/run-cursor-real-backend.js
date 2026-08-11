#!/usr/bin/env node
/**
 * CognitivTrust Hook Test — Cursor real-backend cross-check.
 *
 * 1. Reads JWT from ~/.cursor/mcp.json (primary) or ~/.cursor/hooks.json (fallback).
 * 2. Runs the Cursor real-backend subset (scenarios with realBackendSubset=true)
 *    against the live backend (default https://localhost/api).
 * 3. Asserts STRUCTURAL protocol compliance only — never the verdict itself
 *    (backend may differ from the mock's canned verdict).
 * 4. Writes cursor-real-results.json with observed verdicts side-by-side.
 *
 * Usage:
 *   node run-cursor-real-backend.js [--backend https://localhost/api] [--token <jwt>] [--ids C1,C5]
 */

"use strict";

const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const os = require("os");

const HOOK_PATH = path.join(__dirname, "..", "..", "sidecar", "hook.js");
const SCENARIOS_PATH = path.join(__dirname, "scenarios-cursor.json");
const HOOK_TIMEOUT_MS = 20000;

function parseArgs() {
  const args = process.argv.slice(2);
  const opts = {
    backend: "https://localhost/api",
    token: null,
    filterIds: null,
    jsonOutput: null,
  };
  for (let i = 0; i < args.length; i += 2) {
    if (args[i] === "--backend") opts.backend = args[i + 1];
    else if (args[i] === "--token") opts.token = args[i + 1];
    else if (args[i] === "--ids") opts.filterIds = args[i + 1].split(",").map((s) => s.trim());
    else if (args[i] === "--json") opts.jsonOutput = args[i + 1];
  }
  return opts;
}

function readJsonSafe(p) {
  try { return JSON.parse(fs.readFileSync(p, "utf-8")); } catch { return null; }
}

function extractTokenFromHooks(hooksJson) {
  const hooks = (hooksJson && hooksJson.hooks) || {};
  for (const arr of Object.values(hooks)) {
    if (!Array.isArray(arr)) continue;
    for (const entry of arr) {
      if (entry && typeof entry.command === "string") {
        const m = entry.command.match(/--token\s+(\S+)/);
        if (m) return m[1];
      }
    }
  }
  return null;
}

function findCursorToken() {
  const mcpPath = path.join(os.homedir(), ".cursor", "mcp.json");
  const mcp = readJsonSafe(mcpPath);
  const ctrust = mcp && mcp.mcpServers && mcp.mcpServers.cognitivtrust;
  const auth = ctrust && ctrust.headers && ctrust.headers.Authorization;
  if (auth && auth.startsWith("Bearer ")) return auth.slice("Bearer ".length);
  const hooksPath = path.join(os.homedir(), ".cursor", "hooks.json");
  const hooks = readJsonSafe(hooksPath);
  const fromHooks = extractTokenFromHooks(hooks);
  if (fromHooks) return fromHooks;
  return null;
}

function runHook(scenario, backendUrl, token) {
  const stdinData = JSON.stringify(scenario.stdin);
  const start = Date.now();
  const result = spawnSync(
    process.execPath,
    [HOOK_PATH, "--token", token, "--backend", backendUrl],
    {
      input: stdinData,
      encoding: "utf-8",
      timeout: HOOK_TIMEOUT_MS,
      env: {
        ...process.env,
        CT_HOOK_TIMEOUT: "15000",
        NODE_TLS_REJECT_UNAUTHORIZED: "0",
      },
    }
  );
  return {
    exitCode: result.status !== null ? result.status : -1,
    stdout: result.stdout || "",
    stderr: result.stderr || "",
    durationMs: Date.now() - start,
    timedOut: result.error && result.error.code === "ETIMEDOUT",
  };
}

function colorize(s, code) {
  if (!process.stdout.isTTY) return s;
  return `\x1b[${code}m${s}\x1b[0m`;
}
const GREEN = (s) => colorize(s, "32");
const RED = (s) => colorize(s, "31");
const YELLOW = (s) => colorize(s, "33");
const BOLD = (s) => colorize(s, "1");
const DIM = (s) => colorize(s, "2");

/**
 * Structural protocol compliance checks (does NOT assert verdict).
 * Each Cursor response must be valid JSON and match the shape expected for
 * that event, regardless of whether backend returned allow/warn/block.
 */
function structuralChecks(scenario, result) {
  const checks = [];
  checks.push({
    label: "exit code is 0",
    pass: result.exitCode === 0,
    detail: `exit ${result.exitCode}`,
  });
  let obj = null;
  try { obj = JSON.parse((result.stdout || "").trim()); } catch {}
  checks.push({
    label: "stdout is valid JSON",
    pass: obj !== null,
    detail: obj !== null ? "parsed ✓" : `raw: ${(result.stdout || "").slice(0, 120)}`,
  });
  if (obj !== null) {
    const ev = scenario.event;
    if (ev === "beforeShellExecution" || ev === "beforeMCPExecution") {
      checks.push({
        label: 'stdout.permission ∈ {"allow","ask","deny"}',
        pass: ["allow", "ask", "deny"].includes(obj.permission),
        detail: `permission: ${JSON.stringify(obj.permission)}`,
      });
    } else if (ev === "beforeReadFile") {
      checks.push({
        label: 'stdout.permission ∈ {"allow","deny"}',
        pass: ["allow", "deny"].includes(obj.permission),
        detail: `permission: ${JSON.stringify(obj.permission)}`,
      });
    } else if (ev === "beforeSubmitPrompt") {
      checks.push({
        label: "stdout.continue is boolean",
        pass: typeof obj.continue === "boolean",
        detail: `continue: ${JSON.stringify(obj.continue)}`,
      });
    }
  }
  return { pass: checks.every((c) => c.pass), checks, parsed: obj };
}

async function main() {
  const opts = parseArgs();
  const token = opts.token || findCursorToken();
  if (!token) {
    console.error(RED("No JWT found in ~/.cursor/mcp.json or ~/.cursor/hooks.json."));
    console.error(RED("Launch the extension in debug mode and complete login first."));
    process.exit(2);
  }
  const tokenPreview = token.slice(0, 8) + "…" + token.slice(-4);

  const all = JSON.parse(fs.readFileSync(SCENARIOS_PATH, "utf-8"));
  const subset = all.filter((s) => s.realBackendSubset === true);
  const filtered = opts.filterIds ? subset.filter((s) => opts.filterIds.includes(s.id)) : subset;

  console.log(BOLD("\n══════════════════════════════════════════════════════"));
  console.log(BOLD(" CognitivTrust Hook Protocol — Cursor Real-backend Run"));
  console.log(BOLD("══════════════════════════════════════════════════════"));
  console.log(DIM(` Hook:      ${HOOK_PATH}`));
  console.log(DIM(` Backend:   ${opts.backend} (real)`));
  console.log(DIM(` Token:     ${tokenPreview}`));
  console.log(DIM(` Scenarios: ${filtered.length} (subset)`));
  console.log();

  const results = [];
  let passed = 0;
  let failed = 0;

  for (const scenario of filtered) {
    process.stdout.write(`\n${BOLD("[" + scenario.id + "]")} ${scenario.name}\n`);
    const result = runHook(scenario, opts.backend, token);
    if (result.timedOut) {
      console.log(RED(`  TIMEOUT after ${HOOK_TIMEOUT_MS} ms`));
      results.push({ scenarioId: scenario.id, pass: false, timedOut: true, result });
      failed++;
      continue;
    }
    const stdoutPreview = result.stdout.trim().slice(0, 200).replace(/\n/g, " ↵ ");
    console.log(DIM(`  exit: ${result.exitCode}  time: ${result.durationMs}ms`));
    if (stdoutPreview) console.log(DIM(`  stdout: ${stdoutPreview}`));

    const s = structuralChecks(scenario, result);
    for (const c of s.checks) {
      const icon = c.pass ? GREEN("  ✅") : RED("  ❌");
      console.log(`${icon} ${c.label}  ${DIM("(" + c.detail + ")")}`);
    }

    const observedVerdict =
      s.parsed && typeof s.parsed === "object"
        ? (s.parsed.permission !== undefined
            ? s.parsed.permission
            : s.parsed.continue === false
              ? "block"
              : s.parsed.continue === true
                ? (s.parsed.user_message ? "warn" : "allow")
                : s.parsed.followup_message !== undefined
                  ? "followup"
                  : "noop")
        : "unparseable";
    console.log(
      DIM(`  mock expected verdict: ${scenario.mockResponse.verdict} · real observed: ${observedVerdict}`)
    );

    if (s.pass) { console.log(GREEN("  PASS (protocol-compliant)")); passed++; }
    else { console.log(RED("  FAIL (protocol violation)")); failed++; }

    results.push({
      scenarioId: scenario.id,
      name: scenario.name,
      event: scenario.event,
      mockExpectedVerdict: scenario.mockResponse.verdict,
      realObservedVerdict: observedVerdict,
      pass: s.pass,
      result,
      checks: s.checks,
    });
  }

  console.log(BOLD("\n══════ SUMMARY (Cursor · real backend) ══════"));
  console.log(`  Total:  ${filtered.length}`);
  console.log(`  ${GREEN("Passed: " + passed)}`);
  console.log(`  ${failed > 0 ? RED("Failed: " + failed) : "Failed: 0"}`);
  const overallVerdict = failed === 0 ? "PASS" : passed > 0 ? "PARTIAL" : "FAIL";
  console.log(`  Verdict: ${overallVerdict === "PASS" ? GREEN(overallVerdict) : overallVerdict === "PARTIAL" ? YELLOW(overallVerdict) : RED(overallVerdict)}`);
  console.log();

  const outPath = opts.jsonOutput || path.join(__dirname, "cursor-real-results.json");
  fs.writeFileSync(
    outPath,
    JSON.stringify({ track: "cursor-real", backend: opts.backend, passed, failed, overallVerdict, results }, null, 2),
    "utf-8"
  );
  console.log(DIM("Results saved to: " + outPath));
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(RED("Fatal: " + err.message));
  process.exit(1);
});
