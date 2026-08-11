# GHCR Package Setup

All Docker images for this project are pushed to the **GitHub Container Registry** (GHCR) under
the `ghcr.io/cognitivtrust/` namespace.  The CI/CD workflow authenticates using the built-in
`GITHUB_TOKEN` — no separate PAT or `GHCR_TOKEN` secret is required.

---

## How `GITHUB_TOKEN` push access works

`GITHUB_TOKEN` can push to a GHCR package **only when** two conditions are met:

1. The workflow declares `permissions: packages: write` (done in `github-actions/workflows/cicd.yml`).
2. The GHCR package is **linked to this repository** (`CognitivTrust/platform`).

Condition 2 is satisfied automatically when an image is pushed with the label:

```
org.opencontainers.image.source=https://github.com/CognitivTrust/platform
```

All CI-built images carry this label via the `labels:` block in the `docker-build` job.

---

## Package inventory

All 15 packages are pre-created, private, and linked to `CognitivTrust/platform`:

| Package | GHCR URL | Visibility |
|---|---|---|
| `backend` | `ghcr.io/cognitivtrust/backend` | private |
| `frontend` | `ghcr.io/cognitivtrust/frontend` | private |
| `mcp-gateway` | `ghcr.io/cognitivtrust/mcp-gateway` | private |
| `website` | `ghcr.io/cognitivtrust/website` | private |
| `proxy` | `ghcr.io/cognitivtrust/proxy` | private |
| `mkdocs` | `ghcr.io/cognitivtrust/mkdocs` | private |
| `brain-api` | `ghcr.io/cognitivtrust/brain-api` | private |
| `brain-assembler` | `ghcr.io/cognitivtrust/brain-assembler` | private |
| `brain-extractor-realtime` | `ghcr.io/cognitivtrust/brain-extractor-realtime` | private |
| `brain-extractor-polling` | `ghcr.io/cognitivtrust/brain-extractor-polling` | private |
| `brain-extractor-generic` | `ghcr.io/cognitivtrust/brain-extractor-generic` | private |
| `brain-linker` | `ghcr.io/cognitivtrust/brain-linker` | private |
| `brain-embedder` | `ghcr.io/cognitivtrust/brain-embedder` | private |
| `brain-learning` | `ghcr.io/cognitivtrust/brain-learning` | private |
| `brain-mcp` | `ghcr.io/cognitivtrust/brain-mcp` | private |

---

## Optional services: brain and mkdocs

The proxy only routes to brain and mkdocs **when the corresponding service is actually running**.
This is controlled by two env vars passed to the proxy container:

| Env var | Default | Controls |
|---|---|---|
| `BRAIN_ENABLED` | `false` | `/brain-api/` location (IP mode), `/brain-api/` alias in platform block (domain mode), `DOMAIN_BRAIN` nip.io auto-domain, brain virtual-host server block |
| `MKDOCS_ENABLED` | `false` | `/mkdocs/` location (IP mode), `/mkdocs/` alias in platform block (domain mode), `DOMAIN_DOCS` nip.io auto-domain, docs virtual-host server block |

### How they are set per environment

| Environment | `brain_enabled` | `mkdocs_enabled` | Compose override |
|---|---|---|---|
| PRODUCTION | `true` | `false` | `docker-compose.prod.yml` |
| DEMO | `true` | `true` | `docker-compose.dev.yml` |
| LOCAL-DEV | `true` | `true` | `docker-compose.dev.yml` |

These flags flow from `cicd.yml` → `deploy-env.yml` (as workflow inputs) → SSH env → `docker-compose.yml` proxy environment → `docker-entrypoint.sh`.

If you enable a service locally, set the flag in your `.env`:

```env
BRAIN_ENABLED=true
MKDOCS_ENABLED=true
```

---

## Adding a new package

When you add a new Docker image to the `docker-build` matrix in `cicd.yml`, the **first push will
fail** with `permission_denied: write_package` unless the package is pre-created.

### Bootstrap a new package (one-time, run locally)

```bash
# 1. Ensure you have write:packages scope on your gh token
gh auth status   # check Token scopes includes 'write:packages'
# If missing:
gh auth refresh --hostname github.com --scopes write:packages,read:packages,delete:packages

# 2. Login Docker to GHCR
gh auth token | docker login ghcr.io -u <your-github-username> --password-stdin

# 3. Push a bootstrap placeholder (replace NEW_PACKAGE_NAME)
docker buildx build \
  --label "org.opencontainers.image.source=https://github.com/CognitivTrust/platform" \
  --label "org.opencontainers.image.description=Bootstrap placeholder" \
  --platform linux/amd64 \
  --tag "ghcr.io/cognitivtrust/NEW_PACKAGE_NAME:bootstrap" \
  --push \
  - <<< "FROM hello-world"

# 4. Verify the link
gh api "orgs/CognitivTrust/packages/container/NEW_PACKAGE_NAME" \
  --jq '{repo: .repository.full_name, vis: .visibility}'
# Expected: {"repo":"CognitivTrust/platform","vis":"private"}
```

After this, the CI workflow will push real images to the package on the next run — no other
changes needed.

---

## Verifying all packages are linked

```bash
for PKG in backend frontend mcp-gateway website proxy mkdocs \
           brain-api brain-assembler brain-extractor-realtime \
           brain-extractor-polling brain-extractor-generic \
           brain-linker brain-embedder brain-learning brain-mcp; do
  REPO=$(gh api "orgs/CognitivTrust/packages/container/${PKG}" \
    --jq '.repository.full_name // "NOT LINKED"' 2>/dev/null)
  printf "  %-35s → %s\n" "$PKG" "$REPO"
done
```

All packages should show `CognitivTrust/platform`.

---

## Troubleshooting

### `permission_denied: write_package` in CI

**Cause:** A new package was added to the `docker-build` matrix but was never bootstrapped.
**Fix:** Follow the [Bootstrap a new package](#bootstrap-a-new-package-one-time-run-locally) steps above.

### Package exists but shows `NOT LINKED`

This can happen if a package was first pushed without the `org.opencontainers.image.source` label.

**Fix:** Re-push the bootstrap image with the label (step 3 above). GitHub picks up the label
and links the package automatically.

### CI pushed successfully but image is not visible in org packages

**Cause:** Package may have been set to `internal` (org-member visible) instead of `private`.
**Fix:** Change visibility in **GitHub → CognitivTrust org → Packages → `<package-name>` →
Package Settings → Change package visibility → Private**.
(The REST API `PATCH /orgs/{org}/packages/container/{name}` requires org-owner token scope.)

---

## Background: why `GITHUB_TOKEN` is preferred over a PAT

| | `GITHUB_TOKEN` | Long-lived PAT |
|---|---|---|
| Expires | Per-job (auto) | Never (risk if leaked) |
| Rotation | Automatic | Manual |
| Scope | Limited to this repo's permissions | Org-wide write access |
| Setup | Zero — built into Actions | Requires secret management |

The only prerequisite is that packages must exist and be linked first (one-time bootstrap above).
