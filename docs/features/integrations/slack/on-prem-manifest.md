# Slack — On-Premises Manifest Wizard

When `DEPLOYMENT_MODE=on_prem`, Slack connects via a "Bring Your Own App" flow. Instead of installing the platform's managed Slack app, you create a Slack app in your own workspace using a pre-filled manifest.

## Step 1: Copy the App Manifest

1. Go to **Settings → Integrations → Slack**
2. The wizard shows a pre-filled Slack App Manifest JSON
3. Click **Copy** to copy it to your clipboard

## Step 2: Create Your Slack App

1. Click **Open create-app page** (or go to [api.slack.com/apps](https://api.slack.com/apps))
2. Click **Create New App → From an app manifest**
3. Select your workspace, click **Next**
4. Paste the manifest JSON, click **Next**, then **Create**

## Step 3: Paste App Credentials

Back in the platform wizard:

1. From your Slack app's **Basic Information** page, copy:
   - **App ID** (not needed, but useful for reference)
   - **Client ID**
   - **Client Secret**
   - **Signing Secret**
2. Paste them into the corresponding fields in the wizard
3. Click **Test Connection** (optional but recommended)
4. Click **Save & continue**

## Step 4: Install to Workspace

1. Click **Install to workspace**
2. Authorize the app on the OAuth screen
3. The wizard completes — your Slack app is now connected

## Troubleshooting

| Error | Cause | Fix |
|-------|-------|-----|
| `invalid_client_id` | Wrong Client ID | Copy directly from Basic Information |
| `Signature verification failed` | Wrong Signing Secret | Re-copy from Basic Information |
| `OAuth redirect mismatch` | Redirect URL mismatch | Use the manifest — it pre-fills the correct redirect URL |

## Security Notes

- `client_secret` and `signing_secret` are encrypted at rest
- The signing secret is used for per-request HMAC-SHA256 verification
- Never share your Slack app credentials
