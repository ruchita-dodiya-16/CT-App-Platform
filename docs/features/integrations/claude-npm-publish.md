---
title: Claude Code CLI — Publishing to npm
tags: [npm, publish, distribution, npx, claude-code, cursor, release, vsce]
---

# Publishing the CognitivTrust CLI to npm

End users install the **setup CLI** (not the VS Code extension) with:

```bash
npx cognitivtrust-claude \
  --backend  https://api.your-org.com \
  --mcp      https://mcp.your-org.com \
  --frontend https://app.your-org.com
```

All three URLs are configurable as flags or `COGNITIVTRUST_{BACKEND,MCP,FRONTEND}`
env vars, and the CLI also exposes `--uninstall` to cleanly remove the
CognitivTrust entries from `~/.claude.json` / `~/.claude/settings.json`.

The npm package is maintained in **`claude-cli/`** at the repo root. It shares
source with `extension/` via a `prepack` script — you edit hooks and setup in
`extension/` only; publishing copies them into the tarball.

---

## Why `claude-cli/` is separate from `extension/`

| Package | Directory   | Tool        | Purpose |
| ------- | ----------- | ----------- | ------- |
| VSIX    | `extension/` | `@vscode/vsce package` | Cursor / VS Code extension |
| npm     | `claude-cli/` | `npm publish`         | `cognitivtrust-claude` CLI |

`vsce` does **not** allow a `files` array in `package.json` together with
`.vscodeignore`. Putting npm-only `files` / `bin` on the extension package broke
packaging. Splitting the CLI keeps **one source of truth** (`extension/bin`,
`extension/sidecar`, `extension/src/ide_config.js`, `extension/src/hook_registry.js`)
and two clean publish paths.

---

## What gets published

At `npm pack` / `npm publish`, `claude-cli/scripts/prepack.js` copies:

| Into tarball     | From `extension/`        |
| ---------------- | ------------------------ |
| `bin/setup-claude.js` | `bin/setup-claude.js` |
| `sidecar/hook.js`     | `sidecar/hook.js`     |
| `src/ide_config.js`   | `src/ide_config.js`   |
| `src/hook_registry.js`| `src/hook_registry.js`|

Plus `package.json`, `README.md`, `LICENSE` from `claude-cli/`.

!!! danger "Edit `extension/`, never `claude-cli/bin|src|sidecar/`"
    The four files above are **overwritten on every `npm pack`** by
    `claude-cli/scripts/prepack.js`, which copies them from `extension/`.
    If you edit `claude-cli/bin/setup-claude.js` (or any file mirrored from
    `extension/`), your change will be silently discarded the next time
    someone runs `npm run pack` or `npm publish`. **Always edit the
    `extension/…` copy.** The only files you should touch directly in
    `claude-cli/` are `package.json`, `README.md`, `LICENSE`, and
    `scripts/prepack.js` itself.

**Engines:** `package.json` declares **`"node": ">=24.0.0"`** — align CI and docs with Node 24.

Typical dry-run: **~7 files**, **~13–15 kB** compressed (sizes vary slightly with content).

---

## One-time npm setup

1. Create an npm account / org (e.g. `cognitivtrust`).
2. Enable **2FA** (authorization + publishing).
3. `npm login` and verify with `npm whoami`.

---

## Verify before publish

Always from **`claude-cli/`**:

```bash
cd claude-cli

# Syncs from ../extension then lists tarball contents
npm run pack:dry
```

Confirm **only** runtime files appear (no `tests/`, no `extension.js`, no `.vscode`).

---

## Publish

```bash
cd claude-cli
npm publish
```

`prepack` runs automatically before the tarball is created.  The
`"publishConfig": { "access": "public" }` entry in `package.json` makes
scoped packages public without needing the `--access public` flag each time.

---

## Local testing (before `npm publish`)

Always exercise the tarball **exactly** the way an end user will before it goes
to the registry or to a POC user. The same `prepack` that runs on
`npm publish` runs here, so the file is byte-identical to what will land on
npm — `npm run pack` is the single source of truth for "what will users get?"

### Step 1 — Build the real tarball

```bash
cd claude-cli

# Writes ./cognitivtrust-claude-<version>.tgz (NOT a dry run)
npm run pack

# Or wipe old builds first so ls shows a single file
npm run pack:clean && npm run pack
```

!!! warning "`pack:dry` vs `pack`"
    `npm run pack:dry` (`npm pack --dry-run`) only **prints** what would be
    packed — it does **not** write a file. Use `npm run pack` (no suffix) to
    produce `cognitivtrust-claude-<version>.tgz` on disk.

