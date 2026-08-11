---
title: Running the MkDocs site locally (authenticated)
tags: [development, mkdocs, authentication, docker]
---

# Running the MkDocs site locally (authenticated)

The documentation you are reading is rendered by **MkDocs Material**. For the
local dev stack it runs as a self-contained service — named **`mkdocs`** — in
`docker-compose.dev.yml`. The service builds the site from the repo on
container start and serves it behind **HTTP basic auth** on port `8001`.

> Why the name "mkdocs" and not "docs"?
> The marketing website already owns the `/docs` route
> (`website/app/docs/page.tsx`). Calling the internal docs service `mkdocs`
> end-to-end — service, image, env vars, health path, proxy route — keeps
> the two from colliding if they ever share the main nginx proxy.

> MkDocs itself has no native auth. The standard way to put auth in front of a
> static MkDocs site is exactly what we do here: reverse-proxy with nginx +
> `auth_basic`. The service image bundles both `mkdocs build` and `nginx` so
> it is truly standalone.

---

## 1 — Quick start

```bash
# 1. Pick credentials (or accept the defaults docs/docs for throwaway local runs)
echo "MKDOCS_USER=docs"            >> .env
echo "MKDOCS_PASSWORD=<pick-one>"  >> .env
# Optional: additional users (comma-separated, user:password pairs)
echo 'MKDOCS_EXTRA_USERS=alice:s3cret,bob:hunter2' >> .env

# 2. Build and start the service
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build mkdocs

# 3. Open the site
open http://localhost:8001/
```

The browser will prompt for the basic-auth credentials from `.env`.

---

## 2 — Updating the docs

The repo is bind-mounted at `/repo` read-only inside the container. Edits to
`docs/**` or `mkdocs.yml` on the host are not hot-reloaded automatically, but
a restart rebuilds the site in a few seconds:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml restart mkdocs
```

On container start the entrypoint:

1. Generates `/etc/nginx/htpasswd` from `MKDOCS_USER` / `MKDOCS_PASSWORD` (and
   any `MKDOCS_EXTRA_USERS`).
2. Runs `mkdocs build --strict` from `/repo` into `/site`. On strict-mode
   failures it retries non-strict so the container still comes up.
3. Starts nginx in the foreground.

---

## 3 — Environment variables

| Variable             | Required | Default   | Purpose                                                       |
| -------------------- | -------- | --------- | ------------------------------------------------------------- |
| `MKDOCS_USER`        | no       | `docs`    | Primary basic-auth username.                                  |
| `MKDOCS_PASSWORD`    | **yes**  | `docs`    | Primary basic-auth password. The entrypoint refuses to start if this is empty. Change the default before sharing the URL with anyone. |
| `MKDOCS_EXTRA_USERS` | no       | *(empty)* | Comma-separated extra logins: `alice:pw1,bob:pw2`.            |
| `MKDOCS_PORT`        | no       | `8001`    | Host port to publish nginx:80 on.                             |

All credentials are stored in an in-container `htpasswd` file (bcrypt —
`htpasswd -B`). They are rotated simply by changing the env and restarting
the service.

---

## 4 — Serving the docs behind the main proxy (optional)

By default the docs are reachable at `http://localhost:8001/` and are **not**
routed through the main `proxy` container. If you want them served alongside
the rest of the stack, mount them at **`/mkdocs/`** (not `/docs/` — that path
belongs to the marketing website). Add this location block to
`deploy/proxy/docker-entrypoint.sh` (IP-mode block) and rebuild the proxy:

```nginx
location /mkdocs/ {
    set $backend "mkdocs:80";
    rewrite ^/mkdocs(/.*)$ $1 break;
    proxy_pass http://$backend;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location = /mkdocs { return 301 /mkdocs/; }
```

The basic-auth challenge will be forwarded end-to-end, so `https://localhost/mkdocs/`
will still prompt for credentials.

> If you later want SSO instead of basic auth, drop `oauth2-proxy` in front
> of the `mkdocs` service and have it validate against your OIDC provider. The
> compose service stays the same; only the auth layer changes.

---

## 5 — Production considerations

For production hosting of these docs (e.g. on a VM or cluster):

- **Always** set a strong `MKDOCS_PASSWORD` — never ship with the default.
- Front the service with TLS (either via the existing `proxy` or a managed
  load balancer). Basic auth over plain HTTP is not acceptable beyond
  `localhost`.
