#!/usr/bin/env node
/**
 * prepack.js — mirror shared source files from ../extension into claude-cli/
 *
 * The CognitivTrust CLI shares its CLI entry, IDE config writer, and hook
 * sidecar with the VS Code / Cursor extension.  We keep a single source of
 * truth inside `extension/` and copy those files into this npm package at
 * publish time so that:
 *
 *   - Developers only edit one copy (inside `extension/`)
 *   - The published npm tarball is fully self-contained (no "../extension"
 *     paths on end-user machines)
 *   - `vsce package` (extension/) and `npm publish` (claude-cli/) never collide
 *
 * Runs automatically via `prepack` (triggered by `npm pack` and `npm publish`).
 * You can also run it manually:  `node scripts/prepack.js`
 */

"use strict";

const fs = require("fs");
const path = require("path");

const CLI_ROOT = path.resolve(__dirname, "..");
const EXT_ROOT = path.resolve(CLI_ROOT, "..", "extension");

// Files to copy from extension/ → claude-cli/  (source relative → dest relative)
const FILE_MAP = [
  ["bin/setup-claude.js", "bin/setup-claude.js"],
  ["src/ide_config.js", "src/ide_config.js"],
  ["src/hook_registry.js", "src/hook_registry.js"],
  ["sidecar/hook.js", "sidecar/hook.js"],
];

function copyOne(relSrc, relDest) {
  const src = path.join(EXT_ROOT, relSrc);
  const dest = path.join(CLI_ROOT, relDest);
  if (!fs.existsSync(src)) {
    throw new Error(`[cli:prepack] Source file missing: ${src}`);
  }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  fs.copyFileSync(src, dest);
  // Preserve executable bit for bin scripts
  if (relDest.startsWith("bin/")) {
    try {
      fs.chmodSync(dest, 0o755);
    } catch (_) {
      // non-fatal on Windows
    }
  }
  return { src, dest, bytes: fs.statSync(dest).size };
}

function main() {
  console.log("[cli:prepack] Syncing files from extension/ → claude-cli/");
  const results = [];
  for (const [s, d] of FILE_MAP) {
    results.push(copyOne(s, d));
  }
  for (const r of results) {
    console.log(`[cli:prepack]   copied ${path.relative(CLI_ROOT, r.dest)}  (${r.bytes}B)`);
  }
  console.log("[cli:prepack] Done.");
}

main();
