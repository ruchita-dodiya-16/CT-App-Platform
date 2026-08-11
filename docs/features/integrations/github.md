---
title: GitHub Integration — Developer Setup
tags: [github, github-app, webhook, vcs, version-control, developer, setup]
---

# GitHub Integration — Developer Setup

CognitivTrust integrates with GitHub via a **GitHub App** (not an OAuth App). This gives
fine-grained, org-level access with short-lived tokens and no user credential
sharing. Platform user login still uses a separate, minimal-scope OAuth App.

## Two Separate GitHub Flows

| Flow | Credential | Scopes | Purpose |
|------|-----------|--------|---------|
| **Platform Login** | GitHub OAuth App (`GH_CLIENT_ID`/`GH_CLIENT_SECRET`) | `read:user user:email` | Identify platform users |
| **Org Integration** | GitHub App (`GH_APP_*`) | Configured in App settings | Repo access, PR analysis, webhooks |

These are completely decoupled. A user can log in with GitHub without connecting
a GitHub org, and vice versa.

---

## Prerequisites

- A GitHub account
- Org owner or admin access on at least one GitHub organization
- A publicly reachable backend URL (for webhook delivery — use ngrok locally)

---

## Part 1: Platform Login (GitHub OAuth App)

Used only for user identity. Required if you want "Login with GitHub".

### Creating a GitHub OAuth App

1. Go to **GitHub → Settings → Developer Settings → OAuth Apps → New OAuth App**
2. Fill in:
   - **Application name**: CognitivTrust (or your branding)
   - **Homepage URL**: `https://app.cognitivtrust.com`
   - **Authorization callback URL**: `{API_BASE}/v1/auth/oauth/github/callback`
3. Click **Register application**
4. Copy **Client ID** and generate a **Client secret**

### Environment Variables (Login)

```bash
# GitHub OAuth -- platform LOGIN only (read:user user:email scopes)
GH_CLIENT_ID=your_oauth_client_id
GH_CLIENT_SECRET=your_oauth_client_secret
```

---

## Part 2: GitHub App (Org Integration)

Used for repo access, PR analysis, and webhook delivery. Required for the
VCS integration feature.

### Creating a GitHub App

1. Go to **GitHub → Settings → Developer Settings → GitHub Apps → New GitHub App**
2. Fill in:
   - **GitHub App name**: CognitivTrust (or your branding)
   - **Homepage URL**: `https://app.cognitivtrust.com`
   - **Webhook URL**: `{API_BASE}/v1/plugins/github/webhooks`
   - **Webhook secret**: generate a strong secret, save it

3. **Permissions** (Repository):
   - Contents: **Read**
   - Pull requests: **Write**
   - Issues: **Write**
   - Metadata: **Read** (mandatory)

4. **Subscribe to events**:
   - `pull_request`
   - `push`
   - `installation`
   - `installation_repositories`

5. **Where can this GitHub App be installed?** → Any account (for multi-org)

6. Click **Create GitHub App**

7. **Generate a private key**:
   - Scroll to "Private keys" → Click **Generate a private key**
   - A `.pem` file downloads automatically
   - Base64-encode it for the env var:
     ```bash
     base64 -w 0 your-app-private-key.pem
     ```

8. Note the **App ID** shown at the top of the App settings page.

9. Note the **App slug** from the App's public URL:
   `https://github.com/apps/{slug}`

### Environment Variables (App Integration)

```bash
# GitHub App -- org VCS integration
GH_APP_ID=123456
GH_APP_PRIVATE_KEY=<base64-encoded PEM private key, no newlines>
GH_APP_WEBHOOK_SECRET=your_webhook_secret_matching_app_settings
GH_APP_SLUG=your-app-slug
```

After setting these, restart the backend:

```bash
docker compose up -d backend celery-worker
```

---

## Connecting in the Platform

