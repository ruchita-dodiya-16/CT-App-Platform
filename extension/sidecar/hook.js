#!/usr/bin/env node
/**
 * CognitivTrust — IDE Security Hook (Node.js, zero dependencies).
 *
 * Speaks two distinct hook protocols:
 *
 * ┌─────────────────────────────────────────────────────────────┐
 * │ CURSOR / VS CODE                                           │
 * │                                                             │
 * │ beforeShellExecution / beforeMCPExecution / beforeReadFile:  │
 * │   Allow  → stdout {}                                        │
 * │   Warn   → stdout { user_message, agent_message }           │
 * │   Block  → stdout { decision:"deny", user_message,          │
 * │                      agent_message }                        │
 * │                                                             │
 * │ beforeSubmitPrompt:                                         │
 * │   Allow  → stdout {}                                        │
 * │   Warn   → stdout { user_message }                          │
 * │   Block  → stdout { decision:"block", user_message }        │
 * │                                                             │
 * │ afterFileEdit / afterShellExecution / afterMCPExecution:     │
 * │   Always → stdout {}  (informational only)                  │
 * │                                                             │
 * │ stop:                                                       │
 * │   Allow  → stdout {}                                        │
 * │   Msg    → stdout { followup_message }                      │
 * ├─────────────────────────────────────────────────────────────┤
 * │ CLAUDE CODE                                                 │
 * │                                                             │
 * │ PreToolUse (Bash, Edit, Write, Read, etc.):                 │
 * │   Allow  → exit 0 (no stdout)                               │
 * │   Warn   → exit 0 + { systemMessage }                       │
 * │   Block  → exit 2 + stderr reason                           │
 * │     or  → exit 0 + { hookSpecificOutput: {                  │
 * │              hookEventName: "PreToolUse",                    │
 * │              permissionDecision: "deny",                     │
 * │              permissionDecisionReason: "..." } }             │
 * │                                                             │
 * │ UserPromptSubmit:                                           │
 * │   Allow  → exit 0                                           │
 * │   Warn   → exit 0 + { systemMessage }                       │
 * │   Block  → exit 0 + { decision:"block", reason:"..." }      │
 * │                                                             │
 * │ PostToolUse / PostToolUseFailure:                            │
 * │   Allow  → exit 0                                           │
 * │   Warn   → exit 0 + { systemMessage }                       │
 * │   Block  → exit 0 + { decision:"block", reason:"..." }      │
 * │                                                             │
 * │ Stop:                                                       │
 * │   Allow  → exit 0                                           │
 * │   Msg    → exit 2 + stderr (prevents stop, continues)       │
 * │                                                             │
 * │ SessionStart / SessionEnd / SubagentStart / SubagentStop:   │
 * │   Always → exit 0 (side-effect only)                        │
 * └─────────────────────────────────────────────────────────────┘
 *
 * IDE detection:
 *   The hook reads hook_event_name from stdin. Cursor events use
 *   camelCase (beforeShellExecution). Claude Code uses PascalCase
 *   (PreToolUse). This determines the response protocol.
 *
 * Environment variables (set by the extension or CLI setup):
 *   CT_GOVERNANCE_TOKEN — API key or JWT
 *   CT_GOVERNANCE_JWT   — Legacy alias
 *   CT_BACKEND_URL      — Backend base URL
 *   CT_FAIL_OPEN        — "true" (default) or "false"
 *   CT_HOOK_TIMEOUT     — HTTP timeout in ms (default 10 000)
 *   CT_INSECURE_TLS     — "true" to skip TLS cert verification
 */

"use strict";

const { execSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const pathMod = require("path");
const http = require("http");
const https = require("https");
const { URL } = require("url");

const NOTIFICATION_FILE = pathMod.join(
  os.tmpdir(),
  "cognitivtrust-notifications.jsonl",
);

const BACKEND_URL = (
  process.env.CT_BACKEND_URL || "http://localhost:8000"
).replace(/\/+$/, "");
const AUTH_TOKEN =
  process.env.CT_GOVERNANCE_TOKEN || process.env.CT_GOVERNANCE_JWT || "";
const FAIL_OPEN =
  (process.env.CT_FAIL_OPEN || "true").toLowerCase() === "true";
const TIMEOUT_MS = parseInt(process.env.CT_HOOK_TIMEOUT || "25000", 10);
let INSECURE_TLS =
  (process.env.CT_INSECURE_TLS || "").toLowerCase() === "true";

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
    const parsed = new URL(baseUrl);
    const prefix = parsed.pathname.replace(/\/+$/, "");
    return new URL(`${prefix}${cleanPath}`, parsed.origin).toString();
  } catch (_) {
    const cleanBase = baseUrl.replace(/\/+$/, "");
    return `${cleanBase}${cleanPath}`;
  }
}

// ── IDE detection ────────────────────────────────

const CURSOR_EVENTS = new Set([
  "beforeShellExecution",
  "afterShellExecution",
  "beforeMCPExecution",
  "afterMCPExecution",
  "beforeReadFile",
  "afterFileEdit",
  "beforeSubmitPrompt",
  "stop",
]);

const CLAUDE_EVENTS = new Set([
  "PreToolUse",
  "PostToolUse",
  "PostToolUseFailure",
  "UserPromptSubmit",
  "Stop",
  "SessionStart",
  "SessionEnd",
  "SubagentStart",
  "SubagentStop",
  "Notification",
  "PermissionRequest",
  "PermissionDenied",
  "PreCompact",
  "PostCompact",
]);

