# CognitivTrust Atlassian Forge App

This directory contains the Atlassian Forge app that provides **bot-user identity** for Jira + Confluence Cloud connections in CognitivTrust.

All event processing is handled by the CognitivTrust Python backend via **Forge Remote**. This app acts purely as a routing and authentication shim — no application logic runs inside Forge.

Platform documentation: `docs/features/integrations/atlassian-forge/`.

---

## Architecture

```
Atlassian Cloud Site
  └── Forge App (installed here)
        └── Remote: cognitivtrust
              └── /v1/plugins/atlassian_forge/webhooks  ← CognitivTrust backend
```

Forge delivers events to the backend with:

- `Authorization: Bearer <FIT>` — Forge Invocation Token (verified by `fit_verifier.py`)
- `x-forge-oauth-system: <appSystemToken>` — when `endpoint.auth.appSystemToken` is enabled in `manifest.yml`
- JSON body including `eventType` (AVI string, e.g. `avi:jira:created:issue`)

The backend resolves the event type via `ForgeEventNormalizer.resolve_event_type()` (payload `eventType`, optional legacy `x-forge-event-type` header in tests).

---

## Prerequisites

- Node.js **24+** (see `.nvmrc`)
- Atlassian account with access to a Jira/Confluence Cloud site (admin recommended)
- CognitivTrust backend running and reachable via HTTPS (use ngrok for local dev)

---

## Quick Start

```bash
nvm use
npm install
npm install -g @forge/cli
forge login
forge register          # first time — update app.id in manifest.yml + FORGE_APP_ID in .env
forge lint
forge deploy -e development
forge install --site yourdomain.atlassian.net --product jira
forge install --upgrade --site yourdomain.atlassian.net --product jira   # after scope changes
```

---

## Manifest (Forge Remote)

- `modules.trigger` — AVI event subscriptions; `endpoint` is a **string key**
- `modules.endpoint` — `remote`, `route.path`, optional `auth.appSystemToken`
- `modules.scheduledTrigger` — hourly heartbeat for token cache refresh
- `permissions.scopes` — includes `read:app-system-token` for system token delivery

Do not use inline `endpoint: { remote, path, headers }` on triggers — `forge lint` will reject it.

---

## Forge CLI Reference

| Command | Purpose |
|---------|---------|
| `forge register` | Register a new app (first time only) |
| `forge lint` | Validate `manifest.yml` |
| `forge deploy -e development` | Deploy to development |
| `forge deploy -e production` | Deploy to production |
| `forge install --site <site> --product jira` | Install on a Jira site |
| `forge install --upgrade ...` | Apply new scopes after manifest changes |
| `forge logs` | View app execution logs |

---

## Troubleshooting

- **FIT verification fails** — align `FORGE_REMOTE_SIGNING_SECRET` with Developer Console → Remote
- **Lint errors on deploy** — use trigger + endpoint module pattern; see `docs/features/integrations/atlassian-forge/troubleshooting.md`
- **Runs on Atlassian ineligible** — expected for remote/egress apps; not a blocker
- **Events not received** — check `forge logs`, remote `baseUrl`, and `permissions.external.fetch.backend`
