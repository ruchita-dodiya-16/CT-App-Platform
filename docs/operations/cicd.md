---
title: CI/CD Setup
tags: [cicd, github-actions, ghcr, secrets, deployment, pipeline]
---

# CI/CD Setup

The CI/CD pipeline uses GitHub Actions to test, build, push images to GHCR, and zero-downtime deploy to GCP VMs. All deploy logic is centralized in a single reusable workflow so adding a new environment requires only a 15-line configuration block.

---

## Environment → Branch → Domain Mapping

| Environment | Branch | URLs |
|-------------|--------|------|
| **PRODUCTION** | `main-v2` | `app.cognitivtrust.com` · `api.cognitivtrust.com` · `mcp.cognitivtrust.com` |
| **DEMO** | `develop-v2` | `dev-app.cognitivtrust.com` · `dev-api.cognitivtrust.com` · `dev-mcp.cognitivtrust.com` |
| **LOCAL-DEV** | `local-develop-v2` | `<PUBLIC_IP>` (IP-based, set via `PUBLIC_IP` variable) |

---

## Pipeline Triggers

Tests, Docker builds, and the env-var coverage check run on **every push**. Deployments only fire when the relevant version line in `deploy/DEPLOY_VERSION` changes.

| Event | Branches | Actions |
|-------|----------|---------|
| Push | Any | Test (FE + MCP) → Build → Push GHCR → env-var check |
| Push + `PRODUCTION_VERSION` bumped | `main-v2` | above + Deploy **PRODUCTION** |
| Push + `DEMO_VERSION` bumped | `develop-v2` | above + Deploy **DEMO** |
| Push + `LOCAL_DEV_VERSION` bumped | `local-develop-v2` | above + Deploy **LOCAL-DEV** |
| Push (no version bump, e.g. sync-back merge) | any deploy branch | Tests + Build only — **no deploy** |
| Push (commit starts with `build:`) | Any | Test → Build → Push GHCR (no deploy) |
| Pull Request | `main-v2`, `develop-v2` | Test only (no build/deploy) |
| Manual dispatch | Any | Full pipeline — always deploys the branch's environment |

!!! info "Batch deployment gate — `deploy/DEPLOY_VERSION`"
    Each environment has its own version line. Bump only the line for the environment you want to deploy. Other environments are unaffected — even across merges.

    ```
    LOCAL_DEV_VERSION=1.0.7   ← bump to deploy local-develop-v2 → LOCAL-DEV
    DEMO_VERSION=1.1.0        ← bump to deploy develop-v2 → DEMO
    PRODUCTION_VERSION=1.1.0  ← bump to deploy main-v2 → PRODUCTION
    ```

    Sync-back merges (e.g. `main-v2 → develop-v2`) never re-deploy because the receiving branch already has the same version after the merge — `git diff` sees no change in the relevant line.

!!! info "Guard condition"
    Deploy jobs are skipped gracefully (not failed) if `GCP_HOST` or `GCP_USER` are not set in the target GitHub environment. This prevents CI failures when a new VM hasn't been configured yet.

---

## Workflow Architecture

The pipeline is split across several files to eliminate duplication:

```
.github/
├── workflows/
│   ├── cicd.yml              # Orchestrator — tests, build, per-env deploy triggers
│   └── deploy-env.yml        # Reusable deploy job — all steps live here once
├── actions/
│   ├── ssh-setup/            # Composite action: load SSH key + add known_hosts
│   │   └── action.yml
│   └── health-check/         # Composite action: Docker-native container health check
│       └── action.yml
└── scripts/
    ├── write-dotenv.py       # Builds the remote .env from vars + _S_ secrets
    └── remote-deploy.sh      # Shared bash functions: rollback_service, deploy_service, docker_prune
```

### How a deploy job works (all environments identical)

