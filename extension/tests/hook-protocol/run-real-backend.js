#!/usr/bin/env node
/**
 * CognitivTrust Hook Test — Real-backend cross-check
 *
 * Replays the "realBackendSubset: true" scenarios from scenarios.json against
 * the live backend. Does NOT assert on verdicts (backend is authoritative) —
 * only asserts that:
 *   1. The hook produces exit code 0 or 2 (valid Claude protocol codes)
 *   2. When exit code is 0, stdout (if present) is valid JSON
 *   3. When exit code is 0, stdout JSON has valid keys:
 *      { systemMessage } | { decision, reason } | {}
 *   4. Exit code 2 → stderr is non-empty
 *
 * Token acquisition strategy (in order of precedence):
 *   1. --token flag
 *   2. CT_GOVERNANCE_TOKEN env var
 *   3. CT_GOVERNANCE_JWT env var
 *   4. Read from ~/.claude.json mcpServers.cognitivtrust.headers.Authorization
 *
 * Usage:
 *   node run-real-backend.js --backend https://localhost/api [--token <jwt>]
 *   CT_GOVERNANCE_TOKEN=xxx node run-real-backend.js --backend https://localhost/api
 *
 * Output: real-results.json + appended section to REPORT.md
 */

"use strict";

process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0"; // allow self-signed cert in dev

const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const os = require("os");

const HOOK_PATH = path.join(__dirname, "..", "..", "sidecar", "hook.js");
const SCENARIOS_PATH = path.join(__dirname, "scenarios.json");
const HOOK_TIMEOUT_MS = 30000;

function parseArgs() {
  const args = process.argv.slice(2);
  const opts = {
    backend: "https://localhost/api",
    token: null,
  };
  for (let i = 0; i < args.length; i += 2) {
    if (args[i] === "--backend") opts.backend = args[i + 1];
    else if (args[i] === "--token") opts.token = args[i + 1];
  }
  return opts;
}

