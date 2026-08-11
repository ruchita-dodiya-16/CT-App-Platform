---
title: Demo Account Provisioning
tags: [demo, provisioning, operations, github, slack, governance]
---

# Demo Account Provisioning

Use `scripts/setup-demo-account.sh` to provision a CognitivTrust demo tenant for a presenter or customer contact. The script creates or reuses the platform user, creates the demo organization, applies governance defaults, and optionally prepares GitHub and Slack so the demo account is ready to log in and explore.

This guide documents the real runtime contract of the wrapper script and its Python provisioner in `scripts/demo-account/provision.py`.

---

## What the Automation Does

The flow is idempotent and stores per-email state so you can rerun it safely after a partial failure.

| Step | Area | Result |
|------|------|--------|
| 1 | Platform admin auth | Uses `PLATFORM_ADMIN_JWT` or logs in with admin email/password |
| 2 | Platform user + org | Creates or reuses the demo user, then creates or reuses the demo org |
| 3 | GitHub | Checks or reuses the demo org, invites the user, forks demo repos, prints GitHub App install URL |
| 4 | Governance | Applies policies from template and patches governance config |
| 5 | Slack | Connects Slack by bot token, resolves notification channel, optionally sends welcome message |

Some external systems still require manual operator consent. When that happens, the script records manual follow-up steps and exits with code `2` instead of failing hard.

---

## Prerequisites

Before running the automation:

1. Copy the example configuration:

```bash
cp scripts/demo-account/config.example.env scripts/demo-account/.env
```

2. Edit `scripts/demo-account/.env` with the credentials you want to use.
3. Make sure `python3` is available on the machine running the script.
4. Run the command from the repository root:

```bash
./scripts/setup-demo-account.sh --email presenter@customer.com
```

---

## User-Facing Command

The wrapper script is the normal entrypoint:

```bash
./scripts/setup-demo-account.sh --email <demo-user-email> [--dry-run] [--resume] [--insecure]
```

### Required CLI parameter

| Flag | Required | Description |
|------|----------|-------------|
| `--email <address>` | Yes | Email address for the demo user to create or reuse. Must be a valid email format. |

### Optional CLI parameters

| Flag | Description |
|------|-------------|
| `--dry-run` | Prints the API calls that would be made without mutating the platform, GitHub, or Slack. Useful for validating configuration. |
| `--resume` | Accepted for operator clarity when rerunning after a partial setup. The provisioning flow is already stateful and idempotent, so rerunning with the same email will reuse the saved state. |
| `--insecure` | Disables TLS certificate verification for platform API calls. Use only for local or self-signed demo environments. |
| `-h`, `--help` | Prints the script usage text. |

### Common examples

```bash
# Standard run
./scripts/setup-demo-account.sh --email presenter@customer.com

# Preview all actions without making changes
./scripts/setup-demo-account.sh --email presenter@customer.com --dry-run

# Re-run after completing a manual GitHub or Slack step
./scripts/setup-demo-account.sh --email presenter@customer.com --resume

# Local/self-signed environment
./scripts/setup-demo-account.sh --email presenter@customer.com --insecure
```

---

## Required Configuration

The script loads environment variables from `scripts/demo-account/.env` if that file exists. If it does not, it falls back to the current shell environment and prints a note that the example config should be copied.

### Minimum required values

Only two things are strictly required to begin a successful run:

| Variable | Required | Description |
|----------|----------|-------------|
| `PLATFORM_API_URL` | Yes | Base platform API URL including `/api`, for example `https://demo.example.com/api`. |
| `PLATFORM_ADMIN_JWT` or `PLATFORM_ADMIN_EMAIL` + `PLATFORM_ADMIN_PASSWORD` | Yes | Credentials for a CognitivTrust admin who can create users and inspect organizations. |

If you omit GitHub and Slack credentials, the platform and governance steps can still run, but the summary will include manual follow-up items.