```
cicd.yml  check-env-vars  (runs on every push, non-blocking)
    │         Scans code for env var refs, checks GitHub environment
    │         secrets/variables — emits ::warning:: annotations only.
    │
cicd.yml  deploy-production / deploy-demo / deploy-local-dev
    │   needs: [prepare, docker-build, test-*]
    │   if:    branch matches
    │          + relevant DEPLOY_VERSION line changed (or workflow_dispatch)
    │          + all jobs succeeded
    │   uses:  ./.github/workflows/deploy-env.yml
    │   with:  environment-specific config + deploy_version (for history log)
    │
    └──► deploy-env.yml  (runs once, shared by all three environments)
              1. Check prerequisites (GCP secrets present?)
              2. actions/ssh-setup  →  load key + known_hosts
              3. Build .env         →  write-dotenv.py + scp to VM
              4. Rolling deploy     →  git sync → pull images → deploy services
                   source remote-deploy.sh  (rollback_service / deploy_service / docker_prune)
              5. Alembic migration  →  alembic upgrade head + verify revision
              6. actions/health-check  →  docker inspect each container
```

### What differs per environment (the only config lines in cicd.yml per env)

| Input | PRODUCTION | DEMO | LOCAL-DEV |
|-------|-----------|------|-----------|
| `environment` | `PRODUCTION` | `DEMO` | `LOCAL-DEV` |
| `deploy_version` | `prepare.outputs.prod_version` | `prepare.outputs.demo_version` | `prepare.outputs.local_dev_version` |
| `deploy_branch` | `main-v2` | `develop-v2` | `local-develop-v2` |
| `compose_extra_file` | `docker-compose.prod.yml` | `docker-compose.prod.yml` | `docker-compose.dev.yml` |
| `compose_profiles` | `prod` | `prod` | *(empty)* |
| `log_branch_label` | `main-v2` | `develop-v2` | `local-develop-v2` |
| `bootstrap` | `false` | `false` | `true` (installs git/docker if missing) |

---

## Optional PRS Gate

PRS can run as an additive release gate before deploy or promotion steps. The platform exposes `POST /v1/prs/ci/gate`, and `scripts/prs_ci_gate.py` wraps that contract for CI runners.

Typical GitHub Actions step:

```bash
python scripts/prs_ci_gate.py \
  --api-base "${API_BASE}" \
  --org-id "${PRS_PLATFORM_CI_ORG_ID}" \
  --repo-full-name "${GITHUB_REPOSITORY}" \
  --pr-number "${{ github.event.pull_request.number }}" \
  --base-branch "${GITHUB_BASE_REF}" \
  --head-sha "${GITHUB_SHA}"
```

Recommended environment flags for the backend:

- `PRS_PLATFORM_ENABLED=true` (default when unset)
- `PRS_PLATFORM_CI_ENABLED=true` (default when unset)
- `PRS_PLATFORM_CI_SCORE_THRESHOLD=<desired floor>`
- `PRS_PLATFORM_CI_FAIL_ON_NOT_READY=true`

Leaving the PRS flags unset keeps the gate enabled. Set a PRS flag explicitly to `false` only when you need to disable that capability.

The helper exits `0` when the change is allowed, `1` when PRS blocks the change, and `2` for transport or auth failures so the pipeline can distinguish a policy block from an infrastructure problem.

---

## Initial Setup

### 1. Create GitHub Environments

```bash
gh api repos/CognitivTrust/platform/environments/PRODUCTION -X PUT
gh api repos/CognitivTrust/platform/environments/DEMO       -X PUT
gh api repos/CognitivTrust/platform/environments/LOCAL-DEV  -X PUT
```

### 2. Set Deployment Infrastructure Secrets

These three secrets must be set **manually** per environment. They are never written to the `.env` file on the VM — they are only used by the CI runner to connect.

```bash
# PRODUCTION
gh secret set GCP_SSH_KEY --env PRODUCTION < path/to/prod-private-key
gh secret set GCP_HOST    --env PRODUCTION --body "prod-vm-ip-or-hostname"
gh secret set GCP_USER    --env PRODUCTION --body "developer"

# DEMO
gh secret set GCP_SSH_KEY --env DEMO < path/to/demo-private-key
gh secret set GCP_HOST    --env DEMO --body "demo-vm-ip-or-hostname"
gh secret set GCP_USER    --env DEMO --body "developer"

# LOCAL-DEV
gh secret set GCP_SSH_KEY --env LOCAL-DEV < path/to/local-dev-private-key
gh secret set GCP_HOST    --env LOCAL-DEV --body "local-dev-ip"
gh secret set GCP_USER    --env LOCAL-DEV --body "developer"
```

### 3. Sync Application Config from .env Files

