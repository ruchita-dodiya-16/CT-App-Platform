#!/usr/bin/env node
/**
 * CognitivTrust Hook Protocol — combined runner.
 *
 * Runs the Cursor mock track first, then re-runs the Claude mock track as a
 * regression, then prints a combined PASS/PARTIAL/FAIL summary.
 *
 * Usage:
 *   node run-all.js
 */

"use strict";

const { spawnSync } = require("child_process");
const path = require("path");

function run(label, script) {
  console.log("\n>>> " + label + " — " + script);
  const r = spawnSync(process.execPath, [path.join(__dirname, script)], {
    stdio: "inherit",
    env: { ...process.env },
  });
  return r.status === 0;
}

function colorize(s, code) {
  if (!process.stdout.isTTY) return s;
  return `\x1b[${code}m${s}\x1b[0m`;
}
const GREEN = (s) => colorize(s, "32");
const RED = (s) => colorize(s, "31");
const YELLOW = (s) => colorize(s, "33");
const BOLD = (s) => colorize(s, "1");

const cursorPass = run("Cursor mock track", "run-cursor-scenarios.js");
const claudePass = run("Claude regression track", "run-scenarios.js");

console.log(BOLD("\n════════ COMBINED SUMMARY ════════"));
console.log("  Cursor mock:       " + (cursorPass ? GREEN("PASS") : RED("FAIL")));
console.log("  Claude regression: " + (claudePass ? GREEN("PASS") : RED("FAIL")));
const overall = cursorPass && claudePass ? "PASS" : (cursorPass || claudePass) ? "PARTIAL" : "FAIL";
console.log("  Overall:           " + (overall === "PASS" ? GREEN(overall) : overall === "PARTIAL" ? YELLOW(overall) : RED(overall)));
console.log();

process.exit(cursorPass && claudePass ? 0 : 1);