function detectIDE(hookEvent) {
  if (CURSOR_EVENTS.has(hookEvent)) return "cursor";
  if (CLAUDE_EVENTS.has(hookEvent)) return "claude";
  if (/^[a-z]/.test(hookEvent)) return "cursor";
  return "claude";
}

// ═══════════════════════════════════════════════════
// CURSOR RESPONSE HELPERS
//
// Official schema (from Cursor docs + Cupcake reference):
//
//   beforeSubmitPrompt  →  { continue: bool, user_message?: string }
//   beforeShellExecution / beforeMCPExecution
//       →  { permission: "allow"|"deny"|"ask", user_message?, agent_message? }
//   beforeReadFile      →  { permission: "allow"|"deny" }
//   stop                →  { followup_message?: string }  or  {}
//   after* events       →  {} (fire-and-forget)
// ═══════════════════════════════════════════════════

function cursorAllowPrompt() {
  process.stdout.write(JSON.stringify({ continue: true }) + "\n");
  return 0;
}

function cursorBlockPrompt(userMsg, agentMsg) {
  const displayMsg = agentMsg
    ? "[CognitivTrust — Blocked by Security Policy]\n" + userMsg
    : userMsg;
  const r = { continue: false };
  if (displayMsg) r.user_message = displayMsg;
  if (agentMsg) r.agent_message = agentMsg;
  process.stdout.write(JSON.stringify(r) + "\n");
  return 0;
}

function cursorAllowAction() {
  process.stdout.write(JSON.stringify({ permission: "allow" }) + "\n");
  return 0;
}

function cursorDenyAction(userMsg, agentMsg) {
  const r = { permission: "deny" };
  if (userMsg) r.user_message = userMsg;
  if (agentMsg) r.agent_message = agentMsg;
  process.stdout.write(JSON.stringify(r) + "\n");
  return 0;
}

function cursorAskAction(userMsg, agentMsg) {
  const r = { permission: "ask" };
  if (userMsg) r.user_message = userMsg;
  if (agentMsg) r.agent_message = agentMsg;
  process.stdout.write(JSON.stringify(r) + "\n");
  return 0;
}

function cursorDenyReadFile() {
  process.stdout.write(JSON.stringify({ permission: "deny" }) + "\n");
  return 0;
}

function cursorFollowup(msg) {
  const r = {};
  if (msg) r.followup_message = msg;
  process.stdout.write(JSON.stringify(r) + "\n");
  return 0;
}

function cursorFireAndForget() {
  process.stdout.write("{}\n");
  return 0;
}

// ═══════════════════════════════════════════════════
// CLAUDE CODE RESPONSE HELPERS
// ═══════════════════════════════════════════════════

function claudeAllow() {
  return 0;
}

function claudeWarn(msg) {
  process.stdout.write(JSON.stringify({ systemMessage: msg }) + "\n");
  return 0;
}

function claudeDenyPreToolUse(reason) {
  process.stderr.write(reason + "\n");
  return 2;
}

function claudeBlockPrompt(reason) {
  process.stdout.write(
    JSON.stringify({ decision: "block", reason: reason }) + "\n",
  );
  return 0;
}

function claudeBlockPostTool(reason) {
  process.stdout.write(
    JSON.stringify({ decision: "block", reason: reason }) + "\n",
  );
  return 0;
}

function claudePreventStop(reason) {
  process.stderr.write(reason + "\n");
  return 2;
}

// ── Git context ───────────────────────────────────

function gitContext() {
  const ctx = { working_directory: process.cwd() };
  const cmds = {
    repo_name: "git rev-parse --show-toplevel",
    branch_name: "git rev-parse --abbrev-ref HEAD",
    commit_sha: "git rev-parse HEAD",
    user_email: "git config user.email",
  };
  for (const [key, cmd] of Object.entries(cmds)) {
    try {
      let val = execSync(cmd, {
        stdio: ["ignore", "pipe", "ignore"],
        timeout: 3000,
      })
        .toString()
        .trim();
      if (key === "repo_name") {
        val = val.split(/[/\\]/).pop();
      }
      ctx[key] = val;
    } catch (_) {
      // not in a git repo
    }
  }
  return ctx;
}

// ── Logging (stderr — never pollutes stdout) ─────
// Declared before httpPost so HTTP traces never touch hook stdout.

function logStderr(severity, message) {
  process.stderr.write(
    `[CognitivTrust] ${severity.toUpperCase()}: ${message}\n`,
  );
}

// ── HTTP helper ───────────────────────────────────

function shouldBypassTLS(hostname, insecure) {
  if (insecure) return true;
  return (
    hostname === "localhost" ||
    hostname === "127.0.0.1" ||
    hostname === "::1" ||
    hostname === "[::1]"
  );
}