### Full environment reference

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `PLATFORM_API_URL` | Yes | none | Public platform API base URL. |
| `PLATFORM_ADMIN_JWT` | One of the admin auth options | none | Pre-minted platform admin bearer token. |
| `PLATFORM_ADMIN_EMAIL` | One of the admin auth options | none | Admin login email used when JWT is not provided. |
| `PLATFORM_ADMIN_PASSWORD` | With `PLATFORM_ADMIN_EMAIL` | none | Admin password used for `/v1/auth/login`. |
| `FRONTEND_URL` | No | Derived from `PLATFORM_API_URL` by replacing `/api` with `/app` | URL printed in the final summary for user login. |
| `DEMO_STATE_DIR` | No | `~/.cognitivtrust/demo-provision` | Directory where per-email state files are stored. |
| `DEMO_GENERATE_PASSWORD` | No | `true` | Whether to generate a random password for a newly created demo user. |
| `DEMO_USER_PASSWORD` | No | none | Fixed password to use instead of generating one. |
| `GITHUB_TOKEN` | No, but required for automated GitHub setup | none | GitHub PAT used for org lookup, invitations, and forking. The example config recommends `read:org`, `admin:org`, and `repo` scopes. |
| `GITHUB_SOURCE_ORG` | No | `cognitivtrust` | Source GitHub organization to fork the demo repositories from. |
| `GITHUB_DEMO_REPOS` | No | `brain-payment-api,brain-demo-platform,Test-repo` | Comma-separated list of repos to fork into the demo org. |
| `GITHUB_DEMO_ORG` | No | Derived as `demo-<email-local-part>` | Existing GitHub organization login to reuse instead of the generated one. |
| `GITHUB_APP_SLUG` | No | `cognitivtrust` | Used to build the GitHub App installation URL shown in the summary. |
| `GITHUB_INSTALLATION_ID` | No | none | If set after a manual GitHub App install, the script links the installation through the platform API. |
| `SLACK_BOT_TOKEN` | No, but required for fully automated Slack setup | none | Slack bot token (`xoxb-...`) for the demo workspace app. |
| `SLACK_NOTIFICATION_CHANNEL_NAME` | No | `cognitivtrust-demo` | Public Slack channel name to resolve and auto-join. |
| `SLACK_NOTIFICATION_CHANNEL` | No | none | Slack channel ID (`C...`) to use instead of channel name lookup. |
| `SLACK_SEND_WELCOME` | No | `true` | Whether to send a confirmation message after Slack connect succeeds. |
| `SLACK_WELCOME_MESSAGE` | No | built-in default message | Custom notification text for the welcome message. |

### Values present in `config.example.env` but not currently used by the provisioner

These variables appear in the example config, but the current implementation in `scripts/demo-account/provision.py` does not read them:

- `DEMO_ORG_TIER`
- `DEMO_SUBSCRIPTION_TIER`
- `SLACK_INSTALLER_USER_TOKEN`

Do not depend on those values unless the automation is extended to consume them.

---

## Derived Names and State Files

The script derives a few values from the demo email:

- Platform username: sanitized local-part of the email
- Default GitHub org login: `demo-<sanitized-local-part>`
- State file path: `<DEMO_STATE_DIR>/<sha256(email)>.json`

Example state location:

```text
~/.cognitivtrust/demo-provision/2c26b46b68ffc68ff99b453c1d30413413422f1640e5f5f5c4f2fbb1ef5b2f8a.json
```

The state file records completed steps, generated passwords, manual follow-ups, and any errors from the last run.

---

## What You Need for Each Level of Automation

### Platform-only provisioning

Provide:

- `PLATFORM_API_URL`
- admin authentication via `PLATFORM_ADMIN_JWT` or `PLATFORM_ADMIN_EMAIL` + `PLATFORM_ADMIN_PASSWORD`

This is enough to create the demo user, create the org, apply governance policies/config, and print a login URL.

### Automated GitHub provisioning

Also provide:

- `GITHUB_TOKEN`

Optional GitHub values:

- `GITHUB_SOURCE_ORG`
- `GITHUB_DEMO_REPOS`
- `GITHUB_DEMO_ORG`
- `GITHUB_APP_SLUG`
- `GITHUB_INSTALLATION_ID`

Without `GITHUB_TOKEN`, the script skips GitHub automation and records a manual follow-up.

### Automated Slack provisioning

Also provide:

- `SLACK_BOT_TOKEN`

Optional Slack values:

- `SLACK_NOTIFICATION_CHANNEL_NAME`
- `SLACK_NOTIFICATION_CHANNEL`
- `SLACK_SEND_WELCOME`
- `SLACK_WELCOME_MESSAGE`

