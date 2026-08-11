# Atlassian — On-Premises Data Center PAT Setup

When `DEPLOYMENT_MODE=on_prem`, Atlassian connects via a Personal Access Token (PAT) for your Jira/Confluence Data Center instance.

## Prerequisites

- Jira Data Center 8.14+ or Confluence Data Center 7.9+
- A dedicated service account with the required permissions

## Step 1: Generate a PAT

**In Jira Data Center:**

1. Log in with the service account
2. Go to **Profile → Personal Access Tokens**
3. Click **Create token**, give it a name, set expiry
4. Copy the token

**In Confluence Data Center:**

1. Log in with the service account
2. Go to **Profile → Personal Access Tokens**
3. Click **Create token**, give it a name
4. Copy the token

> Use the same service account for both Jira and Confluence for simplicity.

## Step 2: Connect in the Platform

1. Go to **Settings → Integrations → Atlassian**
2. Enter your **Instance URL** (e.g., `https://jira.company.com`)
3. Paste your **Personal Access Token**
4. Select which **Products** to connect (Jira + Confluence, Jira only, or Confluence only)
5. Optionally enter default project/space keys
6. Click **Test Connection** to verify
7. Click **Connect Data Center**

## Troubleshooting

| Error | Cause | Fix |
|-------|-------|-----|
| `401 Unauthorized` | PAT invalid or expired | Regenerate in Jira/Confluence profile |
| `Connection refused` | Instance URL unreachable | Check network, firewall, SSL cert |
| `403 Forbidden` | Insufficient permissions | Grant Browse Projects + Create Issues to service account |

## Security Notes

- PATs are encrypted at rest using Fernet
- Connections are per-org and isolated — one org's credentials cannot access another org's data