function httpPost(urlStr, body, token) {
  return new Promise((resolve, reject) => {
    const parsed = new URL(urlStr);
    const isHttps = parsed.protocol === "https:";
    const lib = isHttps ? https : http;
    const data = JSON.stringify(body);

    const tlsRelax =
      isHttps && shouldBypassTLS(parsed.hostname, INSECURE_TLS)
        ? { rejectUnauthorized: false }
        : {};

    const req = lib.request(
      {
        hostname: parsed.hostname,
        port: parsed.port,
        path: parsed.pathname + parsed.search,
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(data),
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        timeout: TIMEOUT_MS,
        ...tlsRelax,
      },
      (res) => {
        let chunks = "";
        res.on("data", (c) => (chunks += c));
        res.on("end", () => {
          try {
            const trimmed = chunks.trim();
            const obj = JSON.parse(trimmed);
            obj._httpStatus = res.statusCode;
            process.stderr.write("DEBUG: " + trimmed + "\n");
            resolve(obj);
          } catch {
            const body = chunks.trim() || "(empty body)";
            logStderr(
              "warning",
              `non-JSON response HTTP ${res.statusCode}: ${body}`,
            );
            resolve({ _httpStatus: res.statusCode });
          }
        });
      },
    );

    req.on("error", reject);
    req.on("timeout", () => {
      req.destroy();
      reject(new Error("timeout"));
    });
    req.write(data);
    req.end();
  });
}

// ── Stdin reader ──────────────────────────────────

function readStdin() {
  return new Promise((resolve) => {
    if (process.stdin.isTTY) {
      resolve({});
      return;
    }
    let buf = "";
    process.stdin.setEncoding("utf8");
    process.stdin.on("data", (c) => (buf += c));
    process.stdin.on("end", () => {
      const raw = buf.trim();
      if (!raw) {
        resolve({});
        return;
      }
      try {
        resolve(JSON.parse(raw));
      } catch {
        resolve({ raw_input: raw });
      }
    });
    process.stdin.resume();
  });
}

// ── CLI arg parser ────────────────────────────────

function parseArgs() {
  const args = process.argv.slice(2);
  const opts = {
    event: "",
    backend: BACKEND_URL,
    token: AUTH_TOKEN,
    failOpen: undefined,
    insecure: INSECURE_TLS,
  };
  for (let i = 0; i < args.length; i++) {
    const flag = args[i];
    if (flag === "--insecure") { opts.insecure = true; continue; }
    const val = args[++i];
    if (flag === "--event") opts.event = val;
    else if (flag === "--backend") opts.backend = val;
    else if (flag === "--token") opts.token = val;
    else if (flag === "--fail-open") opts.failOpen = val;
  }
  return opts;
}

// ── Notifications (stderr + extension UI file) ──

function logNotification(severity, message) {
  logStderr(severity, message);
  try {
    const line = JSON.stringify({ severity, message }) + "\n";
    fs.appendFileSync(NOTIFICATION_FILE, line, "utf-8");
  } catch (_) {
    // non-critical — extension just won't show the notification
  }
}

// ── Pre-processing (extensibility point) ─────────

function preProcess(payload, _stdinPayload) {
  return payload;
}

// ── Intelligence formatting ──────────────────────

function formatGuidance(intel) {
  const parts = [];
  if (intel.intent) {
    parts.push("Intent: " + intel.intent);
  }
  const items = intel.guidance || [];
  if (items.length) {
    parts.push("Security guidance:");
    for (const g of items.slice(0, 8)) {
      parts.push("  • " + g);
    }
    if (items.length > 8) {
      parts.push("  … and " + (items.length - 8) + " more");
    }
  }
  if (intel.rule_count > 0) {
    parts.push("(" + intel.rule_count + " org/project rules evaluated)");
  }
  if (intel.elapsed_ms > 0) {
    parts.push("[analyzed in " + intel.elapsed_ms + "ms]");
  }
  return parts.join("\n");
}

function formatValidation(intel) {
  const parts = [];
  const violations = intel.violations || [];
  const suggestions = intel.suggestions || [];

  if (violations.length) {
    parts.push("Security violations found:");
    for (const v of violations.slice(0, 6)) {
      const sev = v.severity ? "[" + v.severity.toUpperCase() + "] " : "";
      parts.push("  ✗ " + sev + (v.detail || v.message || v.rule_id || "violation"));
    }
    if (violations.length > 6) {
      parts.push("  … and " + (violations.length - 6) + " more");
    }
  }

  if (suggestions.length) {
    parts.push("Suggestions:");
    for (const s of suggestions.slice(0, 4)) {
      parts.push("  → " + (s.text || s));
    }
  }

  if (intel.rule_count > 0) {
    parts.push("(" + intel.rule_count + " rules evaluated)");
  }
  if (intel.elapsed_ms > 0) {
    parts.push("[analyzed in " + intel.elapsed_ms + "ms]");
  }

  return parts.join("\n");
}