Use `scripts/gh-env-sync.sh` to push your local `.env` files into GitHub environments. The script fetches the remote environment first, compares values, and **only updates entries that differ** (variables are compared; existing secrets are skipped because GitHub does not expose their values). It prints a table of planned changes (name, type, old value, new value) and asks for confirmation before applying.

```bash
# Preview planned changes (diff table only; nothing is set)
./scripts/gh-env-sync.sh .env.prod  PRODUCTION --repo CognitivTrust/platform --dry-run

# Apply after reviewing the confirmation prompt
./scripts/gh-env-sync.sh .env.prod  PRODUCTION --repo CognitivTrust/platform

# Non-interactive apply (e.g. automation)
./scripts/gh-env-sync.sh .env.prod  PRODUCTION --repo CognitivTrust/platform --yes

# Overwrite secrets that already exist on the remote (values not comparable)
./scripts/gh-env-sync.sh .env.prod  PRODUCTION --repo CognitivTrust/platform --update-existing-secrets
./scripts/gh-env-sync.sh .env.dev   DEMO       --repo CognitivTrust/platform
./scripts/gh-env-sync.sh .env.local LOCAL-DEV  --repo CognitivTrust/platform
```

Which names are treated as secrets is controlled by `scripts/gh-secrets-list.txt`.

### 4. Set Repository-Level Build Secrets

These are used only by the `docker-build` job (baked into images at build time). They are not environment-scoped.

```bash
gh secret set VITE_SENTRY_DSN         --body "https://..."
gh secret set VITE_POSTHOG_API_KEY    --body "phc_..."
gh secret set VITE_POSTHOG_HOST       --body "https://us.i.posthog.com"
gh secret set SLACK_BUILD_WEBHOOK_URL --body "https://hooks.slack.com/..."
gh secret set API_BASE                --body "https://api.cognitivtrust.com"
gh secret set FRONTEND_URL            --body "https://app.cognitivtrust.com"
```

### 5. Grant GHCR Package Access

After the first successful push, grant the `platform` repository **Write** access to each package:

1. Go to `https://github.com/orgs/cognitivtrust/packages/{package}/settings`
2. Under **Manage Actions access**, add `platform` repository with **Write** role
3. Repeat for all 6 packages: `backend`, `frontend`, `mcp-gateway`, `website`, `proxy`, `mkdocs`

---

## Setting Up SSH Keys for a New VM

Every time a new GCP VM is created, you need to generate an SSH key pair and configure both the VM and the GitHub environment.

### Step 1 — Generate a key pair

```bash
ssh-keygen -t ed25519 -C "ci-deploy@cognitivtrust.com" -f ./gcp_ci_key -N ""
# Produces: gcp_ci_key (private) and gcp_ci_key.pub (public)
```

### Step 2 — Add the public key to the VM

**Option A — GCP Console (recommended for GCP VMs):**

1. Go to **Compute Engine → Metadata → SSH Keys** in the GCP Console
2. Click **Edit** and add the content of `gcp_ci_key.pub`
3. GCP automatically writes this key to `~/.ssh/authorized_keys` for the user matching the key comment

!!! warning "Do not edit `~/.ssh/authorized_keys` directly on GCP VMs"
    The GCP guest agent periodically overwrites `authorized_keys` from project/instance metadata. Keys added directly to the file will be lost on the next agent sync. Always use GCP Metadata to manage SSH keys.

**Option B — gcloud CLI:**

```bash
gcloud compute instances add-metadata INSTANCE_NAME \
  --metadata ssh-keys="developer:$(cat gcp_ci_key.pub)" \
  --zone ZONE
```