1. Navigate to **Settings → Integrations → GitHub** in the web app
2. Click **Connect GitHub** (or **Add another GitHub org**)
3. You are redirected to GitHub → select which **org** and which **repos** to grant access
4. After granting access, GitHub sends an `installation.created` webhook to the platform
5. The platform automatically links the installation to your platform org and syncs repositories

No manual webhook setup is needed — the GitHub App webhook URL is configured globally once.

### Adding Another GitHub Org

If your platform org needs to monitor multiple GitHub orgs:

1. Go to **Settings → Integrations → GitHub** and click **Add org**
2. Repeat the connection flow for the new GitHub org
3. The new installation is appended to your existing connection — no data is lost

All GitHub orgs appear in your repository list, and PR analysis covers all of them.

---

## Webhooks

Webhooks are managed entirely by the GitHub App — no manual registration needed.

| Event | Purpose |
|-------|---------|
| `pull_request` | Triggers PR analysis |
| `push` | Tracks commits |
| `installation` | Links/unlinks org on install/uninstall |
| `installation_repositories` | Syncs repos when added/removed |

GitHub App webhook delivery path: `POST /v1/plugins/github/webhooks`

---

## Local Development with ngrok

GitHub cannot deliver webhooks to `localhost`. Use ngrok to get a public URL:

```bash
ngrok http 8000
```

Set `API_BASE` to the ngrok URL **before** creating the GitHub App:

```bash
API_BASE=https://abc123.ngrok.io
```

Or add the ngrok URL to `EXTRA_CORS_ORIGINS` if the App is already created:

```bash
EXTRA_CORS_ORIGINS=https://abc123.ngrok.io
```

Update the webhook URL in GitHub App settings to `https://abc123.ngrok.io/v1/plugins/github/webhooks`.

---

## Multi-Org Architecture

A single platform organization can have multiple GitHub orgs connected:

```
Platform Org (acme)
├── GitHub Org: acme-corp     (installation_id: 1234567)
└── GitHub Org: acme-labs     (installation_id: 7654321)
```

All installations are stored in a single database row under `plugin_configs.provider_data.installations[]`.
Tokens are cached per-installation in Redis. Incoming webhooks route to the correct platform org
via the `installation.id` field present in all GitHub App payloads.

---

## Troubleshooting

### "GitHub App is not configured"

Set all four GitHub App env vars and restart:

```bash
GH_APP_ID=...
GH_APP_PRIVATE_KEY=...
GH_APP_WEBHOOK_SECRET=...
GH_APP_SLUG=...
```

### "Installation not found" (404 from GitHub)

The App is not installed on this GitHub org, or the `installation_id` is stale.
Ask the GitHub org admin to go to `https://github.com/apps/{your-slug}` and install the App.

### "Token generation failed" / "authentication failed" (401)

`GH_APP_PRIVATE_KEY` is incorrect or misformatted. Verify:

```bash
# Decode and inspect
echo "$GH_APP_PRIVATE_KEY" | base64 -d | head -3
# Should output the PEM header on line 1 (e.g. -----BEGIN [RSA] PRIVATE KEY-----)
```

If it shows garbage, re-encode:

```bash
base64 -w 0 your-private-key.pem
```

### "Webhook signature invalid"

`GH_APP_WEBHOOK_SECRET` in the env does not match the secret configured in GitHub App settings.
They must be identical. Update one side or the other.

### "Suspended installation"

A GitHub org admin suspended the App on their org. They must go to
`https://github.com/settings/installations` and unsuspend it. The platform will
automatically receive an `installation.unsuspend` event and restore access.

### "Repos not showing"

Check the App's **repository selection** in GitHub settings:
- **All repositories**: automatically covers new repos
- **Selected repositories**: admin must explicitly grant access to each repo

---

## Security Notes

- The App private key is stored only in env vars, never in the database
- Installation tokens are short-lived (1-hour TTL) and cached in Redis
- No long-lived tokens are ever stored in the database
- Webhook signatures are verified with HMAC-SHA256 on every request
- Platform login uses separate, minimal-scope OAuth credentials