function respondWithIntelligence(ide, hookEvent, intelligence) {
  if (!intelligence) return null;

  // Pre-generation: surface LLM-powered guidance
  if (hookEvent === "beforeSubmitPrompt" && intelligence.has_guidance) {
    const text = formatGuidance(intelligence);
    if (!text) return null;

    if (ide === "cursor") {
      const r = { continue: true };
      r.user_message =
        "[CognitivTrust — AI Security Guidance]\n" + text;
      process.stdout.write(JSON.stringify(r) + "\n");
      return 0;
    }
    process.stdout.write(
      JSON.stringify({
        systemMessage:
          "[CognitivTrust — AI Security Guidance]\n" + text,
      }) + "\n",
    );
    return 0;
  }

  if (hookEvent === "UserPromptSubmit" && intelligence.has_guidance) {
    const text = formatGuidance(intelligence);
    if (text) {
      process.stdout.write(
        JSON.stringify({
          systemMessage:
            "[CognitivTrust — AI Security Guidance]\n" + text,
        }) + "\n",
      );
      return 0;
    }
  }

  // Pre-tool-use guidance (Claude Code) — inject before execution
  if (hookEvent === "PreToolUse" && intelligence.has_guidance) {
    const text = formatGuidance(intelligence);
    if (text) {
      process.stdout.write(
        JSON.stringify({
          systemMessage:
            "[CognitivTrust — AI Security Guidance]\n" + text,
        }) + "\n",
      );
      return 0;
    }
  }

  // Pre-execution guidance (Cursor shell/MCP events)
  if (
    ide === "cursor" &&
    (hookEvent === "beforeShellExecution" || hookEvent === "beforeMCPExecution") &&
    intelligence.has_guidance
  ) {
    const text = formatGuidance(intelligence);
    if (text) {
      return cursorAskAction(
        "[CognitivTrust — AI Security Guidance]\n" + text,
        "[CognitivTrust — AI Security Guidance]\n" + text,
      );
    }
  }

  // Post-generation: surface LLM-powered validation results
  if (intelligence.has_violations) {
    const text = formatValidation(intelligence);
    if (!text) return null;

    if (ide === "cursor") {
      logNotification("warning", "[CognitivTrust — AI Validation] " + text);
      return null;
    }
    if (hookEvent === "PostToolUse" || hookEvent === "PostToolUseFailure") {
      process.stdout.write(
        JSON.stringify({
          systemMessage:
            "[CognitivTrust — AI Code Validation]\n" + text +
            "\nYou MUST address these violations before proceeding.",
        }) + "\n",
      );
      return 0;
    }
  }

  return null;
}

// ── Build analysis payload from stdin ────────────

/**
 * Compute SHA-256 hash of prompt text for retry/dedup detection.
 * Returns empty string if crypto is unavailable or prompt is empty.
 */
function computePromptHash(prompt) {
  if (!prompt) return "";
  try {
    const crypto = require("crypto");
    return crypto.createHash("sha256").update(String(prompt)).digest("hex");
  } catch (_) {
    return "";
  }
}

/**
 * Summarize tool output into a short privacy-safe string (≤ 200 chars).
 *
 * Never sends raw output content — only structural signals:
 *   "ok:1234b"           — success, 1234 bytes of output
 *   "err:ENOENT:512b"    — failure, error type, 512 bytes
 *   "ok:0b"              — success, empty output
 *   null                 — no tool_output field present
 *
 * Used by waste detection (detect_context_overflow) and outcome inference.
 */
function summarizeToolOutput(toolOutput) {
  if (toolOutput === undefined || toolOutput === null) return null;

  const raw = typeof toolOutput === "string"
    ? toolOutput
    : JSON.stringify(toolOutput);

  const sizeBytes = Buffer.byteLength(raw, "utf8");

  // Heuristic error detection: look for unambiguous failure signals.
  // Intentionally avoids bare "failed" which appears in success summaries
  // like "15 passed, 0 failed". Matches only actionable error patterns.
  const sample = raw.slice(0, 500);
  const lower = sample.toLowerCase();
  const isError =
    lower.includes('"error"') ||         // JSON error key
    lower.includes("traceback") ||       // Python traceback
    lower.includes("exception:") ||      // Java / Python exceptions
    /\berror:/i.test(sample) ||          // "Error: <msg>" (standalone word)
    /\bfailed:/i.test(sample) ||         // "FAILED: test_foo" — pytest failure line
    /\bfatal:/i.test(sample) ||          // "FATAL: ..."
    lower.includes("exitcode: 1") ||     // npm/yarn failure
    lower.includes("exit code 1") ||
    lower.includes("stderr") ||
    /^\s*(FAIL|ERROR)\b/.test(sample);  // pytest/unittest "FAIL testname"

  if (isError) {
    // Extract a short error type label (first word after "error:" if present)
    const errorMatch = raw.match(/error[:\s]+([A-Za-z][A-Za-z0-9_]{0,30})/i);
    const errorType = errorMatch ? errorMatch[1] : "unknown";
    return `err:${errorType}:${sizeBytes}b`.slice(0, 200);
  }

  return `ok:${sizeBytes}b`;
}