function resolveToken(opts) {
  if (opts.token) return opts.token;
  if (process.env.CT_GOVERNANCE_TOKEN) return process.env.CT_GOVERNANCE_TOKEN;
  if (process.env.CT_GOVERNANCE_JWT) return process.env.CT_GOVERNANCE_JWT;

  // Try ~/.claude.json
  try {
    const claudeJson = JSON.parse(
      fs.readFileSync(path.join(os.homedir(), ".claude.json"), "utf-8")
    );
    const entry = ((claudeJson.mcpServers || {}).cognitivtrust || {});
    const authHeader = (entry.headers || {}).Authorization || "";
    if (authHeader.startsWith("Bearer ")) {
      return authHeader.slice("Bearer ".length);
    }
    if (authHeader) return authHeader;
  } catch {
    // no claude.json
  }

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
        CT_HOOK_TIMEOUT: "25000",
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

function validateProtocolOnly(result) {
  const checks = [];
  const exitCode = result.exitCode;

  // Valid exit codes for Claude protocol: 0 or 2
  const validExit = exitCode === 0 || exitCode === 2;
  checks.push({
    label: "Protocol compliance — exit code is 0 or 2",
    pass: validExit,
    detail: `got ${exitCode}`,
  });

  if (exitCode === 0 && result.stdout.trim()) {
    let parsed = null;
    try {
      parsed = JSON.parse(result.stdout.trim());
    } catch {
      checks.push({
        label: "Protocol compliance — stdout is valid JSON",
        pass: false,
        detail: `parse failed: ${result.stdout.trim().slice(0, 120)}`,
      });
    }
    if (parsed !== null) {
      checks.push({
        label: "Protocol compliance — stdout is valid JSON",
        pass: true,
        detail: "parsed ✓",
      });
      // Keys must be one of the allowed shapes
      const keys = Object.keys(parsed);
      const validShape =
        keys.length === 0 ||
        keys.includes("systemMessage") ||
        (keys.includes("decision") && keys.includes("reason")) ||
        keys.includes("user_message");
      checks.push({
        label: "Protocol compliance — stdout JSON has valid Claude-protocol shape",
        pass: validShape,
        detail: `keys: ${keys.join(", ")}`,
      });
    }
  }

  if (exitCode === 2) {
    const stderrOk = result.stderr.trim().length > 0;
    checks.push({
      label: "Protocol compliance — exit 2 has non-empty stderr",
      pass: stderrOk,
      detail: stderrOk ? "stderr present ✓" : "stderr was empty",
    });
  }

  return {
    pass: checks.every((c) => c.pass),
    checks,
  };
}

function colorize(str, code) {
  if (!process.stdout.isTTY) return str;
  return `\x1b[${code}m${str}\x1b[0m`;
}
const GREEN = (s) => colorize(s, "32");
const RED = (s) => colorize(s, "31");
const YELLOW = (s) => colorize(s, "33");
const BOLD = (s) => colorize(s, "1");
const DIM = (s) => colorize(s, "2");

async function main() {
  const opts = parseArgs();
  const token = resolveToken(opts);

  console.log(BOLD("\n══════════════════════════════════════════════════════"));
  console.log(BOLD(" CognitivTrust Hook Protocol — Real-backend Cross-check"));
  console.log(BOLD("══════════════════════════════════════════════════════"));
  console.log(DIM(` Backend: ${opts.backend}`));

  if (!token) {
    console.log(YELLOW("\n  No token found. Running setup to obtain one...\n"));
    console.log("  Please run the following command manually, then re-run this script:");
    console.log(`  node ${path.join(__dirname, "..", "..", "bin", "setup-claude.js")} --backend ${opts.backend}\n`);

    // Also attempt to run setup automatically
    const setupPath = path.join(__dirname, "..", "..", "bin", "setup-claude.js");
    if (fs.existsSync(setupPath)) {
      console.log("  Attempting to launch browser-based OAuth setup...");
      const { execSync } = require("child_process");
      try {
        execSync(
          `${process.execPath} "${setupPath}" --backend "${opts.backend}" --frontend "https://localhost"`,
          { stdio: "inherit", timeout: 310000 }
        );
        // After setup completes, re-resolve the token
        const freshToken = resolveToken(opts);
        if (!freshToken) {
          console.error(RED("Setup completed but token still not found in ~/.claude.json"));
          process.exit(1);
        }
        return runWithToken(freshToken, opts);
      } catch (err) {
        console.error(RED("Setup failed or timed out: " + err.message));
        process.exit(1);
      }
    }

    process.exit(1);
  }

  return runWithToken(token, opts);
}

async function runWithToken(token, opts) {
  const allScenarios = JSON.parse(fs.readFileSync(SCENARIOS_PATH, "utf-8"));
  const scenarios = allScenarios.filter((s) => s.realBackendSubset === true);

  console.log(DIM(` Token: ...${token.slice(-8)}`));
  console.log(DIM(` Scenarios: ${scenarios.length} (real-backend subset)`));
  console.log();

  const allResults = [];
  let protocolPassed = 0;
  let protocolFailed = 0;

  for (const scenario of scenarios) {
    process.stdout.write(`\n${BOLD("[" + scenario.id + "]")} ${scenario.name}\n`);
    console.log(DIM(`  Expected mock verdict: ${scenario.mockResponse.verdict}`));

    const result = runHook(scenario, opts.backend, token);

    if (result.timedOut) {
      console.log(RED("  TIMEOUT — hook did not complete within " + HOOK_TIMEOUT_MS + " ms"));
      allResults.push({
        scenarioId: scenario.id,
        name: scenario.name,
        timedOut: true,
        result,
        protocolPass: false,
        checks: [],
      });
      protocolFailed++;
      continue;
    }

    const stdoutPreview = result.stdout.trim().slice(0, 200).replace(/\n/g, " ↵ ");
    const stderrPreview = result.stderr.trim().slice(0, 300).replace(/\n/g, " ↵ ");
    console.log(DIM(`  exit: ${result.exitCode}  time: ${result.durationMs}ms`));
    if (stdoutPreview) console.log(DIM(`  stdout: ${stdoutPreview}`));

    // Infer real verdict from response
    let realVerdict = "allow";
    try {
      const parsed = JSON.parse(result.stdout.trim() || "{}");
      if (result.exitCode === 2) realVerdict = "block";
      else if (parsed.decision === "block") realVerdict = "block";
      else if (parsed.systemMessage) realVerdict = "warn/allow";
    } catch {
      realVerdict = result.exitCode === 2 ? "block" : "allow";
    }

    console.log(DIM(`  Real backend verdict (inferred): ${realVerdict}`));
    if (stderrPreview) {
      // Filter out DEBUG lines to reduce noise
      const filtered = stderrPreview.split(" ↵ ").filter((l) => !l.startsWith("DEBUG:")).join(" ↵ ");
      if (filtered) console.log(DIM(`  stderr: ${filtered.slice(0, 200)}`));
    }

    const validation = validateProtocolOnly(result);
    for (const check of validation.checks) {
      const icon = check.pass ? GREEN("  ✅") : RED("  ❌");
      console.log(`${icon} ${check.label}`);
      if (!check.pass || process.env.VERBOSE) {
        console.log(DIM(`     → ${check.detail}`));
      }
    }

    if (validation.pass) {
      console.log(GREEN("  Protocol compliance: PASS"));
      protocolPassed++;
    } else {
      console.log(RED("  Protocol compliance: FAIL"));
      protocolFailed++;
    }

    allResults.push({
      scenarioId: scenario.id,
      name: scenario.name,
      event: scenario.event,
      mockExpectedVerdict: scenario.mockResponse.verdict,
      realVerdictInferred: realVerdict,
      protocolPass: validation.pass,
      result,
      checks: validation.checks,
      timedOut: false,
    });
  }

  // Summary
  console.log(BOLD("\n══════ REAL BACKEND SUMMARY ══════"));
  console.log(`  Scenarios run: ${scenarios.length}`);
  console.log(`  Protocol compliance: ${protocolPassed}/${scenarios.length}`);
  if (protocolFailed > 0) {
    console.log(RED(`  Protocol failures: ${protocolFailed}`));
  }
  console.log();

  const overallVerdict =
    protocolFailed === 0 ? "PASS" : protocolPassed > 0 ? "PARTIAL" : "FAIL";

  const outputPath = path.join(__dirname, "real-results.json");
  fs.writeFileSync(
    outputPath,
    JSON.stringify(
      {
        track: "real-backend",
        backend: opts.backend,
        protocolPassed,
        protocolFailed,
        overallVerdict,
        note: "Real-backend verdicts are observed, not asserted. Only Claude protocol compliance is asserted.",
        results: allResults,
      },
      null,
      2
    ),
    "utf-8"
  );
  console.log(DIM("Results saved to: " + outputPath));
  process.exit(protocolFailed > 0 ? 1 : 0);
}

main().catch((err) => {
  const RED = (s) => `\x1b[31m${s}\x1b[0m`;
  console.error(RED("Fatal: " + err.message));
  process.exit(1);
});
