"use strict";
/**
 * Per-scenario assertion library.
 *
 * validate(scenario, result, capturedRequest) → ValidationResult
 *
 * ValidationResult: {
 *   pass: boolean,
 *   checks: Check[],
 * }
 *
 * Check: {
 *   label: string,
 *   pass: boolean,
 *   detail?: string,
 * }
 */

const MCP_NUDGE_FRAGMENT = "CognitivTrust MCP tools are available";

/**
 * Run all applicable assertions for one scenario execution.
 *
 * @param {object} scenario  - entry from scenarios.json
 * @param {object} result    - { exitCode, stdout, stderr, durationMs }
 * @param {object|null} capturedReq - the analyzed payload body captured by mock-server
 */
function validate(scenario, result, capturedReq) {
  const checks = [];

  // ── 1. Exit-code check ─────────────────────────
  if (scenario.expected.exitCode !== undefined) {
    const got = result.exitCode;
    const want = scenario.expected.exitCode;
    checks.push({
      label: "Protocol compliance — exit code",
      pass: got === want,
      detail: `expected ${want}, got ${got}`,
    });
  }

  // ── 2. stdout emptiness (PreToolUse BLOCK must be silent) ───────
  if (scenario.expected.stdoutEmpty === true) {
    const trimmed = (result.stdout || "").trim();
    checks.push({
      label: "Protocol compliance — stdout MUST be empty on block (exit 2)",
      pass: trimmed === "",
      detail: trimmed === "" ? "stdout is empty ✓" : `stdout was: ${trimmed.slice(0, 120)}`,
    });
  }

  // ── 3. stderr non-empty ────────────────────────
  if (scenario.expected.stderrNonEmpty === true) {
    const trimmed = (result.stderr || "").trim();
    checks.push({
      label: "Protocol compliance — stderr non-empty",
      pass: trimmed.length > 0,
      detail: trimmed.length > 0 ? "stderr has content ✓" : "stderr was empty",
    });
  }

  // ── 4. stderr contains expected strings ────────
  if (Array.isArray(scenario.expected.stderrContains)) {
    for (const needle of scenario.expected.stderrContains) {
      const combined = (result.stderr || "");
      const found = combined.includes(needle);
      checks.push({
        label: `Protocol compliance — stderr contains "${needle}"`,
        pass: found,
        detail: found ? "found ✓" : `not found in stderr (${combined.slice(0, 200)})`,
      });
    }
  }

  // ── 5. Parse stdout JSON ───────────────────────
  let stdoutObj = null;
  const stdoutTrimmed = (result.stdout || "").trim();
  if (stdoutTrimmed) {
    try {
      stdoutObj = JSON.parse(stdoutTrimmed);
    } catch {
      checks.push({
        label: "Protocol compliance — stdout is valid JSON",
        pass: false,
        detail: `JSON parse failed: ${stdoutTrimmed.slice(0, 120)}`,
      });
    }
    if (stdoutObj !== null) {
      checks.push({
        label: "Protocol compliance — stdout is valid JSON",
        pass: true,
        detail: "parsed successfully ✓",
      });
    }
  }

  // ── 6. Expected stdout key (systemMessage / decision) ─────────
  if (scenario.expected.stdoutKey && stdoutObj !== null) {
    const key = scenario.expected.stdoutKey;
    const hasKey = Object.prototype.hasOwnProperty.call(stdoutObj, key);
    checks.push({
      label: `Protocol compliance — stdout has key "${key}"`,
      pass: hasKey,
      detail: hasKey ? `key present ✓` : `keys present: ${Object.keys(stdoutObj).join(", ")}`,
    });
  }

  // ── 7. decision === "block" ────────────────────
  if (scenario.expected.stdoutDecision === "block" && stdoutObj !== null) {
    const got = stdoutObj.decision;
    checks.push({
      label: 'Protocol compliance — stdout.decision === "block"',
      pass: got === "block",
      detail: `got: ${JSON.stringify(got)}`,
    });
  }

  // ── 8. reason present for block ───────────────
  if (scenario.expected.stdoutHasReason === true && stdoutObj !== null) {
    const r = stdoutObj.reason;
    const ok = typeof r === "string" && r.length > 0;
    checks.push({
      label: "Protocol compliance — stdout.reason is non-empty string",
      pass: ok,
      detail: ok ? `reason: "${r.slice(0, 80)}" ✓` : `reason is: ${JSON.stringify(r)}`,
    });
  }

  // ── 9. systemMessage content checks ───────────
  if (Array.isArray(scenario.expected.systemMessageContains) && stdoutObj !== null) {
    const msg = (stdoutObj.systemMessage || "") + (stdoutObj.user_message || "");
    for (const needle of scenario.expected.systemMessageContains) {
      const found = msg.includes(needle);
      checks.push({
        label: `Intelligence injection — systemMessage contains "${needle}"`,
        pass: found,
        detail: found ? "found ✓" : `not found. Message preview: ${msg.slice(0, 300)}`,
      });
    }
  }

  // ── 10. Intel1 — all four intelligence fields ──
  if (scenario.expected.intel1Check === true && stdoutObj !== null) {
    const msg = stdoutObj.systemMessage || "";
    const fields = [
      { token: "Intent:", label: "intelligence.intent" },
      { token: "•", label: "guidance bullet (•)" },
      { token: "rules evaluated", label: "rule_count" },
      { token: "analyzed in", label: "elapsed_ms" },
    ];
    for (const f of fields) {
      const found = msg.includes(f.token);
      checks.push({
        label: `Intel1 — systemMessage contains ${f.label}`,
        pass: found,
        detail: found ? "present ✓" : `"${f.token}" not found in message`,
      });
    }
  }

  // ── 11. Neg1 — block on PreToolUse → no stdout ─
  if (scenario.expected.neg1Check === true) {
    const trimmed = (result.stdout || "").trim();
    checks.push({
      label: "Neg1 — PreToolUse block: stdout MUST be empty (Claude protocol guardrail)",
      pass: trimmed === "",
      detail: trimmed === "" ? "stdout empty as required ✓" : `VIOLATION: stdout was non-empty: ${trimmed.slice(0, 120)}`,
    });
  }

  // ── 12. Context-forwarding (Ctx1) ─────────────
  if (capturedReq) {
    const req = capturedReq;
    // Git context fields — populated from gitContext() in hook.js
    const ctxFields = ["repo_name", "branch_name", "commit_sha", "working_directory"];
    for (const f of ctxFields) {
      const present = req[f] !== undefined && req[f] !== null && req[f] !== "";
      checks.push({
        label: `Context presence — analyze payload.${f}`,
        pass: present,
        detail: present ? `"${String(req[f]).slice(0, 60)}" ✓` : "field empty or missing",
      });
    }

    // Event-specific fields
    if (req.hook_event_name === "PreToolUse" || req.hook_event_name === "PostToolUse") {
      const hasCommand = req.command !== undefined && req.command !== "";
      const hasToolName = req.tool_name !== undefined && req.tool_name !== "";
      const hasToolInput = req.tool_input !== undefined && req.tool_input !== "";
      checks.push({
        label: "Context presence — analyze payload.tool_name",
        pass: hasToolName,
        detail: hasToolName ? `"${req.tool_name}" ✓` : "missing",
      });
      // command or file_path or code_snippet — at least one should be set
      const hasContent = hasCommand || req.file_path !== "" || req.code_snippet !== "";
      checks.push({
        label: "Context presence — analyze payload has command/file_path/code_snippet",
        pass: hasContent,
        detail: hasContent ? "content field present ✓" : "all content fields empty",
      });
      checks.push({
        label: "Context presence — analyze payload.tool_input (serialized)",
        pass: hasToolInput,
        detail: hasToolInput ? "tool_input forwarded ✓" : "tool_input missing",
      });
    }

    if (req.hook_event_name === "UserPromptSubmit") {
      const hasPrompt = typeof req.prompt === "string" && req.prompt.length > 0;
      checks.push({
        label: "Context presence — analyze payload.prompt",
        pass: hasPrompt,
        detail: hasPrompt ? `"${req.prompt.slice(0, 80)}" ✓` : "missing or empty",
      });
    }
  }

  const allPass = checks.every((c) => c.pass);
  return { pass: allPass, checks };
}

module.exports = { validate, MCP_NUDGE_FRAGMENT };