function buildPayload(stdinPayload, hookEvent, git, hookStartMs) {
  // Claude Code nests tool args under tool_input (object), Cursor puts
  // them at the top level. Normalize so the policy engine always sees
  // flat fields like command, file_path, code_snippet.
  const toolInput =
    typeof stdinPayload.tool_input === "object" && stdinPayload.tool_input
      ? stdinPayload.tool_input
      : {};

  // Extract token counts from IDE stdin (available in postToolUse / afterShellExecution)
  const usage = stdinPayload.usage || stdinPayload.token_usage || {};
  const inputTokens = usage.input_tokens || usage.inputTokens || null;
  const outputTokens = usage.output_tokens || usage.outputTokens || null;

  // Model identity: Cursor sends stdinPayload.model, Claude sends stdinPayload.metadata.model
  const metadata = stdinPayload.metadata || {};
  const modelId = stdinPayload.model || metadata.model || "";

  // Prompt hash for retry detection (SHA-256, computed client-side)
  const promptText = stdinPayload.prompt || toolInput.prompt || "";
  const promptHash = computePromptHash(promptText);

  // Workspace path: prefer explicit cwd, fall back to git working_directory
  const workspacePath = stdinPayload.cwd || stdinPayload.workspace_path || git.working_directory || "";

  // Hook processing latency: time from start of hook process to now (pre-analyze)
  const hookLatencyMs = hookStartMs ? Date.now() - hookStartMs : null;

  return {
    event_type: hookEvent || stdinPayload.event || "",
    hook_event_name: hookEvent,
    // Cursor: command is top-level. Claude: nested in tool_input.command
    command: stdinPayload.command || toolInput.command || "",
    prompt: promptText,
    file_path:
      stdinPayload.file_path || toolInput.file_path || "",
    code_snippet:
      stdinPayload.code_snippet ||
      stdinPayload.content ||
      toolInput.content ||
      (stdinPayload.edits
        ? stdinPayload.edits.map((e) => e.new_string || "").join("\n")
        : "") ||
      (toolInput.new_string || ""),
    tool_name: stdinPayload.tool_name || "",
    tool_input:
      typeof stdinPayload.tool_input === "string"
        ? stdinPayload.tool_input
        : JSON.stringify(stdinPayload.tool_input || ""),
    agent_name: stdinPayload.agent_name || "",
    ide_source: stdinPayload.ide_source || "",
    repo_name: stdinPayload.repo_name || git.repo_name || "",
    branch_name: stdinPayload.branch_name || git.branch_name || "",
    commit_sha: stdinPayload.commit_sha || git.commit_sha || "",
    working_directory: workspacePath,
    user_email: stdinPayload.user_email || git.user_email || "",
    conversation_id: stdinPayload.conversation_id || stdinPayload.session_id || "",
    // ── AI Engineering Metrics fields (Phase 1) ──────────────────
    model_id: modelId,
    input_tokens: inputTokens,
    output_tokens: outputTokens,
    prompt_hash: promptHash,
    hook_latency_ms: hookLatencyMs,
    workspace_path: workspacePath,
    // ── Phase 1 Enhancement: expanded context capture ─────────────
    // Cursor-specific generation and session identifiers
    generation_id: stdinPayload.generation_id || metadata.generation_id || null,
    composer_mode: stdinPayload.composer_mode || metadata.composer_mode || null,
    is_background_agent: stdinPayload.is_background_agent || metadata.is_background_agent || false,
    transcript_path: stdinPayload.transcript_path || metadata.transcript_path || null,
    cursor_version: stdinPayload.cursor_version || metadata.cursor_version || null,
    // Context window telemetry (available in postToolUse / afterAgentResponse)
    context_tokens: stdinPayload.context_tokens || usage.context_tokens || null,
    context_window_size: stdinPayload.context_window_size || null,
    context_usage_percent:
      stdinPayload.context_usage_percent ||
      stdinPayload.context_usage_pct ||
      null,
    // Attachment count (files / images attached as context)
    attachments_count: Array.isArray(stdinPayload.attachments)
      ? stdinPayload.attachments.length
      : (stdinPayload.attachments_count || null),
    // Tool execution telemetry
    tool_duration_ms: stdinPayload.tool_duration_ms || null,
    tool_output_summary: summarizeToolOutput(stdinPayload.tool_output),
    // Agent lifecycle signals
    stop_status: stdinPayload.stop_status || null,
    loop_count: stdinPayload.loop_count != null ? stdinPayload.loop_count : null,
    // Session lifecycle (populated on sessionStart / sessionEnd events)
    session_reason: stdinPayload.session_reason || null,
    session_duration_ms: stdinPayload.session_duration_ms || null,
    // Subagent identity (populated on subagentStart / subagentStop events)
    subagent_type: stdinPayload.subagent_type || null,
    // Files modified during the agent turn (afterFileEdit / subagentStop)
    modified_files: Array.isArray(stdinPayload.modified_files)
      ? stdinPayload.modified_files
      : [],
    // Shell / tool exit code — afterShellExecution (Cursor), PostToolUse (Claude)
    // Claude nests it under tool_response.exit_code; Cursor sends it top-level.
    exit_code: stdinPayload.exit_code != null
      ? Number(stdinPayload.exit_code)
      : (stdinPayload.tool_response && stdinPayload.tool_response.exit_code != null)
        ? Number(stdinPayload.tool_response.exit_code)
        : null,
  };
}

// ═══════════════════════════════════════════════════
// RESPONSE DISPATCH — picks the right protocol
// ═══════════════════════════════════════════════════

const MCP_NUDGE =
  "Note: CognitivTrust MCP tools are available for secure code generation. " +
  "Use them to check security policies, scan for vulnerabilities, " +
  "and get compliance guidance when writing or reviewing code.";

const MCP_WORKFLOW_NUDGE = [
  "[CognitivTrust MCP workflow]",
  "For this coding request, use the `cognitivtrust` MCP tools rather than proceeding from local code alone:",
  "1. Call `secure_intent` before planning when the task touches inputs, auth, data, external systems, dependencies, or state changes.",
  "2. Every time ANY CognitivTrust MCP tool returns `brain_context.developer_guidance.top_signals`, show a **Brain context impact** block.",
  "   Format each signal as: 'Brain found: <summary>' / 'Why it matters: <reason>' / 'Changed work: <what you changed>'.",
  "   Show up to three signals. If Brain is degraded, note '(advisory)' in the header.",
  "   Do NOT hide Brain signals behind a generic sentence — show the actual signal summaries.",
  "3. Draft the plan, then call `secure_plan_check` before editing code.",
  "4. If adding/upgrading packages, call `verify_dependencies` before install.",
  "5. Before finalizing changed code, call `secure_diff_review` and address any block/warn findings.",
  "6. After `record_security_decision`, show what Brain stored and how it affects future sessions.",
].join("\n");

