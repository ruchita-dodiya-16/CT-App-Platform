---
title: Authentication — User Guide
tags: [authentication, login, oauth, sso, signup, password, reset]
---

# Authentication — User Guide

## Signing In

CognitivTrust supports two login methods:

### OAuth (GitHub, Google, Azure DevOps)

| Provider | Button label |
|----------|-------------|
| **GitHub** | Sign in with GitHub |
| **Google** | Sign in with Google |
| **Azure DevOps** | Sign in with Azure DevOps |

1. Go to the CognitivTrust web app (e.g. `https://app.cognitivtrust.com` or your self-hosted URL).
2. Click the provider button that matches your account.
3. A browser window opens to that provider's authorization page — sign in and approve the permissions.
4. You are returned to the CognitivTrust dashboard, now logged in.

### Password Login

If an admin provisioned your account with a password:

1. Enter your email address and the password you were given.
2. Click **Sign In**.
3. If this is your first login (or an admin has reset your password), you will be immediately redirected to the **Change Password** page. You must set a new password before you can access anything else.

If your organization uses SSO, see [Enterprise SSO](#enterprise-sso-login) below.

---

## Forgot Your Password?

If you have a password-authenticated account and cannot log in:

1. On the login page, click **Forgot password?** below the password field.
2. Enter your registered email address.
3. Click **Send Reset Link**.
4. Check your email for a link from CognitivTrust — it expires in **60 minutes**.
5. Click the link, enter a new password (minimum 8 characters), and confirm it.
6. You are redirected to the login page — sign in with your new password.

> **Note**: Reset links are single-use. Requesting a new reset invalidates any previous link.

---

## Forced Password Change

When an admin creates your account or resets your password, your next login will redirect you to the **Change Password** page:

1. Enter your new password (minimum 8 characters).
2. Confirm the password.
3. Click **Change Password**.
4. You are redirected to the dashboard.

You cannot access any other part of the platform until you complete this step.

---

## First-Time Setup

After your first login:

1. Complete your profile if prompted (display name, etc.).
2. Either create a new organization or accept an invitation from an existing one.
   - To create: click **Create Organization** and enter a name and slug.
   - To accept an invitation: use the invitation link sent to your email by your admin.

---

## IDE Login (Cursor / VS Code / Claude Code)

When you install the CognitivTrust IDE extension and run **CognitivTrust: Log In**, a browser window opens for OAuth. After signing in, the extension automatically receives an API key — you do not manage tokens manually.

See the [IDE Integration user guide](../ide-integration/user-guide.md) for full setup steps per editor.

---

## Enterprise SSO Login

If your organization has configured SSO (SAML or OIDC):

1. Go to the login page.
2. Click **Sign in with SSO** or navigate to your organization's SSO URL:
   ```
   https://app.cognitivtrust.com/sso/<your-org-slug>
   ```
3. You are redirected to your identity provider (Okta, Azure AD, OneLogin, etc.).
4. Authenticate with your corporate credentials.
5. You are returned to CognitivTrust, logged in and assigned your organization role.

If you see "SSO not available in this tier," your organization needs Professional or Enterprise tier. Contact your admin.

---

## Switching Organizations

If you belong to multiple organizations:

1. Click your avatar or org name in the top bar.
2. Select **Switch Organization** from the dropdown.
3. Choose the organization to switch to.

Your JWT is re-issued with the new `org_id` and `org_role` context.

---

## Signing Out

- **Web app**: Click your avatar → **Sign Out**.
- **Cursor / VS Code**: Run **CognitivTrust: Log Out** from the command palette.
- **Claude Code**: Re-run the setup script with a new account, or manually remove the `cognitivtrust` entries from `~/.claude.json` and `~/.claude/settings.json`.

---

## Session Duration

Web sessions (JWT tokens) are valid for **30 days** by default. You remain logged in across browser restarts. If your session expires, you are returned to the login page automatically.

IDE API keys (Cursor/VS Code extension) are automatically refreshed every 5 minutes while the extension is active.

Claude Code tokens are valid for 30 days and must be manually refreshed by re-running the setup script.

---

## Changing Your Password

To change your password at any time (when already logged in):

1. Click your avatar in the top bar → **Account Settings** (or navigate to `/change-password`).
2. Enter your current password, then enter and confirm the new one.
3. Click **Change Password**.

> Admins can reset your password from **Settings → Members** if you are locked out.

---

## See Also

- [Organization Setup — invite members, admin password reset](../organization/user-guide.md)
- [IDE Integration — connecting your editor](../ide-integration/user-guide.md)
- [Troubleshooting — login issues](troubleshooting.md)
