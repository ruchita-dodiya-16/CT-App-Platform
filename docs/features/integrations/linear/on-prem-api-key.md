# Linear — On-Premises API Key Setup

When `DEPLOYMENT_MODE=on_prem`, Linear connects via a Personal API Key instead of the OAuth app install.

## Step 1: Generate a Linear API Key

1. In Linear, go to **Settings → API → Personal API keys**
2. Click **Create key**
3. Give it a descriptive name (e.g., "CognitivTrust Service")
4. Copy the generated key immediately

> Use a dedicated Linear account/workspace member for the service key.

## Step 2: Connect in the Platform

1. Go to **Settings → Integrations → Linear**
2. Paste your API key (starts with `lin_api_…`)
3. Optionally add a Webhook Signing Secret if you configure webhooks manually
4. Click **Test Connection** to verify
5. Click **Connect with API Key**

## Webhook URL

If you want to receive Linear webhook events at your platform instance, configure your webhook in Linear to point to:

```
https://<your-api-domain>/v1/plugins/linear/webhooks/<org_id>
```

Set a signing secret in Linear's webhook settings and paste the same value in the **Webhook Signing Secret** field.

## Troubleshooting

| Error | Cause | Fix |
|-------|-------|-----|
| `Invalid API key` | Wrong or expired key | Regenerate in Linear → Settings → API |
| `Webhook signature mismatch` | Wrong signing secret | Copy from Linear webhook settings |
