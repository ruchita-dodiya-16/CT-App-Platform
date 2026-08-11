# ============================================================================
# CognitivTrust MkDocs — Authenticated internal documentation site
# ============================================================================
# NOTE on naming: the marketing website already owns the /docs route
# (website/app/docs/page.tsx), so this internal docs stack is named
# "mkdocs" end-to-end (service, image, env vars, proxy path) to avoid a
# collision on the main nginx proxy.
#
# Single image that:
#   1. Installs mkdocs-material + the plugins referenced in mkdocs.yml
#   2. Installs nginx + apache2-utils (for htpasswd)
#   3. At container start: rebuilds the site and generates an htpasswd file
#      from MKDOCS_USER / MKDOCS_PASSWORD, then serves it behind basic auth
#
# Based on python:3.12-slim (Debian) to match the backend image. This avoids:
#   * re-pulling a second base image (python:3.12-slim is already cached)
#   * Alpine/musl wheel gaps for pymdown-extensions / watchdog / regex which
#     otherwise trigger a slow source-compile path.
# ============================================================================

FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# System deps:
#   nginx            serve the built site
#   apache2-utils    htpasswd
#   git              mkdocs-git-revision-date-localized plugin
#   tini             proper PID 1 / signal forwarding
#   curl, ca-certs   healthcheck + HTTPS during pip install
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        nginx \
        apache2-utils \
        git \
        tini \
        curl \
        ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /site /var/log/nginx /var/lib/nginx \
 && rm -f /etc/nginx/sites-enabled/default /etc/nginx/conf.d/default.conf

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Nginx config template (rendered by entrypoint) + entrypoint.
COPY nginx.conf.template /etc/nginx/nginx.conf.template
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# The repo (mkdocs.yml + docs/) is bind-mounted at runtime at /repo so docs
# changes do not require an image rebuild. We still chdir into /repo and
# write the built site to /site which nginx serves.
WORKDIR /repo

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -sf http://127.0.0.1/_mkdocs-health >/dev/null || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/docker-entrypoint.sh"]
