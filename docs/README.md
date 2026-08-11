# Platform V2 Documentation

CognitivTrust is an invisible security layer for AI-assisted development. It provides IDE-native governance, policy enforcement, and audit trails — letting teams adopt AI coding tools with confidence.

---

## Quick Navigation

### For Users

| Feature | Description |
|---------|-------------|
| [Authentication](features/authentication/user-guide.md) | Sign in with GitHub, Google, or Azure DevOps |
| [Organization Setup](features/organization/user-guide.md) | Create your org, invite members, configure roles and SSO |
| [IDE Setup](features/ide-integration/user-guide.md) | Connect Cursor, VS Code, or Claude Code |
| [Governance](features/governance/user-guide.md) | Configure policies, review audit traces, and set alerts |
| [Integrations](features/integrations/user-guide.md) | Connect GitHub, Azure DevOps, Slack, Atlassian (Jira + Confluence), and more |

### For Developers

| Area | Description |
|------|-------------|
| [Quick Start](development/quick-start.md) | Run the platform locally in minutes |
| [Architecture](platform/architecture.md) | Service topology, data flow, ports reference, and design decisions |
| [API Reference](platform/api-reference.md) | Complete REST API surface |
| [Authentication](features/authentication/developer-guide.md) | OAuth flows, JWT structure, RBAC dependencies |
| [Governance](features/governance/developer-guide.md) | Two-tier governance engine, AI agent, blocklist service |
| [Production Readiness Score (PRS)](features/governance/production-readiness-score.md) | Brain-backed change/project readiness, v2 API, UI |
| [Plugin System](features/plugin-system/developer-guide.md) | Build new integrations; plugin categories and auto-discovery |
| [IDE Integration](features/ide-integration/developer-guide.md) | MCP Gateway, hooks architecture, Cursor and Claude Code plugins |
| [MCP Security Layer](features/mcp-security/overview.md) | JIT security tools (`secure_intent`, diff/graph review, **`verify_dependencies`** / SCA), configuration, API reference |
| [Background Tasks](features/background-tasks/developer-guide.md) | Celery queues, workers, task chaining, queue priority ladder |
| [Rate Limiting](features/rate-limiting/developer-guide.md) | Redis-backed rate limiting, default limits, configuration |
| [Database](platform/database.md) | Schema overview and Alembic migrations |
| [**Observability**](development/observability.md) | **Tracing, Sentry, PostHog, AI agents — read before writing new code** |
| [Deployment & Rollback](operations/deployment.md) | Production deployment, Docker Compose, GHCR, rollback procedures |
| [CI/CD](operations/cicd.md) | GitHub Actions pipeline, secrets, environments |
| [Security](features/security/developer-guide.md) | PII handling, encryption, production hardening |
| [Project Analysis](features/project-analysis/overview.md) | Offline threat modeling pipeline, PR diff analysis, knowledge-integration prompts |
| [Troubleshooting](operations/troubleshooting.md) | Common issues and fixes |
| [Bug fixes & diagnostics](bugs/README.md) | Fixed Brain/PRS defects, migration and ingest runbooks |

---

## Getting Started

### New Users

1. [Sign up and create an organization](features/authentication/user-guide.md)
2. [Invite your team and configure roles](features/organization/user-guide.md)
3. [Connect your IDE](features/ide-integration/user-guide.md)
4. [Connect your tools (GitHub, Slack, Atlassian, …)](features/integrations/user-guide.md)
5. [Configure governance policies](features/governance/user-guide.md)

### New Developers

1. [Run the platform locally](development/quick-start.md)
2. [Understand the architecture](platform/architecture.md)
3. [Explore the API](platform/api-reference.md)
4. [Build a new integration plugin](features/plugin-system/developer-guide.md)
5. [Deploy to production](operations/deployment.md)

### CTO / CISO Evaluation

[→ Evaluation Guide (CTO/CISO)](onboarding-guide.md) — platform overview, security posture, architecture, and 30-minute governance demo.

---

## Feature Index