### Step 2 — Inspect the contents

```bash
# Should be exactly 7 files:
# LICENSE, README.md, package.json,
# bin/setup-claude.js, sidecar/hook.js,
# src/ide_config.js, src/hook_registry.js
tar -tzf cognitivtrust-claude-*.tgz | sort
```

If anything else leaks in (e.g. `tests/`, `.vscode/`, `extension.js`), fix the
`files` array in `claude-cli/package.json` before shipping.

### Step 3 — Smoke-install in an isolated folder

Never test a CLI by installing it into the repo that produced it — Node's
module resolver will happily pick up ancestor `node_modules`, masking real
packaging bugs. Use a scratch folder:

```bash
TARBALL="$(pwd)/cognitivtrust-claude-1.2.0.tgz"     # adjust version as needed

mkdir -p /tmp/ct-smoke && cd /tmp/ct-smoke
rm -rf node_modules package.json package-lock.json

npm init -y >/dev/null
npm install "$TARBALL"

# Help should list --backend / --mcp / --frontend with visible defaults
./node_modules/.bin/cognitivtrust-claude --help
```

You should see:

```text
Options:
  --backend  <url>   Backend API URL  (default: https://dev-api.cognitivtrust.com)
  --mcp      <url>   MCP server URL   (default: https://dev-mcp.cognitivtrust.com)
  --frontend <url>   Frontend web URL (default: https://dev-app.cognitivtrust.com)
  --insecure         Skip TLS certificate verification (for IP addresses or
                     self-signed certificates)
```

### Step 4 — End-to-end test against your local platform

Run the full OAuth → config-write flow pointing at `https://localhost/...`
(the nginx proxy from `docker-compose.dev.yml`). The CLI disables TLS
verification for localhost, so self-signed certs are fine.

```bash
./node_modules/.bin/cognitivtrust-claude \
  --backend  https://localhost/api \
  --mcp      https://localhost/mcp \
  --frontend https://localhost/app
```

### Step 5 — Verify the files that were written

```bash
# MCP server entry — url should match whatever you passed to --mcp + "/mcp"
python3 -c 'import json; d=json.load(open("'"$HOME"'/.claude.json")); \
            print(json.dumps(d.get("mcpServers", {}).get("cognitivtrust", {}), indent=2))'

# Hooks — every enabled event should list a single cognitivtrust hook.js entry
python3 -c 'import json; d=json.load(open("'"$HOME"'/.claude/settings.json")); \
            print(list(d.get("hooks", {}).keys()))'

# Hook script should exist where the command points
grep -oE 'node "[^"]+hook.js"' ~/.claude/settings.json | head -1
```

### Step 6 — Protocol smoke test (optional but recommended)

If you have the platform repo checked out, run the hook-protocol harness
against the freshly-installed CLI to confirm allow / warn / block all behave
correctly end-to-end:

```bash
cd /Users/mranghadiya/Documents/platform/extension/tests/hook-protocol
node run-scenarios.js --backend real
```

### Step 7 — Clean up between runs

The installer is idempotent, but when you're iterating on hook logic you
want a known-empty state each time:

```bash
# Remove just the CognitivTrust entries (leaves your other MCP servers alone)
node -e "
const fs = require('fs'); const os = require('os');
for (const p of [os.homedir()+'/.claude.json', os.homedir()+'/.claude/settings.json']) {
  if (!fs.existsSync(p)) continue;
  const d = JSON.parse(fs.readFileSync(p, 'utf-8'));
  if (d.mcpServers) delete d.mcpServers.cognitivtrust;
  if (d.hooks) for (const ev of Object.keys(d.hooks)) {
    d.hooks[ev] = (d.hooks[ev]||[]).filter(g => !JSON.stringify(g).includes('hook.js'));
    if (d.hooks[ev].length === 0) delete d.hooks[ev];
  }
  fs.writeFileSync(p, JSON.stringify(d, null, 2));
}
console.log('Removed CognitivTrust entries.');
"

# And wipe the smoke-test scratch dir
rm -rf /tmp/ct-smoke
```

---

## POC distribution (same tarball, different delivery)

Once local testing passes, the **same** `cognitivtrust-claude-<version>.tgz` is what
you hand to early-access users — no separate build. Three delivery options:

