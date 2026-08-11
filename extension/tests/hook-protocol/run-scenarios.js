#!/usr/bin/env node
/**
 * CognitivTrust Hook Test — Mock-backend scenario runner
 *
 * 1. Starts mock-server.js on port 8799
 * 2. Iterates scenarios from scenarios.json (mock-track only)
 * 3. For each scenario:
 *    a. Sets MOCK_SCENARIO_ID env var so mock server returns correct response
 *    b. Spawns hook.js with stdin payload
 *    c. Captures { exitCode, stdout, stderr, durationMs }
 *    d. Reads the latest captured request from captured-requests.jsonl
 *    e. Runs validators and records result
 * 4. Writes REPORT.md (section stubs filled by emit-report.js later)
 * 5. Prints pass/fail summary to console
 *
 * Usage:
 *   node run-scenarios.js [--port 8799] [--ids P1,P2] [--json results.json]
 */

"use strict";

const { spawnSync, spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const { validate } = require("./validators");

const HOOK_PATH = path.join(__dirname, "..", "..", "sidecar", "hook.js");
const SCENARIOS_PATH = path.join(__dirname, "scenarios.json");
const CAPTURED_PATH = path.join(__dirname, "captured-requests.jsonl");
const MOCK_SERVER_PATH = path.join(__dirname, "mock-server.js");
const DEFAULT_MOCK_PORT = 8799;
const HOOK_TIMEOUT_MS = 12000;

function parseArgs() {
  const args = process.argv.slice(2);
  const opts = {
    port: DEFAULT_MOCK_PORT,
    filterIds: null,
    jsonOutput: null,
  };
  for (let i = 0; i < args.length; i += 2) {
    if (args[i] === "--port") opts.port = parseInt(args[i + 1], 10);
    else if (args[i] === "--ids") opts.filterIds = args[i + 1].split(",").map((s) => s.trim());
    else if (args[i] === "--json") opts.jsonOutput = args[i + 1];
  }
  return opts;
}

// ── Mock server lifecycle ────────────────────────

function startMockServer(port) {
  return new Promise((resolve, reject) => {
    const proc = spawn(process.execPath, [MOCK_SERVER_PATH, "--port", String(port)], {
      env: { ...process.env },
      stdio: ["ignore", "pipe", "pipe"],
    });

    let ready = false;
    let outputBuf = "";

    proc.stdout.on("data", (chunk) => {
      outputBuf += chunk.toString();
      if (!ready && outputBuf.includes("MOCK_SERVER_READY")) {
        ready = true;
        resolve(proc);
      }
    });

    proc.stderr.on("data", (chunk) => {
      process.stderr.write("[mock] " + chunk.toString());
    });

    proc.on("error", reject);
    proc.on("exit", (code) => {
      if (!ready) reject(new Error("Mock server exited with code " + code));
    });

    setTimeout(() => {
      if (!ready) reject(new Error("Mock server did not become ready within 5 s"));
    }, 5000);
  });
}

// ── Tell mock server which scenario to serve ────

function setMockScenario(port, scenarioId) {
  return new Promise((resolve, reject) => {
    const body = JSON.stringify({ scenarioId });
    const req = require("http").request(
      {
        hostname: "127.0.0.1",
        port,
        path: "/mock/set-scenario",
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(body),
        },
      },
      (res) => {
        let data = "";
        res.on("data", (c) => (data += c));
        res.on("end", () => resolve());
      }
    );
    req.on("error", reject);
    req.write(body);
    req.end();
  });
}

// ── Spawn hook.js for one scenario ──────────────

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
        CT_HOOK_TIMEOUT: "10000",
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

// ── Read last captured request for a scenario ───

function readCapturedRequest(scenarioId) {
  try {
    const lines = fs
      .readFileSync(CAPTURED_PATH, "utf-8")
      .trim()
      .split("\n")
      .filter(Boolean);
    // Walk backwards to find the latest entry matching this scenario
    for (let i = lines.length - 1; i >= 0; i--) {
      try {
        const entry = JSON.parse(lines[i]);
        if (entry.scenario_id === scenarioId) {
          return entry.request;
        }
      } catch {
        // skip malformed line
      }
    }
  } catch {
    // captured file may not exist yet
  }
  return null;
}

// ── Console formatting ───────────────────────────

function colorize(str, code) {
  if (!process.stdout.isTTY) return str;
  return `\x1b[${code}m${str}\x1b[0m`;
}
const GREEN = (s) => colorize(s, "32");
const RED = (s) => colorize(s, "31");
const YELLOW = (s) => colorize(s, "33");
const BOLD = (s) => colorize(s, "1");
const DIM = (s) => colorize(s, "2");

// ── Main ─────────────────────────────────────────

