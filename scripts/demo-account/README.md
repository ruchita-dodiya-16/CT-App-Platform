# Demo Account Provisioning

One-command setup for sales / success demos. After a successful run, the invited user can log in, see a pre-populated GitHub org, governance policies, and (optionally) Slack — then create a project and run analysis.

## Quick start

```bash
cp scripts/demo-account/config.example.env scripts/demo-account/.env
# Edit .env with your credentials

chmod +x scripts/setup-demo-account.sh
./scripts/setup-demo-account.sh --email presenter@customer.com
```

Preview without API calls:

```bash
./scripts/setup-demo-account.sh --email presenter@customer.com --dry-run
```

Resume after a partial run (e.g. GitHub org created manually):

```bash
./scripts/setup-demo-account.sh --email presenter@customer.com --resume
```

## What the script does

| Step | Action | Idempotent |
|------|--------|------------|
| 1 | Platform admin auth | Reuses JWT from env |
| 2 | Create platform user (if needed) + onboard org with user as **owner** | Skips on 409 / existing state |
| 3 | GitHub: verify org, invite user as **admin**, fork demo repos from source org | Skips existing forks |
| 4 | Governance: create policies from template + apply enforcement config (blocklist, default mode) | Matches policies by name |
| 5 | Slack: connect via bot token, resolve/join notification channel, optional welcome message **or** print OAuth/manifest instructions | Skips if already connected |

State is stored per email under `~/.cognitivtrust/demo-provision/<sha256>.json`.

## Required environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `PLATFORM_API_URL` | Yes | Public API base, e.g. `https://demo.example.com/api` |
| `PLATFORM_ADMIN_JWT` | One of | Pre-minted CT admin bearer token |
| `PLATFORM_ADMIN_EMAIL` | One of | CT admin login email |
| `PLATFORM_ADMIN_PASSWORD` | With email | CT admin password |
| `GITHUB_TOKEN` | For GitHub steps | PAT with `admin:org`, `repo`, `read:org` |
| `GITHUB_SOURCE_ORG` | No | Source org to fork from (default: `cognitivtrust`) |
| `GITHUB_DEMO_REPOS` | No | Comma-separated repo names to fork |
| `GITHUB_APP_SLUG` | No | For install URL in summary (default: `cognitivtrust`) |
| `GITHUB_INSTALLATION_ID` | No | After manual app install, auto-link via platform API |
| `SLACK_BOT_TOKEN` | No | `xoxb-…` from demo workspace app (see manifest template below) |
| `SLACK_NOTIFICATION_CHANNEL_NAME` | No | Public channel name (default: `cognitivtrust-demo`); auto-joined via platform API |
| `SLACK_NOTIFICATION_CHANNEL` | No | Channel ID (`C…`) instead of name |
| `SLACK_SEND_WELCOME` | No | `true` (default) — post a test notification after connect |
| `DEMO_GENERATE_PASSWORD` | No | `true` (default) — random password for new users |
| `DEMO_USER_PASSWORD` | No | Fixed password instead of random |
| `FRONTEND_URL` | No | Shown in summary (default derived from API URL) |

See [`config.example.env`](config.example.env) for a full template.

## Config files (templates)

| File | Purpose |
|------|---------|
| `templates/policies.json` | Governance **Policies** (regex rules; `enforce` / `monitor` modes) |
| `templates/governance-config.json` | **Enforcement** baseline: `default_mode`, `blocked_commands`, verification thresholds |
| `templates/slack-app-manifest.json` | CognitivTrust Slack app manifest — create the demo workspace app at [api.slack.com/apps](https://api.slack.com/apps) → **From an app manifest** |

Override paths by editing `provision.py` flags or extending the shell wrapper.

## Exit codes

| Code | Meaning |
|------|---------|
| `0` | Full success |
| `1` | Hard failure (see stderr + state file) |
| `2` | Platform/governance OK; manual steps remain (GitHub org, Slack OAuth, etc.) |

## Manual steps (cannot be fully automated)

### 1. Create GitHub organization

**Rationale:** GitHub does not expose a public REST API to create organizations for standard accounts. Enterprise admin APIs exist only on GitHub Enterprise Server.

**Action:** The script prints the exact org name (`demo-<username>`) and URL. After creation, re-run with `--resume`.

### 2. Install CognitivTrust GitHub App on the demo org

**Rationale:** App installation requires org-owner consent in the browser (OAuth-style consent).

**Action:** Open the install URL from the summary, select the demo org and repos. Optionally set `GITHUB_INSTALLATION_ID` and re-run to link via API.

### 3. Slack workspace (without bot token)

**Rationale:** Slack app installation requires workspace admin consent unless you provide a pre-issued `xoxb-` bot token.

**Action for full automation:**

1. Create `#cognitivtrust-demo` (or another public channel) in your demo Slack workspace.
2. At [api.slack.com/apps](https://api.slack.com/apps), **Create New App → From an app manifest** and paste `templates/slack-app-manifest.json`.
3. Install the app to the demo workspace and copy the **Bot User OAuth Token**.
4. Set `SLACK_BOT_TOKEN` and optionally `SLACK_NOTIFICATION_CHANNEL_NAME` in `.env`, then re-run with `--resume`.

Without a bot token, the script prints the manifest path and an OAuth install URL.

### 4. GitHub org “Owner” vs API “admin”

**Rationale:** GitHub’s invitation API supports `admin`, not billing/org-owner transfer. The invited user should accept the invitation; promote to owner in org settings if required for billing.

## Rollback / cleanup

The state file lists created resources. There is no automatic teardown yet. Suggested manual rollback:

1. **Platform:** Platform Admin → delete or deactivate org / user.
2. **GitHub:** Delete forked repos, remove member, delete org (if dedicated demo org).
3. **Slack:** Disconnect in Settings → Integrations → Slack.

## Optional: Brain demo graph seed

After provisioning, seed Brain atoms for wow demos:

```bash
python3 scripts/ingest_demo_data.py \
  --neo4j-uri bolt://localhost:7687 \
  --neo4j-pass "$NEO4J_PASS" \
  --org-id <org_id from summary>
```

## Language choice

Bash wrapper + Python provisioner: matches existing repo scripts (`gh-env-sync.sh`, `ingest_demo_data.py`), keeps CLI parsing simple, and uses stdlib HTTP (no extra pip deps).
