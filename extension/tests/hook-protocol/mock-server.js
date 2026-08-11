#!/usr/bin/env node
/**
 * CognitivTrust Hook Test — Zero-dependency mock backend
 *
 * Serves two endpoints the hook.js calls:
 *   POST /v1/governance/hooks/handshake  → { status: "ok" }
 *   POST /v1/governance/policies/analyze → canned response from scenarios.json
 *
 * Matching strategy for /analyze:
 *   The request body contains hook_event_name + command/prompt/file_path.
 *   We match against the first scenario whose stdin fields overlap the
 *   incoming body, resolved by the MOCK_SCENARIO_ID env var the runner
 *   sets before each spawn.
 *
 * Captured request bodies are appended to captured-requests.jsonl for
 * context-presence assertions by validators.js.
 *
 * Usage:
 *   node mock-server.js [--port 8799]
 *
 * Signals:
 *   SIGTERM / SIGINT → graceful shutdown
 */

"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");

const SCENARIOS_PATH = path.join(__dirname, "scenarios.json");
const CURSOR_SCENARIOS_PATH = path.join(__dirname, "scenarios-cursor.json");
const CAPTURED_PATH = path.join(__dirname, "captured-requests.jsonl");

// Load Claude scenarios (always present) and Cursor scenarios (optional).
// Both indexed into a single id→scenario map; Cursor uses C* ids so no collisions.
const scenarioById = {};
function loadScenarios(p) {
  if (!fs.existsSync(p)) return;
  const arr = JSON.parse(fs.readFileSync(p, "utf-8"));
  for (const s of arr) scenarioById[s.id] = s;
}
loadScenarios(SCENARIOS_PATH);
loadScenarios(CURSOR_SCENARIOS_PATH);

// Active scenario ID — set via POST /mock/set-scenario
let activeScenarioId = null;

function parseArgs() {
  const args = process.argv.slice(2);
  let port = 8799;
  for (let i = 0; i < args.length; i += 2) {
    if (args[i] === "--port") port = parseInt(args[i + 1], 10);
  }
  return { port };
}

function readBody(req) {
  return new Promise((resolve) => {
    let buf = "";
    req.on("data", (c) => (buf += c));
    req.on("end", () => {
      try {
        resolve(JSON.parse(buf));
      } catch {
        resolve({});
      }
    });
  });
}

function send(res, statusCode, body) {
  const data = JSON.stringify(body);
  res.writeHead(statusCode, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(data),
  });
  res.end(data);
}

async function handleRequest(req, res) {
  const url = req.url.split("?")[0];

  // ── Control: set active scenario ──────────────
  if (url === "/mock/set-scenario" && req.method === "POST") {
    const body = await readBody(req);
    activeScenarioId = body.scenarioId || null;
    send(res, 200, { ok: true, activeScenarioId });
    return;
  }

  // ── Control: get active scenario ──────────────
  if (url === "/mock/get-scenario" && req.method === "GET") {
    send(res, 200, { activeScenarioId });
    return;
  }

  // ── Handshake ──────────────────────────────────
  if (url === "/v1/governance/hooks/handshake" && req.method === "POST") {
    await readBody(req); // drain
    send(res, 200, { status: "ok" });
    return;
  }

  // ── Policy analysis ────────────────────────────
  if (url === "/v1/governance/policies/analyze" && req.method === "POST") {
    const body = await readBody(req);

    // Use the scenario ID set by the runner via /mock/set-scenario
    const scenarioId = activeScenarioId;
    const scenario = scenarioId ? scenarioById[scenarioId] : null;

    // Capture request for context assertions
    const captureEntry = {
      ts: new Date().toISOString(),
      scenario_id: scenarioId || "unknown",
      request: body,
    };
    try {
      fs.appendFileSync(
        CAPTURED_PATH,
        JSON.stringify(captureEntry) + "\n",
        "utf-8"
      );
    } catch (_) {
      // non-critical
    }

    if (!scenario) {
      // Unknown scenario — default allow so the hook doesn't stall
      send(res, 200, {
        verdict: "allow",
        violations: [],
        intelligence: null,
        message: "mock: unknown scenario, defaulting to allow",
      });
      return;
    }

    send(res, 200, scenario.mockResponse);
    return;
  }

  // ── 404 catch-all ──────────────────────────────
  send(res, 404, { error: "not found", path: url });
}

async function main() {
  const { port } = parseArgs();

  // Clear stale capture file at server start
  try {
    fs.writeFileSync(CAPTURED_PATH, "", "utf-8");
  } catch (_) {}

  const server = http.createServer((req, res) => {
    handleRequest(req, res).catch((err) => {
      process.stderr.write("[mock-server] error: " + err.message + "\n");
      send(res, 500, { error: err.message });
    });
  });

  server.listen(port, "127.0.0.1", () => {
    // Write PID file so runner can verify server started
    try {
      fs.writeFileSync(
        path.join(__dirname, "mock-server.pid"),
        String(process.pid),
        "utf-8"
      );
    } catch (_) {}
    // Signal readiness on stdout — runner waits for this line
    process.stdout.write("MOCK_SERVER_READY port=" + port + "\n");
  });

  function shutdown() {
    server.close(() => {
      try {
        fs.unlinkSync(path.join(__dirname, "mock-server.pid"));
      } catch (_) {}
      process.exit(0);
    });
  }

  process.on("SIGTERM", shutdown);
  process.on("SIGINT", shutdown);
}

main();