**Option C — For non-GCP VMs** (the key won't be overwritten):

```bash
ssh-copy-id -i gcp_ci_key.pub developer@VM_IP
# or manually:
cat gcp_ci_key.pub | ssh developer@VM_IP "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

### Step 3 — Verify SSH access

```bash
ssh -i gcp_ci_key developer@VM_IP "echo 'SSH OK — connected as $(whoami)'"
```

### Step 4 — Upload the private key to GitHub

```bash
# For the environment this VM belongs to:
gh secret set GCP_SSH_KEY --env LOCAL-DEV < gcp_ci_key
gh secret set GCP_HOST    --env LOCAL-DEV --body "VM_IP_OR_HOSTNAME"
gh secret set GCP_USER    --env LOCAL-DEV --body "developer"

# Delete the local private key after uploading
rm gcp_ci_key gcp_ci_key.pub
```

### Step 5 — Verify SSH permissions on the VM

```bash
ssh developer@VM_IP "stat ~/.ssh && stat ~/.ssh/authorized_keys"
# Expected:
#   ~/.ssh            → mode 0700 (drwx------)
#   authorized_keys   → mode 0600 (-rw-------)
```

If permissions are wrong:

```bash
ssh developer@VM_IP "chmod 700 ~/.ssh && chmod 600 ~/.ssh/authorized_keys"
```

---

## Adding a New Environment

To add a fourth environment (e.g. `staging`):

1. **Create the GitHub environment:**
   ```bash
   gh api repos/CognitivTrust/platform/environments/STAGING -X PUT
   ```

2. **Set GCP secrets for the new environment:**
   ```bash
   gh secret set GCP_SSH_KEY --env STAGING < staging-key
   gh secret set GCP_HOST    --env STAGING --body "staging-vm-ip"
   gh secret set GCP_USER    --env STAGING --body "developer"
   ```

3. **Sync app config:**
   ```bash
   ./scripts/gh-env-sync.sh .env.staging STAGING --repo CognitivTrust/platform
   ```

4. **Add a branch trigger** to `cicd.yml` `on.push.branches`.

5. **Add a `STAGING_VERSION` line to `deploy/DEPLOY_VERSION`:**
   ```
   STAGING_VERSION=1.0.0
   STAGING_DATE=2026-05-14
   STAGING_DESCRIPTION=initial release
   ```

6. **Add deploy logic to `cicd.yml`** — update `prepare` to detect `staging_version_changed`, then add the deploy job:
   ```yaml
   deploy-staging:
     needs: [prepare, docker-build, test-frontend, test-mcp-gateway]
     if: |
       needs.prepare.outputs.is_staging == 'true' &&
       (needs.prepare.outputs.staging_version_changed == 'true' || github.event_name == 'workflow_dispatch') &&
       needs.docker-build.result == 'success' &&
       needs.test-frontend.result == 'success' &&
       needs.test-mcp-gateway.result == 'success'
     concurrency:
       group: deploy-staging
       cancel-in-progress: false
     uses: ./.github/workflows/deploy-env.yml
     secrets: inherit
     with:
       environment:        STAGING
       image_tag:          ${{ needs.prepare.outputs.image_tag }}
       deploy_version:     ${{ needs.prepare.outputs.staging_version }}
       deploy_branch:      staging-v2
       compose_extra_file: docker-compose.prod.yml
       compose_profiles:   prod
       log_branch_label:   staging-v2
   ```

That's it — all steps, SSH setup, .env generation, rolling deploy, and health check are inherited automatically.

---

## Day-2 Operations

### Adding a new application variable

1. Add to the relevant `.env.*` file
2. Re-run `gh-env-sync.sh` for the target environment
3. The variable auto-appears in `.env` on next deploy — **no `cicd.yml` change needed**

### Adding a new application secret

1. Set the secret in GitHub:
   ```bash
   gh secret set MY_SECRET --env PRODUCTION --body "value"
   gh secret set MY_SECRET --env DEMO       --body "value"
   gh secret set MY_SECRET --env LOCAL-DEV  --body "value"
   ```
2. Add one line to the `env:` block in `deploy-env.yml`:
   ```yaml
   _S_MY_SECRET: ${{ secrets.MY_SECRET }}
   ```
   That's the only file that needs to change, and it covers all environments.

### Updating an existing secret value

```bash
gh secret set JWT_SECRET --env PRODUCTION --body "new-value"
```

No `cicd.yml` or `deploy-env.yml` change needed. The new value is picked up on the next deploy.

### Updating GCP connection details (e.g. new VM IP)

```bash
gh secret set GCP_HOST --env LOCAL-DEV --body "new-ip"
```

---

## Required Secrets Reference

### Per-Environment: Deployment Infrastructure (never written to `.env`)

| Secret | Description |
|--------|-------------|
| `GCP_SSH_KEY` | SSH private key for the deployment VM |
| `GCP_HOST` | VM hostname or IP address |
| `GCP_USER` | SSH username on the VM |

### Per-Environment: Application Secrets (written to `.env`)

| Secret | Description |
|--------|-------------|
| `DATABASE_URL` | Full DSN including password |
| `DB_PASSWORD` | Database password |
| `JWT_SECRET` | JWT signing secret |
| `SESSION_SECRET` | Session cookie secret |
| `ENCRYPTION_KEY` | At-rest encryption key |
| `GH_APP_ID` | GitHub App ID |
| `GH_APP_PRIVATE_KEY` | GitHub App private key (base64-encoded PEM) |
| `GH_APP_WEBHOOK_SECRET` | GitHub App webhook HMAC secret |
| `GH_CLIENT_ID` | GitHub OAuth client ID |
| `GH_CLIENT_SECRET` | GitHub OAuth client secret |
| `GOOGLE_CLIENT_ID` | Google OAuth client ID |
| `GOOGLE_CLIENT_SECRET` | Google OAuth client secret |
| `AZURE_DEVOPS_CLIENT_ID` | Azure DevOps OAuth client ID |
| `AZURE_DEVOPS_CLIENT_SECRET` | Azure DevOps OAuth client secret |
| `AZURE_DEVOPS_TENANT_ID` | Azure DevOps tenant ID |
| `SLACK_CLIENT_ID` | Slack OAuth client ID |
| `SLACK_CLIENT_SECRET` | Slack OAuth client secret |
| `SLACK_SIGNING_SECRET` | Slack request signing secret |
| `SLACK_LEADS_WEBHOOK_URL` | Slack webhook for lead notifications |
| `SLACK_CONTACT_WEBHOOK_URL` | Slack webhook for contact form |
| `ANTHROPIC_API_KEY` | Anthropic Claude API key |
| `SENTRY_DSN` | Backend Sentry DSN |
| `VITE_SENTRY_DSN` | Frontend Sentry DSN |
| `SENTRY_API_TOKEN` | Sentry read-only org token |
| `LOGFIRE_TOKEN` | Logfire write token |
| `LOGFIRE_READ_TOKEN` | Logfire read token |
| `POSTHOG_API_KEY` | PostHog backend API key |
| `VITE_POSTHOG_API_KEY` | PostHog frontend API key |
| `POSTHOG_PROJECT_ID` | PostHog project ID |
| `POSTHOG_PERSONAL_API_KEY` | PostHog personal API key |
| `RABBITMQ_PASS` | RabbitMQ password |
| `RABBITMQ_URL` | Full AMQP URL |
| `REDIS_URL` | Redis URL |
| `SMTP_PASS` | SMTP password |
| `MKDOCS_PASSWORD` | MkDocs basic-auth password |

### Repository-Level: Build-Time Secrets

| Secret | Description |
|--------|-------------|
| `SLACK_BUILD_WEBHOOK_URL` | Slack webhook for `#ci-builds` channel |
| `VITE_SENTRY_DSN` | Frontend Sentry DSN (baked into image) |
| `VITE_POSTHOG_API_KEY` | PostHog frontend key (baked into image) |
| `VITE_POSTHOG_HOST` | PostHog frontend host (baked into image) |
| `API_BASE` | Public API URL (baked into frontend + website) |
| `FRONTEND_URL` | Public app URL (baked into website) |

---

## `.env` Generation at Deploy Time

The remote `.env` is built in three layers by `deploy-env.yml`:

1. **GitHub Variables** — auto-dumped via `toJSON(vars)` using `write-dotenv.py`. Adding a new variable requires no workflow changes.
2. **App secrets** — each secret is declared in `deploy-env.yml` with an `_S_` prefix (e.g. `_S_JWT_SECRET: ${{ secrets.JWT_SECRET }}`). The script strips the prefix and writes `JWT_SECRET=value`. Since this is in one shared file, adding a secret is a one-line change.
3. **Computed values** — `IMAGE_TAG` and `IMAGE_REGISTRY` appended last.

Excluded from `.env` (workflow-only): `GCP_SSH_KEY`, `GCP_HOST`, `GCP_USER`.

---

## Compose Differences Per Environment

| Environment | Compose files | Infrastructure | DB |
|-------------|--------------|----------------|----|
| PRODUCTION | `docker-compose.yml` + `docker-compose.prod.yml` | `redis rabbitmq cloudsql-proxy` | Cloud SQL via proxy |
| DEMO | `docker-compose.yml` + `docker-compose.prod.yml` | `redis rabbitmq cloudsql-proxy` | Cloud SQL via proxy |
| LOCAL-DEV | `docker-compose.yml` + `docker-compose.dev.yml` | `redis rabbitmq postgres` | Local PostgreSQL |

---

## GHCR Image Tags

| Environment | Mutable tags | Versioned tag format |
|-------------|-------------|----------------------|
| PRODUCTION | `latest`, `main-v2` | `YYYYMMDD-HHMMSS-<sha7>` |
| DEMO | `demo`, `develop-v2` | same |
| LOCAL-DEV | `local-dev` | same |
| Preview (`build:` commit) | `<commit-slug>` | same |

---

## Deploy Phase (Zero-Downtime Rolling)

1. Upload `.env` (built from GitHub environment) to VM via SCP — deleted from runner immediately
2. SSH into VM, git-sync to exact branch, login to GHCR, pull images by exact versioned tag
3. Rolling deploy one service at a time:
   ```
   backend → celery-worker → celery-beat → mcp-gateway → frontend → website → proxy
   ```
4. Each service must pass Docker health checks (`--wait --wait-timeout 120`)
5. On failure: auto-rollback to the previous tag from `deploy-history.log`
6. Record successful deploy in `~/platform/deploy-history.log`
   Format: `timestamp | v<version> | image_tag | git_sha | status | branch | registry`
7. Prune old local images (keep last 3 tags per repo, cap BuildKit cache at 5 GB)

---

## Concurrency Protection

Only one deploy per environment runs at a time. Subsequent pushes queue without cancelling in-progress deploys (a cancelled mid-deploy leaves the cluster in a partial state).

| Group | Protects |
|-------|---------|
| `deploy-production` | Production deploy |
| `deploy-demo` | Demo deploy |
| `deploy-local-dev` | Local-dev deploy |

---

## Build-Time Variables (Baked into Images)

| Build arg | Service | Source |
|-----------|---------|--------|
| `VITE_APP_BASE_PATH` | `frontend` | `/` for PRODUCTION/DEMO, `/app/` for LOCAL-DEV/preview |
| `VITE_API_BASE_URL` | `frontend` | `secrets.API_BASE` (repo-level) |
| `VITE_SENTRY_DSN` | `frontend` | `secrets.VITE_SENTRY_DSN` (repo-level) |
| `VITE_SENTRY_ENVIRONMENT` | `frontend` | `production` / `demo` / `local-dev` / `preview` |
| `VITE_POSTHOG_API_KEY` | `frontend` | `secrets.VITE_POSTHOG_API_KEY` (repo-level) |
| `VITE_POSTHOG_HOST` | `frontend` | `secrets.VITE_POSTHOG_HOST` (repo-level) |
| `NEXT_PUBLIC_API_URL` | `website` | `secrets.API_BASE` |
| `NEXT_PUBLIC_PLATFORM_URL` | `website` | `secrets.FRONTEND_URL` |

!!! warning "Changing these requires a new build"
    Updating a repo-level secret does not re-bake existing images. Force a rebuild:
    ```bash
    git commit --allow-empty -m "build: refresh SPA bundle after VITE_* update"
    git push
    ```

---

## Slack Build Notifications

A `notify-slack` job posts a compact summary to `#ci-builds` after every push. The message includes the deploy status for each environment with its version number (e.g. `:rocket: Production v1.3.0`). When no version was bumped the line reads "Tests only — no version bump". Deploy failures turn the bar red. Setup:

1. Create a Slack incoming webhook at [api.slack.com/apps](https://api.slack.com/apps)
2. Set it as repository secret `SLACK_BUILD_WEBHOOK_URL`

---

## Debugging CI Failures

```bash
# View recent runs
gh run list --limit 10

# View logs for a specific run
gh run view <run-id> --log

# Re-run failed jobs only
gh run rerun <run-id> --failed-only

# Check what secrets are set for an environment (names only, not values)
gh secret list --env PRODUCTION

# Check what variables are set
gh variable list --env PRODUCTION
```

---

## See Also

- [Deployment Guide](deployment.md)
- [Troubleshooting & Rollback](troubleshooting.md)
- [Environment Variables](../development/environment-variables.md)
- [Platform Architecture](../platform/architecture.md)