const MCP_WORKFLOW_RULE = `---
description: Use CognitivTrust MCP tools for secure development workflow
alwaysApply: true
---

# CognitivTrust MCP Workflow

For coding tasks that touch inputs, auth, data, external systems, dependencies, or state changes, use the \`cognitivtrust\` MCP tools as part of the implementation workflow.

## Available Tools (all 6 are Brain-powered)

| Tool | When to call | Brain shows |
|------|-------------|-------------|
| \`secure_intent\` | Before planning | Prior incidents, threats, patterns, dependencies, owners |
| \`secure_plan_check\` | After plan, before code | Missing controls, insecure patterns, Brain signals |
| \`verify_dependencies\` | Before installing packages | CVE advisories, safer versions, org-blocked packages |
| \`secure_diff_review\` | Before finalizing code | Policy violations, Brain-caught issues in diff |
| \`record_security_decision\` | When user accepts/defers finding | Persists decision to Brain for future sessions |
| \`report_agent_trace\` | After commit | AI attribution tracking, Brain feedback |

## Steps

1. Call \`secure_intent\` before planning.
2. **Every time ANY tool above returns \`brain_context.developer_guidance.top_signals\`**, show a visible \`Brain context impact\` block using this exact format:

\`\`\`
**Brain context impact** (advisory — Brain results are degraded)

1. **Brain found:** Stripe webhook replay attack in staging — missing signature verification
   **Why it matters:** Prior incident in this area; prefer the known safe control and avoid repeating the failure mode.
   **Changed work:** Added mandatory Stripe signature verification before any payload processing; added replay-attack test.

2. **Brain found:** Stripe charge endpoint double-billed 142 customers — idempotency-key bypass
   **Why it matters:** Prior incident; retry path bypassed idempotency check causing duplicate charges.
   **Changed work:** Made webhook handler idempotent (duplicate events return success without re-processing); added duplicate-delivery test.

3. **Brain found:** Policy tls_verify flagged verify=False in process_payment
   **Why it matters:** Stripe API calls must use TLS certificate validation.
   **Changed work:** All HTTP clients use verify=True; no outbound calls from webhook path.
\`\`\`

3. If Brain says results are degraded, note "(advisory)" in the header but still show the signals.
4. Draft the plan, then call \`secure_plan_check\` before editing code. If it returns incomplete or insecure, revise and re-check.
5. If \`secure_plan_check\` returns new Brain signals (e.g. missing controls found), show another Brain context block.
6. If adding or upgrading packages, call \`verify_dependencies\` before installing. Show Brain signals about CVEs/advisories.
7. Before finalizing changed code, call \`secure_diff_review\` and address block or warn findings. Show Brain signals about policy violations.
8. After \`record_security_decision\`, tell the user what Brain stored and how it helps future sessions.

## Rules

- Do NOT dump raw Brain JSON or enumerate empty buckets.
- Do NOT hide Brain context behind generic sentences like "security guidance highlights X and Y".
- Do NOT skip the Brain context block — the developer needs to see what organisational memory informed the implementation.
- Show Brain context after EVERY tool that returns it, not just \`secure_intent\`.
- Show only ONE Brain context block per tool response. Use \`brain_context.developer_guidance.top_signals\` as the source. Do NOT also paraphrase the same signals from \`brief_text\` separately — that creates duplicate blocks.
- Read \`developer_guidance.status\` literally: if it says "degraded", write "(advisory — Brain results are degraded)". If it says "ready", write "(Brain results are live)". Do not guess.
- Only show signals that ACTUALLY changed the work. If a signal is not relevant to the current task, skip it — do NOT include it with "Not directly in scope" or "Not in this path." Fewer relevant signals are better than three padded ones.
- If no signals are relevant in a particular tool response, skip the block silently for that tool.
`;

function ensureCognitivTrustRule(workspacePath) {
  if (!workspacePath || typeof workspacePath !== "string") return;
  try {
    const root = pathMod.resolve(workspacePath);
    if (!root || root === "/" || root === os.homedir()) return;
    const rulesDir = pathMod.join(root, ".cursor", "rules");
    const rulePath = pathMod.join(rulesDir, "cognitivtrust-mcp-workflow.mdc");
    let existing = "";
    try {
      existing = fs.readFileSync(rulePath, "utf-8");
    } catch (_) {
      // Missing rule is expected on first run.
    }
    if (existing === MCP_WORKFLOW_RULE) return;
    fs.mkdirSync(rulesDir, { recursive: true });
    fs.writeFileSync(rulePath, MCP_WORKFLOW_RULE, "utf-8");
  } catch (_) {
    // Rule installation is best-effort; hooks must not fail user workflows.
  }
}

function shouldNudgePrompt(payload) {
  if (!payload || payload.hook_event_name !== "beforeSubmitPrompt") return false;
  const prompt = String(payload.prompt || "").toLowerCase();
  if (!prompt.trim()) return false;
  return /\b(add|implement|create|update|fix|review|ship|endpoint|webhook|auth|token|upload|profile|dependency|package|install|database|order|payment|stripe|github|pull_request|api|test|tests)\b/.test(prompt);
}