| Feature | User Guide | Developer Guide | API |
|---------|------------|-----------------|-----|
| [Authentication](features/authentication/overview.md) | [→](features/authentication/user-guide.md) | [→](features/authentication/developer-guide.md) | — |
| [Governance](features/governance/overview.md) | [→](features/governance/user-guide.md) | [→](features/governance/developer-guide.md) | [→](features/governance/api.md) |
| [PRS (readiness scoring)](features/governance/production-readiness-score.md) | — | [→](features/governance/prs-v2-rollout.md) | `/v2` via platform proxy |
| [Organization](features/organization/overview.md) | [→](features/organization/user-guide.md) | [→](features/organization/developer-guide.md) | [→](features/organization/api.md) |
| [IDE Integration](features/ide-integration/overview.md) | [→](features/ide-integration/user-guide.md) | [→](features/ide-integration/developer-guide.md) | — |
| [MCP Security Layer](features/mcp-security/overview.md) | [→](features/ide-integration/mcp-setup.md) | [→](features/mcp-security/developer-guide.md) | See overview |
| [SCA (dependencies)](features/sca/overview.md) | [→](features/mcp-security/overview.md) | [→](features/sca/overview.md) | `/v1/mcp_security/verify_dependencies` |
| [Plugin System](features/plugin-system/developer-guide.md) | — | [→](features/plugin-system/developer-guide.md) | [→](features/plugin-system/api.md) |
| [Integrations](features/integrations/overview.md) | [→](features/integrations/user-guide.md) | — | — |
| [Background Tasks](features/background-tasks/developer-guide.md) | — | [→](features/background-tasks/developer-guide.md) | — |
| [Rate Limiting](features/rate-limiting/developer-guide.md) | — | [→](features/rate-limiting/developer-guide.md) | [→](features/rate-limiting/api.md) |
| [Security](features/security/developer-guide.md) | — | [→](features/security/developer-guide.md) | — |

---

## IDE Setup (Claude Code CLI)

| Document | Description |
|----------|-------------|
| [User Guide (all editors)](features/ide-integration/user-guide.md) | Extension settings, login, MCP, hooks |
| [Claude Code CLI Install](features/integrations/claude-install.md) | `npx cognitivtrust-claude` — full setup guide including `--insecure` flag |
| [Publishing CLI to npm](features/integrations/claude-npm-publish.md) | Build and publish `cognitivtrust-claude` npm package |
| [Developer Guide](features/ide-integration/developer-guide.md) | MCP gateway, Cursor plugin, Claude Code plugin, hook architecture |
| [Hook Protocol Testing](features/ide-integration/hook-protocol-testing.md) | Automated protocol tests for Cursor and Claude Code |
| [Troubleshooting](features/ide-integration/troubleshooting.md) | Login issues, hook failures, TLS errors |

---

## Platform & Operations Reference

| Document | Description |
|----------|-------------|
| [Architecture](platform/architecture.md) | Service overview, Docker topology, data flows, ports reference |
| [Database](platform/database.md) | PostgreSQL schema, indexes, Alembic commands |
| [API Reference](platform/api-reference.md) | All `/v1/` endpoints organized by router |
| [Deployment & Rollback](operations/deployment.md) | Production setup, GHCR, rolling deploys, rollback procedures |
| [CI/CD](operations/cicd.md) | GitHub Actions pipeline, secrets, branch strategy |
| [Scaling](operations/scaling.md) | Per-component scaling guidance |
| [SSL Setup](operations/ssl-setup.md) | Let's Encrypt and self-signed certificate configuration |
| [Observability Runbook](operations/observability-runbook.md) | Verify Sentry, PostHog, trace pipelines in production |
| [Troubleshooting](operations/troubleshooting.md) | Common infrastructure issues and fixes |

## Development Reference

| Document | Description |
|----------|-------------|
| [Quick Start](development/quick-start.md) | Local setup, deployment modes, architecture context, common tasks |
| [Environment Variables](development/environment-variables.md) | Complete variable reference with `.env` templates per mode |
| [Observability Guide](development/observability.md) | How to instrument new code: tracing, Sentry, PostHog, AI agents |
| [Python setup](development/python-setup.md) | pyenv, venv, dependencies, and Git hooks |
| [Testing](development/testing.md) | Backend (pytest) and frontend (vitest) test suites |
| [MkDocs Site](development/mkdocs-site.md) | Run docs locally (Docker) and publish to GitHub Pages |

---

## Production Hardening

The platform includes production-grade reliability improvements: distributed Celery locking, webhook deduplication, strict signature verification, `SELECT FOR UPDATE` on critical DB paths, safe Redis trace buffering, and governance auto-configuration.

See [Deployment → Production Hardening](operations/deployment.md#production-hardening) for the full summary.

---

## Internal & Reference

| Document | Description |
|----------|-------------|
| [Executive Dashboard Formulas](internal/executive-dashboard.md) | Metric definitions for the executive dashboard |
| [Phase 1 — Rules Engine](internal/develop-v2/phase-1.md) | Implementation reference: rules engine |
| [Phase 2 — IDE Hooks](internal/develop-v2/phase-2.md) | Implementation reference: IDE hooks |
| [Phase 3 — Drift Detection](internal/develop-v2/phase-3.md) | Implementation reference: drift detection |
