# Changelog

All notable changes to the CognitivTrust extension are documented here.

## [1.0.0] — 2026-04-08

### Initial Release

**Core Protection**
- Real-time security checks on AI-suggested commands, file edits, and tool calls
- Automatic blocking of actions that violate your organization's security policies
- In-IDE notifications for blocked or flagged actions — no context switching required

**Seamless Setup**
- One-click browser-based login with your existing organization SSO (GitHub, Google, Azure)
- Automatic IDE configuration on login — no manual setup required
- Supports Cursor, VS Code, Windsurf, and Claude Code in a single extension

**Pull Request Intelligence**
- Automated security analysis on pull requests
- Risk flags and actionable insights surfaced directly in your workflow

**Audit and Compliance**
- Full audit trail of AI actions across your organization
- Policy-driven governance applied consistently across all team members and IDEs

**Session Management**
- Automatic token refresh every 5 minutes
- Explicit logout removes all local configuration and notifies the backend
- Uninstall cleanup removes IDE integrations and clears local state

**Onboarding Experience**
- Guided welcome page on first install
- Post-login success screen with clear next steps and dashboard access