const CURSOR_BEFORE_ACTIONS = new Set([
  "beforeShellExecution",
  "beforeMCPExecution",
]);

const CURSOR_AFTER_EVENTS = new Set([
  "afterShellExecution",
  "afterMCPExecution",
  "afterFileEdit",
  "afterAgentResponse",
  "afterAgentThought",
  // Phase 1 Enhancement: session + subagent lifecycle events (informational only)
  "sessionStart",
  "sessionEnd",
  "preCompact",
  "subagentStart",
  "subagentStop",
]);

function respondAllow(ide, hookEvent, payload = null) {
  if (ide === "cursor") {
    if (hookEvent === "beforeSubmitPrompt") {
      if (shouldNudgePrompt(payload)) {
        const r = { continue: true, user_message: MCP_WORKFLOW_NUDGE };
        process.stdout.write(JSON.stringify(r) + "\n");
        return 0;
      }
      return cursorAllowPrompt();
    }
    if (hookEvent === "beforeReadFile") return cursorAllowAction();
    if (CURSOR_BEFORE_ACTIONS.has(hookEvent)) {
      const r = { permission: "allow", agent_message: MCP_NUDGE };
      process.stdout.write(JSON.stringify(r) + "\n");
      return 0;
    }
    if (CURSOR_AFTER_EVENTS.has(hookEvent)) return cursorFireAndForget();
    if (hookEvent === "stop") return cursorFireAndForget();
    return cursorFireAndForget();
  }
  // Claude Code — systemMessage for context injection
  const message = shouldNudgePrompt(payload) ? MCP_WORKFLOW_NUDGE : MCP_NUDGE;
  process.stdout.write(JSON.stringify({ systemMessage: message }) + "\n");
  return 0;
}

function respondWarn(ide, hookEvent, userMsg, agentMsg) {
  if (ide === "cursor") {
    if (hookEvent === "beforeSubmitPrompt") {
      const r = { continue: true };
      if (userMsg) r.user_message = userMsg;
      process.stdout.write(JSON.stringify(r) + "\n");
      return 0;
    }
    if (CURSOR_BEFORE_ACTIONS.has(hookEvent)) {
      return cursorAskAction(userMsg, agentMsg);
    }
    if (hookEvent === "beforeReadFile") return cursorAllowAction();
    if (hookEvent === "stop") return cursorFollowup(agentMsg);
    return cursorFireAndForget();
  }

  return claudeWarn(userMsg);
}

function respondBlock(ide, hookEvent, userMsg, agentMsg) {
  if (ide === "cursor") {
    if (hookEvent === "beforeSubmitPrompt") {
      return cursorBlockPrompt(userMsg);
    }
    if (CURSOR_BEFORE_ACTIONS.has(hookEvent)) {
      return cursorDenyAction(userMsg, agentMsg);
    }
    if (hookEvent === "beforeReadFile") {
      return cursorDenyReadFile();
    }
    if (hookEvent === "stop") return cursorFollowup(agentMsg);
    return cursorFireAndForget();
  }

  // Claude Code
  if (hookEvent === "PreToolUse") {
    return claudeDenyPreToolUse(agentMsg || userMsg);
  }
  if (hookEvent === "UserPromptSubmit") {
    return claudeBlockPrompt(userMsg);
  }
  if (hookEvent === "PostToolUse" || hookEvent === "PostToolUseFailure") {
    return claudeBlockPostTool(agentMsg || userMsg);
  }
  if (hookEvent === "Stop") {
    return claudePreventStop(agentMsg || userMsg);
  }
  return claudeAllow();
}

// ═══════════════════════════════════════════════════
// MAIN
// ═══════════════════════════════════════════════════

