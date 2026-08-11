# GitHub — On-Premises PAT Setup

When `DEPLOYMENT_MODE=on_prem`, GitHub connects via a Personal Access Token (PAT) instead of the platform-managed GitHub App. This is designed for self-hosted deployments where installing the GitHub App on every customer's org is impractical.

## Prerequisites

- A GitHub account (dedicated service account recommended)
- Admin access to the repositories you want to connect

## Step 1: Generate a Fine-Grained PAT

1. Go to **GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens**
2. Click **Generate new token**
3. Set an expiration date (recommend 1 year for service accounts)
4. Under **Repository permissions**, grant:
   - Contents: **Read**
   - Pull requests: **Read and Write**
   - Webhooks: **Read and Write**
5. Under **Organization permissions** (if connecting an org), grant:
   - Members: **Read**
6. Copy the generated token immediately — it's only shown once

> **Tip**: Use a dedicated service account so the token isn't tied to a personal account that might lose access.

## Step 2: Connect in the Platform

1. Go to **Settings → Integrations → GitHub**
2. Paste your PAT into the **GitHub Personal Access Token** field
3. Optionally enter the default owner (org or user) for repository discovery
4. Click **Test Connection** to verify the PAT is valid
5. Click **Connect with PAT** to save

## Step 3: Register Webhooks (automatic)

When you select repositories in the **Repositories** section, the platform automatically registers webhooks on each repo pointing to your per-org webhook URL:

```
https://<your-api-domain>/v1/plugins/github/webhooks/<org_id>
```

Webhooks use a per-org HMAC secret stored encrypted in the database — no separate configuration needed.

## Rotating the PAT

1. Generate a new PAT with the same permissions
2. In **Settings → Integrations → GitHub**, disconnect the existing connection
3. Reconnect with the new PAT

## Troubleshooting

| Error | Cause | Fix |
|-------|-------|-----|
| `401 Unauthorized` | PAT invalid or expired | Rotate the PAT |
| `Missing scope: webhooks` | PAT missing webhook permission | Regenerate with webhook permissions |
| `Webhook not delivered` | Firewall blocking GitHub → platform | Allow GitHub IP ranges in your firewall |

## Security Notes

- PATs are encrypted at rest using Fernet symmetric encryption (`ENCRYPTION_KEY` env var)
- Per-org webhook secrets are generated with `secrets.token_hex(32)` and stored encrypted
- The PAT value is never logged — only an 8-character SHA-256 fingerprint appears in audit logs
