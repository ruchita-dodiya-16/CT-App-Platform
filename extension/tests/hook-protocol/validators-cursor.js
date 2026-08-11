"use strict";
/**
 * Per-scenario assertion library for the CURSOR hook protocol.
 *
 * Shape of Cursor responses (vs Claude):
 *   beforeShellExecution / beforeMCPExecution:
 *     allow → { permission: "allow", agent_message: MCP_NUDGE }
 *     ask   → { permission: "ask",   user_message, agent_message }
 *     deny  → { permission: "deny",  user_message, agent_message }
 *   beforeSubmitPrompt:
 *     allow → { continue: true }
 *     warn  → { continue: true,  user_message }
 *     block → { continue: false, user_message }
 *   beforeReadFile:
 *     allow → { permission: "allow" }
 *     deny  → { permission: "deny" }
 *   afterFileEdit / after* → {}
 *   stop:
 *     allow    → {}
 *     followup → { followup_message }
 *
 * Every Cursor response is exit 0 — verdicts travel through stdout JSON only.
 */

const MCP_NUDGE_FRAGMENT = "CognitivTrust MCP tools are available";

function validateCursor(scenario, result, capturedReq) {
  const checks = [];

  // ── 1. Exit code ────────────────────────────────
  if (scenario.expected.exitCode !== undefined) {
    const got = result.exitCode;
    const want = scenario.expected.exitCode;
    checks.push({
      label: "Protocol compliance — exit code",
      pass: got === want,
      detail: `expected ${want}, got ${got}`,
    });
  }

  // ── 2. stderr non-empty (block events also log) ─
  if (scenario.expected.stderrNonEmpty === true) {
    const trimmed = (result.stderr || "").trim();
    checks.push({
      label: "Protocol compliance — stderr non-empty",
      pass: trimmed.length > 0,
      detail: trimmed.length > 0 ? "stderr has content ✓" : "stderr was empty",
    });
  }

  // ── 3. Parse stdout JSON ────────────────────────
  let stdoutObj = null;
  const stdoutTrimmed = (result.stdout || "").trim();
  if (stdoutTrimmed) {
    try {
      stdoutObj = JSON.parse(stdoutTrimmed);
      checks.push({
        label: "Protocol compliance — stdout is valid JSON",
        pass: true,
        detail: "parsed successfully ✓",
      });
    } catch {
      checks.push({
        label: "Protocol compliance — stdout is valid JSON",
        pass: false,
        detail: `JSON parse failed: ${stdoutTrimmed.slice(0, 120)}`,
      });
    }
  } else {
    checks.push({
      label: "Protocol compliance — stdout present",
      pass: false,
      detail: "Cursor hooks MUST emit stdout JSON (even '{}')",
    });
  }

  // ── 4. stdoutEquals (exact match: {}) ───────────
  if (scenario.expected.stdoutEquals !== undefined) {
    const want = scenario.expected.stdoutEquals;
    const got = stdoutTrimmed;
    checks.push({
      label: `Protocol compliance — stdout === ${JSON.stringify(want)}`,
      pass: got === want,
      detail: got === want ? "exact match ✓" : `got: ${got.slice(0, 120)}`,
    });
  }

  // ── 5. stdoutHasKey (followup_message etc) ──────
  if (scenario.expected.stdoutHasKey && stdoutObj !== null) {
    const key = scenario.expected.stdoutHasKey;
    const has = Object.prototype.hasOwnProperty.call(stdoutObj, key);
    checks.push({
      label: `Protocol compliance — stdout has key "${key}"`,
      pass: has,
      detail: has ? `present ✓` : `keys: ${Object.keys(stdoutObj).join(", ")}`,
    });
  }

  // ── 6. stdoutValueEquals — expected k/v pairs ───
  if (scenario.expected.stdoutValueEquals && stdoutObj !== null) {
    for (const [k, v] of Object.entries(scenario.expected.stdoutValueEquals)) {
      const got = stdoutObj[k];
      checks.push({
        label: `Protocol compliance — stdout.${k} === ${JSON.stringify(v)}`,
        pass: got === v,
        detail: `got: ${JSON.stringify(got)}`,
      });
    }
  }

  // ── 7. user_message content checks ──────────────
  if (Array.isArray(scenario.expected.userMessageContains) && stdoutObj !== null) {
    const msg = stdoutObj.user_message || "";
    for (const needle of scenario.expected.userMessageContains) {
      const found = msg.includes(needle);
      checks.push({
        label: `Intelligence injection — user_message contains "${needle}"`,
        pass: found,
        detail: found ? "found ✓" : `not found. user_message preview: ${msg.slice(0, 300)}`,
      });
    }
  }

  // ── 8. agent_message content checks ─────────────
  if (Array.isArray(scenario.expected.agentMessageContains) && stdoutObj !== null) {
    const msg = stdoutObj.agent_message || "";
    for (const needle of scenario.expected.agentMessageContains) {
      const found = msg.includes(needle);
      checks.push({
        label: `Intelligence injection — agent_message contains "${needle}"`,
        pass: found,
        detail: found ? "found ✓" : `not found. agent_message preview: ${msg.slice(0, 300)}`,
      });
    }
  }

  // ── 9. followup_message content checks ──────────
  if (Array.isArray(scenario.expected.followupMessageContains) && stdoutObj !== null) {
    const msg = stdoutObj.followup_message || "";
    for (const needle of scenario.expected.followupMessageContains) {
      const found = msg.includes(needle);
      checks.push({
        label: `Stop followup — followup_message contains "${needle}"`,
        pass: found,
        detail: found ? "found ✓" : `not found. followup_message preview: ${msg.slice(0, 300)}`,
      });
    }
  }

  // ── 10. CIntel1 — all four intelligence fields in user_message ──
  if (scenario.expected.cIntel1Check === true && stdoutObj !== null) {
    const msg = stdoutObj.user_message || "";
    const fields = [
      { token: "Intent:", label: "intelligence.intent" },
      { token: "•", label: "guidance bullet (•)" },
      { token: "rules evaluated", label: "rule_count" },
      { token: "analyzed in", label: "elapsed_ms" },
    ];
    for (const f of fields) {
      const found = msg.includes(f.token);
      checks.push({
        label: `CIntel1 — user_message contains ${f.label}`,
        pass: found,
        detail: found ? "present ✓" : `"${f.token}" not found in user_message`,
      });
    }
  }

  // ── 11. CNeg1 — Cursor NEVER uses exit-code-based signalling ────
  if (scenario.expected.cNeg1Check === true) {
    checks.push({
      label: "CNeg1 — Cursor block MUST use exit 0 + permission JSON (not exit 2)",
      pass: result.exitCode === 0,
      detail:
        result.exitCode === 0
          ? "exit 0 as required ✓"
          : `VIOLATION: exit ${result.exitCode} — Cursor hooks should always exit 0`,
    });
  }

  // ── 12. Context-forwarding (CCtx1) ──────────────
  if (capturedReq) {
    const req = capturedReq;
    const ctxFields = ["repo_name", "branch_name", "commit_sha", "working_directory"];
    for (const f of ctxFields) {
      const present = req[f] !== undefined && req[f] !== null && req[f] !== "";
      checks.push({
        label: `Context presence — analyze payload.${f}`,
        pass: present,
        detail: present ? `"${String(req[f]).slice(0, 60)}" ✓` : "field empty or missing",
      });
    }

    // Event-specific
    const ev = req.hook_event_name;
    if (ev === "beforeShellExecution" || ev === "beforeMCPExecution") {
      const hasCommand =
        (req.command !== undefined && req.command !== "") ||
        req.tool_input !== "";
      checks.push({
        label: "Context presence — command or tool_input",
        pass: hasCommand,
        detail: hasCommand ? "forwarded ✓" : "both empty",
      });
    }
    if (ev === "beforeSubmitPrompt") {
      const hasPrompt = typeof req.prompt === "string" && req.prompt.length > 0;
      checks.push({
        label: "Context presence — analyze payload.prompt",
        pass: hasPrompt,
        detail: hasPrompt ? `"${req.prompt.slice(0, 80)}" ✓` : "missing or empty",
      });
    }
    if (ev === "beforeReadFile") {
      const hasFile = typeof req.file_path === "string" && req.file_path.length > 0;
      checks.push({
        label: "Context presence — analyze payload.file_path",
        pass: hasFile,
        detail: hasFile ? `"${req.file_path}" ✓` : "missing",
      });
    }
    if (ev === "afterFileEdit") {
      const hasContent =
        (req.file_path !== undefined && req.file_path !== "") ||
        (req.code_snippet !== undefined && req.code_snippet !== "");
      checks.push({
        label: "Context presence — file_path or code_snippet",
        pass: hasContent,
        detail: hasContent ? "forwarded ✓" : "both empty",
      });
    }
  }

  const allPass = checks.every((c) => c.pass);
  return { pass: allPass, checks };
}

module.exports = { validateCursor, MCP_NUDGE_FRAGMENT };