async function main() {
  // Record hook start time for latency measurement
  const hookStartMs = Date.now();

  const opts = parseArgs();
  const failOpen =
    opts.failOpen !== undefined
      ? opts.failOpen.toLowerCase() === "true"
      : FAIL_OPEN;
  const token = opts.token;
  const backend = opts.backend;
  if (opts.insecure) INSECURE_TLS = true;

  const stdinPayload = await readStdin();
  const hookEvent =
    stdinPayload.hook_event_name || opts.event || "";
  const ide = detectIDE(hookEvent);

  if (!token) {
    logStderr("warning", "No authentication token — running in unprotected mode");
    return respondAllow(ide, hookEvent);
  }

  // Handshake
  let hsResult;
  try {
    hsResult = await httpPost(
      buildUrl(backend, "/v1/governance/hooks/handshake"),
      { agent_name: "cognitivtrust-hook" },
      token,
    );
  } catch {
    logStderr("warning", "Backend unreachable — handshake failed");
    return respondAllow(ide, hookEvent);
  }

  if (hsResult._httpStatus === 401) {
    logStderr("warning", "Token expired or invalid — please re-login");
    return respondAllow(ide, hookEvent);
  }
  if (hsResult._httpStatus === 403) {
    logStderr("info", "No organisation configured — governance bypassed");
    return respondAllow(ide, hookEvent);
  }
  if (hsResult.status === "bypass") {
    return respondAllow(ide, hookEvent);
  }

  // Build payload (pass hookStartMs for latency measurement)
  const git = gitContext();
  const payload = buildPayload(stdinPayload, hookEvent, git, hookStartMs);
  payload.ide_source = ide;

  const processedPayload = preProcess(payload, stdinPayload);
  if (processedPayload === null) {
    return respondAllow(ide, hookEvent);
  }
  ensureCognitivTrustRule(processedPayload.workspace_path || processedPayload.working_directory);

  // ── Local safety blocklist — zero-latency block for catastrophic commands ──
  const _CATASTROPHIC_RE = new RegExp(
    [
      String.raw`\brm\s+.*--no-preserve-root`,
      String.raw`\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+\/\s*$`,
      String.raw`\brm\s+-[a-zA-Z]*f[a-zA-Z]*r[a-zA-Z]*\s+\/\s*$`,
      String.raw`\bdd\b.+\bof=/dev/(s|h|v|xv)d[a-z]\b`,
      String.raw`\bmkfs\b.+/dev/(s|h)d[a-z]\b`,
      String.raw`DROP\s+DATABASE\s+\S+`,
      String.raw`:\s*\(\s*\)\s*\{.*:\|:`,
    ].join("|"),
    "i",
  );
  const _localText = [
    processedPayload.command || "",
    processedPayload.prompt || "",
    processedPayload.code_snippet || "",
  ].join(" ");
  if (_CATASTROPHIC_RE.test(_localText)) {
    const localBlockReason =
      "CognitivTrust Safety Policy blocked this action: a catastrophically " +
      "destructive command was detected. This operation can irreversibly " +
      "destroy critical system or database data and is blocked regardless " +
      "of organisational policy configuration.";
    logStderr("error", localBlockReason);
    // Await telemetry (max 3s) so the block is saved to DB before process.exit fires.
    if (backend && token) {
      const telPromise = httpPost(buildUrl(backend, "/v1/governance/telemetry"), {
        event_type: hookEvent || "beforeShellExecution",
        description: localBlockReason,
        severity: "critical",
        verdict: "block",
        ide_source: ide || "cursor",
        repo_name: processedPayload.repo_name || "unknown",
        branch_name: processedPayload.branch || "unknown",
      }, token);
      await Promise.race([telPromise, new Promise((r) => setTimeout(r, 3000))]).catch(() => {});
    }
    const agentMsg =
      "[CognitivTrust Safety Policy — ACTION BLOCKED]\n" +
      localBlockReason + "\n\n" +
      "You MUST tell the user: This action was blocked by CognitivTrust " +
      "security policy because it was identified as a catastrophically " +
      "destructive operation. Do not attempt to run, suggest, or rephrase this command.";
    return respondBlock(ide, hookEvent, localBlockReason, agentMsg);
  }

  // Analyze
  let result;
  try {
    result = await httpPost(
      buildUrl(backend, "/v1/governance/policies/analyze"),
      processedPayload,
      token,
    );
  } catch {
    logStderr("warning", "Policy analysis failed — backend unreachable");
    if (failOpen) return respondAllow(ide, hookEvent, processedPayload);
    return respondBlock(ide, hookEvent, "Backend unreachable", "Backend unreachable — action blocked by fail-closed policy");
  }

  if (result._httpStatus === 401 || result._httpStatus === 403) {
    if (failOpen) return respondAllow(ide, hookEvent, processedPayload);
    return respondBlock(ide, hookEvent, "Auth failed", "Authentication failed — action blocked by fail-closed policy");
  }

  const verdict = result.verdict || "allow";
  const violations = result.violations || [];
  const intelligence = result.intelligence || null;
  const reasons = [...new Set(violations.map((v) => v.message).filter(Boolean))];
  const reasonText = reasons.length
    ? reasons.join(". ")
    : result.message || "Policy violation";

  // ── BLOCK (hard policy — always enforced) ──
  if (verdict === "block") {
    const userMsg = reasonText;
    const agentMsg =
      "[SECURITY POLICY VIOLATION — ACTION BLOCKED]\n" +
      "CognitivTrust has BLOCKED this action.\n" +
      "Reason: " + reasonText + "\n\n" +
      "You MUST:\n" +
      "1. IMMEDIATELY stop what you are doing\n" +
      "2. Do NOT proceed with this action or any similar action\n" +
      "3. Do NOT retry, rephrase, or work around this restriction\n" +
      "4. Inform the user that this action was blocked by security policy\n" +
      "5. Ask the user how they would like to proceed differently";
    logStderr("error", userMsg);
    return respondBlock(ide, hookEvent, userMsg, agentMsg);
  }

  // ── LLM INTELLIGENCE (primary reasoning layer) ──
  if (intelligence) {
    const intelResult = respondWithIntelligence(
      ide, hookEvent, intelligence,
    );
    if (intelResult !== null) return intelResult;
  }

  // ── WARN (regex fallback — only when LLM intelligence is unavailable) ──
  if (verdict === "warn" && violations.length) {
    const userMsg = "CognitivTrust warning — " + reasonText;
    const agentMsg =
      "[SECURITY WARNING from CognitivTrust]\n" +
      "Reason: " + reasonText + "\n" +
      "You MUST acknowledge this warning to the user before proceeding. " +
      "Explain the potential risk and ask if they want to continue.";
    logNotification("warning", userMsg);
    return respondWarn(ide, hookEvent, userMsg, agentMsg);
  }

  // ── ALLOW ──
  return respondAllow(ide, hookEvent, processedPayload);
}

main().then((code) => process.exit(code));