- Consider replacing basic auth with `oauth2-proxy` or a SaaS SSO gateway
  (Cloudflare Access, Tailscale, Pomerium). The mkdocs service is a drop-in
  static backend behind any of them.
- The image is stateless — store nothing in the container. Rebuild it for
  every docs release.

---

## 6 — Troubleshooting

| Symptom                                              | Likely cause and fix                                                                                               |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `docker compose ... up` prints *"FATAL: MKDOCS_PASSWORD is empty"* | Set `MKDOCS_PASSWORD` in `.env` and re-run. The entrypoint fails fast on empty passwords by design.         |
| Prompt accepts password but returns 403              | Browser cached a previous credential — open an incognito window, or clear site data for `localhost:8001`.          |
| 404 on a page that exists in `docs/`                 | The page was added after the last restart. Run `docker compose ... restart mkdocs`.                                |
| `mkdocs build` errors listed during start-up         | The entrypoint retries non-strict so the service still comes up. Tail `docker logs mkdocs` for the full error list.|
| Git revision date is missing on pages                | The repo mount is shallow or lacks `.git`. Either make the working tree a full clone, or remove the plugin.        |
| Healthcheck fails with 401                           | The health endpoint is `/_mkdocs-health` (unauthenticated). If you changed the template, make sure it's still there. |

---

---

## Publishing to GitHub Pages

This section covers deploying the docs as a free static site on GitHub Pages.

**Result:** A fully searchable, dark/light-mode documentation site at `https://your-org.github.io/platform`.

### Step 1 — Install MkDocs and Plugins

```bash
python -m venv .venv-docs
source .venv-docs/bin/activate

pip install \
  mkdocs-material \
  mkdocs-git-revision-date-localized-plugin

# Save for CI reproducibility
pip freeze > docs-requirements.txt
```

### Step 2 — Verify the Configuration

In `mkdocs.yml`, update `site_url` to your actual GitHub Pages URL:

```yaml
site_url: https://your-org.github.io/platform
repo_url: https://github.com/your-org/platform
```

Create the `docs/tags.md` stub (required by the tags plugin):

```bash
cat > docs/tags.md << 'EOF'
---
title: Tags Index
---

# Tags

EOF
```

### Step 3 — Preview Locally

```bash
source .venv-docs/bin/activate
mkdocs serve
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Hot-reloads on any Markdown change.

> If the backend is also running on port 8000, use `mkdocs serve --dev-addr 127.0.0.1:8001`.

### Step 4 — Deploy to GitHub Pages (Manual)

```bash
source .venv-docs/bin/activate
mkdocs gh-deploy --force
```

This builds the static site to `site/`, commits it to the `gh-pages` branch, and pushes to GitHub. The site goes live at `https://your-org.github.io/platform`.

> **First-time setup:** Go to **GitHub repo → Settings → Pages → Source** and select **Deploy from branch: `gh-pages` / `/ (root)`**.

### Step 5 — Automate with GitHub Actions

Create `.github/workflows/docs.yml`:

```yaml
name: Deploy Docs

on:
  push:
    branches:
      - main
    paths:
      - 'docs/**'
      - 'mkdocs.yml'
      - 'docs-requirements.txt'

permissions:
  contents: write

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0            # required for git-revision-date-localized

      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
          cache: pip
          cache-dependency-path: docs-requirements.txt

      - run: pip install -r docs-requirements.txt

      - run: mkdocs gh-deploy --force
        env:
          GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

### Troubleshooting GitHub Pages

| Issue | Fix |
|-------|-----|
| `mkdocs build` nav error | Run `mkdocs build --strict 2>&1 \| grep WARNING` to find broken links |
| `tags.md` not found | `echo -e "---\ntitle: Tags\n---\n\n# Tags\n" > docs/tags.md` |
| GitHub Actions permission denied | Repo → Settings → Actions → General → set **Read and write permissions** |
| `git-revision-date-localized` shows wrong dates | Workflow must use `fetch-depth: 0` in checkout step |

### Cost Summary

| Component | Cost |
|-----------|------|
| MkDocs Material (open source) | Free |
| GitHub Pages | Free |
| GitHub Actions (public repos) | Unlimited |
| Custom domain SSL | Free (Let's Encrypt via GitHub Pages) |

---

## See Also

- [Environment Variables](environment-variables.md)
- [MkDocs Material documentation](https://squidfunk.github.io/mkdocs-material/)
- [GitHub Pages documentation](https://docs.github.com/en/pages)