Without `SLACK_BOT_TOKEN`, the script records manual Slack install instructions and, when possible, prints an OAuth install URL from the platform.

---

## Manual Steps the Script Cannot Fully Complete

The automation handles as much as possible, but these steps may still require operator action:

### GitHub organization creation

If the target GitHub org does not exist, the script cannot create it through the public GitHub API. It prints instructions to create the org manually and then rerun the script.

### GitHub App installation

Installing the CognitivTrust GitHub App requires browser-based org-owner consent. The script prints the install URL and can optionally link the installation on a later rerun if `GITHUB_INSTALLATION_ID` is supplied.

### Slack app installation

If no `SLACK_BOT_TOKEN` is provided, the script cannot complete the Slack connection. Instead it records:

- the app manifest template path
- steps to install the Slack app
- an OAuth install URL when the platform can generate one

---

## Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Full success. |
| `1` | Hard failure. Check stderr and the saved state file. |
| `2` | Automated provisioning succeeded, but manual GitHub or Slack follow-up is still required. |

---

## Advanced: Python Provisioner Parameters

`scripts/setup-demo-account.sh` is a thin wrapper around `scripts/demo-account/provision.py`. Most operators should use the shell wrapper, but the Python entrypoint supports extra parameters for debugging or partial runs:

```bash
python3 scripts/demo-account/provision.py \
  --email presenter@customer.com \
  --state-file ~/.cognitivtrust/demo-provision/demo.json \
  [--dry-run] \
  [--resume] \
  [--insecure] \
  [--policies scripts/demo-account/templates/policies.json] \
  [--governance-config scripts/demo-account/templates/governance-config.json] \
  [--step all|platform|github|governance|slack]
```

### Provisioner-only parameters

| Flag | Required | Description |
|------|----------|-------------|
| `--state-file <path>` | Yes | Explicit state file path. The shell wrapper generates this automatically from the email hash. |
| `--policies <path>` | No | Override the governance policy template JSON file. |
| `--governance-config <path>` | No | Override the governance config JSON file. |
| `--step <name>` | No | Run only one portion of the workflow: `all`, `platform`, `github`, `governance`, or `slack`. |

Use the Python entrypoint only when you need to override template paths or run one stage in isolation.

---

## Recommended Operator Workflow

1. Populate `scripts/demo-account/.env`.
2. Run a dry run first:

```bash
./scripts/setup-demo-account.sh --email presenter@customer.com --dry-run
```

3. Run the real provisioning command.
4. Complete any manual GitHub or Slack actions listed in the summary.
5. Re-run with the same email, optionally with `--resume`, until the summary is clean.
6. Share the generated password securely with the demo user if the script created one.

---

## Troubleshooting

### `error: --email is required`

Pass the demo user email explicitly:

```bash
./scripts/setup-demo-account.sh --email presenter@customer.com
```

### `error: PLATFORM_API_URL is required`

Set `PLATFORM_API_URL` in `scripts/demo-account/.env` or export it in your shell before running the script.

### Platform admin login fails

Confirm one of these is set correctly:

- `PLATFORM_ADMIN_JWT`
- `PLATFORM_ADMIN_EMAIL`
- `PLATFORM_ADMIN_PASSWORD`

### TLS or self-signed cert failures

Use `--insecure` only for non-production demo environments that intentionally use self-signed certificates.

### GitHub was skipped

Set `GITHUB_TOKEN` and rerun with the same email so the automation can pick up from the saved state.

### Slack was skipped

Set `SLACK_BOT_TOKEN` and, if needed, `SLACK_NOTIFICATION_CHANNEL_NAME`, then rerun with the same email.

---

## Related Files

| Path | Purpose |
|------|---------|
| `scripts/setup-demo-account.sh` | User-facing wrapper script |
| `scripts/demo-account/provision.py` | Core automation logic |
| `scripts/demo-account/config.example.env` | Example environment template |
| `scripts/demo-account/templates/policies.json` | Governance policy seed |
| `scripts/demo-account/templates/governance-config.json` | Governance configuration seed |
| `scripts/demo-account/templates/slack-app-manifest.json` | Slack app manifest for manual install |