=== "From a local file"

    ```bash
    # One-shot run without installing
    npx ./cognitivtrust-claude-1.2.0.tgz \
        --backend  https://api.your-org.com \
        --mcp      https://mcp.your-org.com \
        --frontend https://app.your-org.com

    # Or install globally
    npm install -g ./cognitivtrust-claude-1.2.0.tgz
    cognitivtrust-claude \
      --backend  https://api.your-org.com \
      --mcp      https://mcp.your-org.com \
      --frontend https://app.your-org.com
    ```

=== "From a URL"

    ```bash
    # e.g. GitHub Release asset or internal CDN
    npx https://downloads.your-org.com/cognitivtrust-claude-1.2.0.tgz \
        --backend  https://api.your-org.com \
        --mcp      https://mcp.your-org.com \
        --frontend https://app.your-org.com
    ```

=== "From a git ref (no tarball needed)"

    ```bash
    # Points npx/npm at claude-cli/ in a tag or branch
    npx github:CognitivTrust/platform#cli-v1.0.2 \
        --backend  https://api.your-org.com \
        --mcp      https://mcp.your-org.com \
        --frontend https://app.your-org.com
    ```

Once the package lands on the public npm registry, the same users can drop
the tarball path and switch to the published command:

```bash
npx cognitivtrust-claude \
  --backend  https://api.your-org.com \
  --mcp      https://mcp.your-org.com \
  --frontend https://app.your-org.com
```

### First-time checklist

- [ ] `npm run pack` produces a `.tgz` (not just a dry-run listing)
- [ ] `tar -tzf cognitivtrust-claude-*.tgz` shows only the 7 expected files
- [ ] Smoke install in `/tmp/ct-smoke/` succeeds and `--help` shows all three flags
- [ ] End-to-end run against `https://localhost/...` writes `~/.claude.json` + `~/.claude/settings.json`
- [ ] Version bumped in `claude-cli/package.json` if re-publishing
- [ ] `repository.directory` in that `package.json` is `"claude-cli"` (matches GitHub tree)

---

## Releasing a new version

```bash
cd claude-cli
npm version patch   # or minor / major
git add package.json package-lock.json  # if lockfile exists
git commit -m "chore(cli): bump cognitivtrust-claude to x.y.z"
npm publish
git push && git push --tags
```

---

## CI example (GitHub Actions)

```yaml
name: Publish CLI to npm

on:
  push:
    tags:
      - "cli-v*"

jobs:
  publish:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: claude-cli

    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-node@v4
        with:
          node-version: "24"
          registry-url: "https://registry.npmjs.org"

      - run: npm install  # installs devDeps if any; prepack uses node only

      - run: npm run pack:dry

      - run: npm publish   # access:public set in publishConfig
        env:
          NODE_AUTH_TOKEN: ${{ secrets.NPM_TOKEN }}
```

Use an **automation** npm token in `NPM_TOKEN`.

---

## npm org membership (required)

To publish under `@cognitivtrust` you must be a member of that npm org
with at least **Member** role:

1. Accept the invite at [npmjs.com/org/cognitivtrust](https://www.npmjs.com/org/cognitivtrust)
   (or ask an Owner to add you).
2. `npm login` — confirm `npm whoami` returns your username.
3. `npm publish` — npm will use the scope in `package.json` `name` to route
   to the org automatically.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
| ------- | ------------ | --- |
| `403` / `401` on publish | Not logged in | `npm login` |
| Wrong files in tarball | Running `npm pack` from `extension/` | Use **`cd claude-cli`** |
| Stale hook in tarball | Forgot prepack | `npm run sync` or rely on `prepack` (runs on pack) |
| `vsce package` errors about `files` + `.vscodeignore` | Editing wrong package | Extension has **no** npm `files` array; CLI is in `claude-cli/` |
| `pack:dry` "succeeds" but no `.tgz` on disk | `--dry-run` never writes a file | Use `npm run pack` (no dry-run) |
| `zsh: no matches found: cognitivtrust-claude-*.tgz` | Zsh globbing with no matches | `setopt null_glob` or just use `npm run pack:clean` |

---

## End-user prerequisites

| Requirement | Notes |
| ----------- | ----- |
| **Node.js ≥ 24** | Required by published `engines` (install from [nodejs.org](https://nodejs.org/)). |
| **Claude Code** | For Claude-targeted setup; Cursor users use the extension + hooks path documented elsewhere. |

---

## See Also

- [Claude Code — Installation](claude-install.md)
- [Hook protocol testing — Claude & Cursor](../ide-integration/hook-protocol-testing.md)
- [Cursor integration](cursor.md)