async function main() {
  const opts = parseArgs();
  const allScenarios = JSON.parse(fs.readFileSync(SCENARIOS_PATH, "utf-8"));

  const scenarios = allScenarios.filter(
    (s) =>
      s.expected.track === "mock" || s.expected.track === "both"
  );

  const filtered = opts.filterIds
    ? scenarios.filter((s) => opts.filterIds.includes(s.id))
    : scenarios;

  console.log(BOLD("\n══════════════════════════════════════════════════════"));
  console.log(BOLD(" CognitivTrust Hook Protocol — Mock-backend Test Run"));
  console.log(BOLD("══════════════════════════════════════════════════════"));
  console.log(DIM(` Hook:    ${HOOK_PATH}`));
  console.log(DIM(` Backend: http://127.0.0.1:${opts.port} (mock)`));
  console.log(DIM(` Scenarios: ${filtered.length}`));
  console.log();

  // Start mock server
  console.log("Starting mock server...");
  let mockProc;
  try {
    mockProc = await startMockServer(opts.port);
    console.log(GREEN("Mock server ready on port " + opts.port));
  } catch (err) {
    console.error(RED("Failed to start mock server: " + err.message));
    process.exit(1);
  }

  const backendUrl = `http://127.0.0.1:${opts.port}`;
  const token = "CT_TEST_TOKEN_MOCK";

  const allResults = [];
  let passed = 0;
  let failed = 0;

  for (const scenario of filtered) {
    process.stdout.write(`\n${BOLD("[" + scenario.id + "]")} ${scenario.name}\n`);

    // Clear capture file before each scenario so we can reliably find our entry
    try {
      fs.writeFileSync(CAPTURED_PATH, "", "utf-8");
    } catch (_) {}

    // Tell mock server which canned response to return
    try {
      await setMockScenario(opts.port, scenario.id);
    } catch (err) {
      console.log(RED(`  Failed to set mock scenario: ${err.message}`));
    }

    const result = runHook(scenario, backendUrl, token);

    if (result.timedOut) {
      console.log(RED("  TIMEOUT — hook did not complete within " + HOOK_TIMEOUT_MS + " ms"));
      allResults.push({ scenarioId: scenario.id, pass: false, timedOut: true, result, checks: [] });
      failed++;
      continue;
    }

    // Brief raw output summary
    const stdoutPreview = result.stdout.trim().slice(0, 120).replace(/\n/g, " ↵ ");
    const stderrPreview = result.stderr.trim().slice(0, 200).replace(/\n/g, " ↵ ");
    console.log(DIM(`  exit: ${result.exitCode}  time: ${result.durationMs}ms`));
    if (stdoutPreview) console.log(DIM(`  stdout: ${stdoutPreview}`));
    if (stderrPreview) console.log(DIM(`  stderr: ${stderrPreview}`));

    const capturedReq = readCapturedRequest(scenario.id);
    const validation = validate(scenario, result, capturedReq);

    for (const check of validation.checks) {
      const icon = check.pass ? GREEN("  ✅") : RED("  ❌");
      console.log(`${icon} ${check.label}`);
      if (!check.pass || process.env.VERBOSE) {
        console.log(DIM(`     → ${check.detail}`));
      }
    }

    if (validation.pass) {
      console.log(GREEN("  PASS"));
      passed++;
    } else {
      console.log(RED("  FAIL"));
      failed++;
    }

    allResults.push({
      scenarioId: scenario.id,
      name: scenario.name,
      event: scenario.event,
      mockVerdict: scenario.mockResponse.verdict,
      pass: validation.pass,
      result,
      checks: validation.checks,
      capturedReq,
      timedOut: false,
    });
  }

  // Shutdown mock
  mockProc.kill("SIGTERM");
  await new Promise((r) => setTimeout(r, 500));

  // Summary
  console.log(BOLD("\n══════ SUMMARY ══════"));
  console.log(`  Total:  ${filtered.length}`);
  console.log(`  ${GREEN("Passed: " + passed)}`);
  console.log(`  ${failed > 0 ? RED("Failed: " + failed) : "Failed: 0"}`);
  const overallVerdict = failed === 0 ? "PASS" : passed > 0 ? "PARTIAL" : "FAIL";
  console.log(`  Verdict: ${overallVerdict === "PASS" ? GREEN(overallVerdict) : overallVerdict === "PARTIAL" ? YELLOW(overallVerdict) : RED(overallVerdict)}`);
  console.log();

  if (opts.jsonOutput) {
    fs.writeFileSync(
      opts.jsonOutput,
      JSON.stringify({ track: "mock", passed, failed, overallVerdict, results: allResults }, null, 2),
      "utf-8"
    );
    console.log(DIM("Results saved to: " + opts.jsonOutput));
  } else {
    // Always write to a default file so emit-report can pick it up
    const defaultOut = path.join(__dirname, "mock-results.json");
    fs.writeFileSync(
      defaultOut,
      JSON.stringify({ track: "mock", passed, failed, overallVerdict, results: allResults }, null, 2),
      "utf-8"
    );
    console.log(DIM("Results saved to: " + defaultOut));
  }

  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(RED("Fatal: " + err.message));
  process.exit(1);
});
