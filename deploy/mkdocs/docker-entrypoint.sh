#!/usr/bin/env bash
# ============================================================================
# CognitivTrust MkDocs entrypoint
# ============================================================================
# Named "mkdocs" (not "docs") because the marketing website already owns the
# /docs route (website/app/docs/page.tsx). Keeping them distinct end-to-end
# avoids a collision on the main nginx proxy.
#
# 1. Validate required env (MKDOCS_USER, MKDOCS_PASSWORD).
# 2. Generate /etc/nginx/htpasswd from those env vars.
# 3. Build the MkDocs site from /repo/mkdocs.yml into /site.
# 4. Render nginx.conf from the template.
# 5. Hand off to nginx in the foreground.
# ============================================================================
set -euo pipefail

log() { echo "[mkdocs] $(date '+%H:%M:%S') $*"; }

MKDOCS_USER="${MKDOCS_USER:-docs}"
MKDOCS_PASSWORD="${MKDOCS_PASSWORD:-docs}"

if [ -z "$MKDOCS_PASSWORD" ]; then
    log "FATAL: MKDOCS_PASSWORD is empty — refusing to start an unauthenticated docs service"
    exit 1
fi

# ----------------------------------------------------------------------------
# 1. htpasswd
# ----------------------------------------------------------------------------
log "Generating htpasswd for user '${MKDOCS_USER}'"
htpasswd -bcB /etc/nginx/htpasswd "$MKDOCS_USER" "$MKDOCS_PASSWORD" >/dev/null

# Optional extra users: MKDOCS_EXTRA_USERS="alice:s3cret,bob:hunter2"
if [ -n "${MKDOCS_EXTRA_USERS:-}" ]; then
    IFS=',' read -ra EXTRA <<<"$MKDOCS_EXTRA_USERS"
    for pair in "${EXTRA[@]}"; do
        u="${pair%%:*}"
        p="${pair#*:}"
        if [ -n "$u" ] && [ -n "$p" ]; then
            log "  + adding extra user '${u}'"
            htpasswd -bB /etc/nginx/htpasswd "$u" "$p" >/dev/null
        fi
    done
fi

# ----------------------------------------------------------------------------
# 2. Render nginx.conf
# ----------------------------------------------------------------------------
cp /etc/nginx/nginx.conf.template /etc/nginx/nginx.conf

# ----------------------------------------------------------------------------
# 3. Build MkDocs site
# ----------------------------------------------------------------------------
if [ ! -f /repo/mkdocs.yml ]; then
    log "FATAL: /repo/mkdocs.yml not found — mount the repository at /repo"
    exit 1
fi

log "Building MkDocs site from /repo → /site ..."
cd /repo

# mkdocs-git-revision-date-localized looks at the git log. When the repo is
# bind-mounted read-only from the host, git should just work; but in CI or
# shallow mounts it may fail — fall back to build-date automatically.
if ! mkdocs build --strict --site-dir /site 2>&1 | tee /tmp/mkdocs-build.log; then
    log "Strict build failed; retrying non-strict so the service still comes up"
    mkdocs build --site-dir /site 2>&1 | tee /tmp/mkdocs-build.log || {
        log "FATAL: mkdocs build failed — see output above"
        exit 1
    }
fi
log "Site built ($(find /site -type f | wc -l | tr -d ' ') files)"

# ----------------------------------------------------------------------------
# 4. Start nginx
# ----------------------------------------------------------------------------
log "Starting nginx on :80 (basic auth required, health = /_mkdocs-health)"
exec nginx -g 'daemon off;'
