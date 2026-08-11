#!/bin/sh
set -e

# ============================================================================
# CognitivTrust Proxy - Docker Entrypoint
# ============================================================================
# Detects domain vs IP mode, generates appropriate certs and nginx config,
# then launches nginx with a background certbot renewal loop.
#
# Optional service flags (default: false):
#   BRAIN_ENABLED=true   — include /brain-api/ proxy locations and DOMAIN_BRAIN
#   MKDOCS_ENABLED=true  — include /mkdocs/ proxy locations and DOMAIN_DOCS
# ============================================================================

CERT_DIR="/etc/nginx/certs"
LETSENCRYPT_DIR="/etc/letsencrypt"
WEBROOT_DIR="/var/www/certbot"
TEMPLATE_DIR="/etc/nginx/templates"
CONF_DIR="/etc/nginx/conf.d"
LOG_DIR="/var/log/nginx"

# Number of days before expiry at which to proactively renew a self-signed cert.
# Set to 0 to only renew when already expired.
CERT_RENEW_BEFORE_DAYS="${CERT_RENEW_BEFORE_DAYS:-30}"

# Set to "true" to skip the IP SAN check (useful when PUBLIC_IP is dynamic/unreliable).
CERT_SKIP_IP_CHECK="${CERT_SKIP_IP_CHECK:-true}"

# Optional service feature flags — off by default.
# Set in docker-compose via BRAIN_ENABLED / MKDOCS_ENABLED env vars.
BRAIN_ENABLED="${BRAIN_ENABLED:-false}"
MKDOCS_ENABLED="${MKDOCS_ENABLED:-false}"

mkdir -p "$CERT_DIR" "$WEBROOT_DIR" "$LOG_DIR" "$CONF_DIR"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
log()  { echo "[proxy] $(date '+%H:%M:%S') $*"; }
die()  { log "FATAL: $*"; exit 1; }

# ---------------------------------------------------------------------------
# Auto-detect public IP if not provided
# ---------------------------------------------------------------------------
if [ -z "${PUBLIC_IP:-}" ]; then
    DETECTED_IP=$(curl -sf --max-time 3 https://ifconfig.me 2>/dev/null || \
                  curl -sf --max-time 3 https://api.ipify.org 2>/dev/null || \
                  curl -sf --max-time 3 https://icanhazip.com 2>/dev/null || \
                  echo "")
    DETECTED_IP=$(echo "$DETECTED_IP" | tr -d '[:space:]')
    if [ -n "$DETECTED_IP" ]; then
        PUBLIC_IP="$DETECTED_IP"
        log "Auto-detected public IP: $PUBLIC_IP"
    else
        PUBLIC_IP="127.0.0.1"
        log "Could not detect public IP, using: $PUBLIC_IP"
    fi
else
    log "Using explicitly configured PUBLIC_IP: $PUBLIC_IP"
fi

# ---------------------------------------------------------------------------
# nip.io subdomain auto-population
# ---------------------------------------------------------------------------
# When PUBLIC_IP is a real public address and no DOMAIN_* vars are explicitly
# set, auto-populate nip.io subdomains so the standard domain-mode code path
# handles certs and routing — no separate logic needed.
#   PUBLIC_IP=34.1.2.3  →  DOMAIN_PLATFORM=app-34.1.2.3.nip.io  etc.
#   PUBLIC_IP=127.x     →  no auto-population; IP-only fallback
NIP_IO_BASE=""
case "${PUBLIC_IP:-}" in
    127.*|::1|"") ;;
    *) NIP_IO_BASE="${PUBLIC_IP}.nip.io" ;;
esac

if [ -n "$NIP_IO_BASE" ] && \
   [ -z "${DOMAIN_WEBSITE:-}" ]  && [ -z "${DOMAIN_PLATFORM:-}" ] && \
   [ -z "${DOMAIN_API:-}" ]      && [ -z "${DOMAIN_MCP:-}" ]      && \
   [ -z "${DOMAIN_BRAIN:-}" ]    && [ -z "${DOMAIN_DOCS:-}" ]; then
    DOMAIN_WEBSITE="www-${NIP_IO_BASE}"
    DOMAIN_PLATFORM="app-${NIP_IO_BASE}"
    DOMAIN_API="api-${NIP_IO_BASE}"
    DOMAIN_MCP="mcp-${NIP_IO_BASE}"
    [ "$BRAIN_ENABLED"  = "true" ] && DOMAIN_BRAIN="brain-${NIP_IO_BASE}" || true
    [ "$MKDOCS_ENABLED" = "true" ] && DOMAIN_DOCS="docs-${NIP_IO_BASE}"  || true
    log "nip.io auto-domains:"
    log "  website  : $DOMAIN_WEBSITE"
    log "  platform : $DOMAIN_PLATFORM"
    log "  api      : $DOMAIN_API"
    log "  mcp      : $DOMAIN_MCP"
    [ "$BRAIN_ENABLED"  = "true" ] && log "  brain    : $DOMAIN_BRAIN" || true
    [ "$MKDOCS_ENABLED" = "true" ] && log "  docs     : $DOMAIN_DOCS"  || true
fi

# ---------------------------------------------------------------------------
# Mode detection
# ---------------------------------------------------------------------------
DOMAIN_MODE="false"

if [ -n "${DOMAIN_WEBSITE:-}" ]  || [ -n "${DOMAIN_PLATFORM:-}" ] || \
   [ -n "${DOMAIN_API:-}" ]      || [ -n "${DOMAIN_MCP:-}" ]      || \
   [ -n "${DOMAIN_BRAIN:-}" ]    || [ -n "${DOMAIN_DOCS:-}" ]; then
    DOMAIN_MODE="true"
fi

log "Mode: $([ "$DOMAIN_MODE" = "true" ] && echo "DOMAIN" || echo "IP-ONLY (loopback/local)")"
log "Public IP: $PUBLIC_IP"

# ---------------------------------------------------------------------------
# Self-signed certificate generation (IP mode or initial bootstrap for domain)
# ---------------------------------------------------------------------------
generate_self_signed() {
    local cert_path="$CERT_DIR/selfsigned.crt"
    local key_path="$CERT_DIR/selfsigned.key"

    if [ -f "$cert_path" ] && [ -f "$key_path" ]; then
        # Check expiry: regenerate only if expired or within the renewal window.
        if ! openssl x509 -checkend "$((CERT_RENEW_BEFORE_DAYS * 86400))" -noout -in "$cert_path" 2>/dev/null; then
            log "Self-signed cert expired or expiring within ${CERT_RENEW_BEFORE_DAYS} days — regenerating..."
        # Check IP SAN: regenerate if the cert's IP no longer matches PUBLIC_IP (unless skipped).
        elif [ "$CERT_SKIP_IP_CHECK" != "true" ] && \
             ! openssl x509 -noout -text -in "$cert_path" 2>/dev/null | grep -q "IP Address:${PUBLIC_IP}"; then
            log "Self-signed cert SAN does not include ${PUBLIC_IP} — regenerating..."
            log "  (Set CERT_SKIP_IP_CHECK=true to disable this check for dynamic-IP environments)"
        else
            local expiry
            expiry=$(openssl x509 -enddate -noout -in "$cert_path" 2>/dev/null | cut -d= -f2)
            log "Self-signed cert is valid — reusing existing certificate (expires: ${expiry})"
            return 0
        fi
    else
        log "No existing self-signed cert found — generating..."
    fi

    # Build Subject Alternative Names dynamically.
    # Always include the raw IP and localhost; add any configured domain names.
    local san="IP:${PUBLIC_IP:-127.0.0.1},DNS:localhost,IP:127.0.0.1"
    for d in ${DOMAIN_WEBSITE:-} ${DOMAIN_PLATFORM:-} ${DOMAIN_API:-} ${DOMAIN_MCP:-}; do
        [ -n "$d" ] && san="${san},DNS:${d}"
    done

    log "Generating self-signed certificate..."
    log "  CN : ${PUBLIC_IP:-localhost}"
    log "  SAN: ${san}"
    openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
        -keyout "$key_path" \
        -out "$cert_path" \
        -subj "/CN=${PUBLIC_IP:-localhost}" \
        -addext "subjectAltName=${san}" \
        2>/dev/null
    chmod 600 "$key_path"
    local expiry
    expiry=$(openssl x509 -enddate -noout -in "$cert_path" 2>/dev/null | cut -d= -f2)
    log "Self-signed certificate generated (expires: ${expiry})"
}

# ---------------------------------------------------------------------------
# Let's Encrypt certificate handling
# ---------------------------------------------------------------------------
obtain_letsencrypt_cert() {
    local domain="$1"
    [ -z "$domain" ] && return 0

    if [ -f "$LETSENCRYPT_DIR/live/$domain/fullchain.pem" ]; then
        log "Let's Encrypt cert exists for $domain"
        return 0
    fi

    log "Requesting Let's Encrypt certificate for $domain ..."

    certbot certonly \
        --webroot \
        --webroot-path "$WEBROOT_DIR" \
        --non-interactive \
        --agree-tos \
        --email "${SSL_EMAIL:-admin@${domain}}" \
        -d "$domain" \
        ${EXTRA_CERTBOT_ARGS:-} \
        2>&1 | while IFS= read -r line; do log "  certbot: $line"; done

    if [ -f "$LETSENCRYPT_DIR/live/$domain/fullchain.pem" ]; then
        log "Certificate obtained for $domain"
        return 0
    else
        log "WARNING: Failed to obtain cert for $domain, falling back to self-signed"
        return 1
    fi
}

# ---------------------------------------------------------------------------
# SSL path resolver - returns cert/key paths for a domain
# ---------------------------------------------------------------------------
ssl_cert_path() {
    local domain="$1"
    if [ -n "$domain" ] && [ -f "$LETSENCRYPT_DIR/live/$domain/fullchain.pem" ]; then
        echo "$LETSENCRYPT_DIR/live/$domain/fullchain.pem"
    else
        echo "$CERT_DIR/selfsigned.crt"
    fi
}

ssl_key_path() {
    local domain="$1"
    if [ -n "$domain" ] && [ -f "$LETSENCRYPT_DIR/live/$domain/privkey.pem" ]; then
        echo "$LETSENCRYPT_DIR/live/$domain/privkey.pem"
    else
        echo "$CERT_DIR/selfsigned.key"
    fi
}

# ---------------------------------------------------------------------------
# Nginx config generation - Domain mode (virtual hosts)
# ---------------------------------------------------------------------------
generate_domain_config() {
    log "Generating domain-mode nginx configuration..."

    # The primary domain is the first configured one (website > platform > api > mcp).
    # Raw-IP / unmatched-host traffic is redirected here.
    local primary_domain="${DOMAIN_WEBSITE:-${DOMAIN_PLATFORM:-${DOMAIN_API:-${DOMAIN_MCP:-}}}}"

    cat > "$CONF_DIR/default.conf" <<'NGINX_PREAMBLE'
resolver 127.0.0.11 valid=10s ipv6=off;
resolver_timeout 5s;

map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}
NGINX_PREAMBLE

    cat >> "$CONF_DIR/default.conf" <<NGINX_HTTP
# HTTP: ACME challenges + redirect to HTTPS.
# Raw-IP requests are redirected directly to the primary domain so the browser
# never has to deal with a self-signed cert before landing on the right host.
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;

    location /.well-known/acme-challenge/ {
        root $WEBROOT_DIR;
    }

    location = /nginx-health {
        access_log off;
        return 200 "healthy\n";
        add_header Content-Type text/plain;
    }

    location / {
        # Redirect raw-IP access directly to the primary domain (avoids cert warning).
        if (\$host = "${PUBLIC_IP}") {
            return 301 https://${primary_domain}\$request_uri;
        }
        return 301 https://\$host\$request_uri;
    }
}
NGINX_HTTP

    # Per-service HTTPS server blocks (none claim default_server; the catch-all below does).
    generate_domain_server_block "$DOMAIN_WEBSITE"  "website:3000"     "website"
    generate_domain_server_block "$DOMAIN_PLATFORM" "frontend:80"      "platform"
    generate_domain_server_block "$DOMAIN_API"      "backend:8000"     "api"
    generate_domain_server_block "$DOMAIN_MCP"      "mcp-gateway:7001" "mcp"
    [ "$BRAIN_ENABLED"  = "true" ] && generate_domain_server_block "$DOMAIN_BRAIN" "brain-api:8080" "brain"
    [ "$MKDOCS_ENABLED" = "true" ] && generate_domain_server_block "$DOMAIN_DOCS"  "mkdocs:80"      "docs"

    # Catch-all HTTPS server: handles raw-IP access and any unmatched SNI.
    # Uses the self-signed cert (which covers the IP in its SAN).
    # Redirects to the primary domain so users land on the correct trusted cert.
    if [ -n "$primary_domain" ]; then
        cat >> "$CONF_DIR/default.conf" <<NGINX_CATCHALL

# Catch-all: raw IP / unmatched host → redirect to primary domain
server {
    listen 443 ssl default_server;
    listen [::]:443 ssl default_server;
    http2 on;
    server_name _;

    ssl_certificate     $CERT_DIR/selfsigned.crt;
    ssl_certificate_key $CERT_DIR/selfsigned.key;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305;
    ssl_prefer_server_ciphers off;

    return 301 https://${primary_domain}\$request_uri;
}
NGINX_CATCHALL
    fi
}

generate_domain_server_block() {
    local domain="$1"
    local upstream="$2"
    local label="$3"

    [ -z "$domain" ] && return 0

    local cert
    local key
    cert=$(ssl_cert_path "$domain")
    key=$(ssl_key_path "$domain")

    local extra_ssl=""
    if echo "$cert" | grep -q "letsencrypt"; then
        extra_ssl="
    ssl_stapling on;
    ssl_stapling_verify on;"
    fi

    # Service-specific proxy settings
    local proxy_extras=""
    local extra_locations=""

    case "$label" in
        api)
            proxy_extras="
        proxy_read_timeout 900s;
        proxy_connect_timeout 60s;
        proxy_send_timeout 900s;
        client_max_body_size 100M;"
            extra_locations="
    location = /health {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header Connection \"\";
        access_log off;
    }

    location /v1/sse {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Connection \"\";
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
        chunked_transfer_encoding off;
    }"
            ;;
        mcp)
            proxy_extras="
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;"
            extra_locations="
    location /sse {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Connection \"\";
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_cache off;
        chunked_transfer_encoding off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        add_header Cache-Control \"no-cache\" always;
        add_header X-Accel-Buffering \"no\" always;
    }

    location /messages {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        add_header Cache-Control \"no-cache\" always;
        add_header X-Accel-Buffering \"no\" always;
    }

    location /health {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend/health;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_buffering off;
        access_log off;
    }"
            ;;
        website)
            extra_locations="
    location /_next/static/ {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Connection \"\";
        expires 1y;
        add_header Cache-Control \"public, immutable\";
    }

    location /_next/image {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        add_header Cache-Control \"public, max-age=86400\";
    }"
            ;;
        platform)
            extra_locations="
    # In domain mode the frontend is built with base=\"/\" so assets are at /assets/...
    # and SPA routes are at root — the catch-all location / handles everything."
            if [ "$BRAIN_ENABLED" = "true" ]; then
                extra_locations="${extra_locations}
    # /brain-api/ path alias (BRAIN_ENABLED=true) — also has its own subdomain (DOMAIN_BRAIN).
    location /brain-api/ {
        set \$brain_backend \"brain-api:8080\";
        rewrite ^/brain-api(/.*)$ \$1 break;
        proxy_pass http://\$brain_backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Connection \"\";
        proxy_read_timeout 120s;
        proxy_connect_timeout 10s;
        proxy_send_timeout 120s;
        client_max_body_size 10M;
    }

    location = /brain-api {
        return 301 /brain-api/;
    }"
            fi
            if [ "$MKDOCS_ENABLED" = "true" ]; then
                extra_locations="${extra_locations}
    # /mkdocs/ path alias (MKDOCS_ENABLED=true) — also has its own subdomain (DOMAIN_DOCS).
    location /mkdocs/ {
        set \$mkdocs_backend \"mkdocs:80\";
        rewrite ^/mkdocs(/.*)$ \$1 break;
        proxy_pass http://\$mkdocs_backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Connection \"\";
        proxy_set_header Authorization \$http_authorization;
        proxy_pass_header Authorization;
        proxy_redirect http://\$mkdocs_backend/ /mkdocs/;
    }

    location = /mkdocs {
        return 301 /mkdocs/;
    }"
            fi
            ;;
        brain)
            proxy_extras="
        proxy_read_timeout 120s;
        proxy_connect_timeout 10s;
        proxy_send_timeout 120s;
        client_max_body_size 10M;"
            extra_locations="
    location = /health {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend/health;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header Connection \"\";
        access_log off;
    }"
            ;;
        docs)
            # mkdocs uses HTTP basic-auth internally — pass Authorization header through.
            proxy_extras="
        proxy_set_header Authorization \$http_authorization;
        proxy_pass_header Authorization;"
            extra_locations="
    location = /health {
        set \$backend \"$upstream\";
        proxy_pass http://\$backend/_mkdocs-health;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_buffering off;
        access_log off;
    }"
            ;;
    esac

    cat >> "$CONF_DIR/default.conf" <<NGINX_SSL

# --- ${label} (${domain}) ---
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ${domain};

    ssl_certificate     ${cert};
    ssl_certificate_key ${key};
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305;
    ssl_prefer_server_ciphers off;
    ssl_session_cache   shared:SSL_${label}:10m;
    ssl_session_timeout 1d;
    ssl_session_tickets off;${extra_ssl}

    add_header Strict-Transport-Security "max-age=63072000; includeSubDomains; preload" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-XSS-Protection "1; mode=block" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header Content-Security-Policy "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; img-src 'self' data: blob: https:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self' https: wss:; worker-src 'self' blob:; manifest-src 'self'; upgrade-insecure-requests" always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=(), magnetometer=(), gyroscope=(), accelerometer=(), interest-cohort=()" always;

    gzip on;
    gzip_vary on;
    gzip_min_length 1024;
    gzip_types text/plain text/css text/xml text/javascript application/javascript application/json application/xml image/svg+xml;

    client_max_body_size 100M;
${extra_locations}
    location / {
        set \$backend "${upstream}";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$connection_upgrade;${proxy_extras}
    }
}
NGINX_SSL
}

# ---------------------------------------------------------------------------
# Nginx config generation - IP mode (path-based routing, loopback/local only)
# ---------------------------------------------------------------------------
# This path is only reached when PUBLIC_IP is loopback (127.x) or undetectable,
# meaning nip.io subdomains cannot be used.  A self-signed cert is always used.
generate_ip_config() {
    log "Generating IP-mode nginx configuration (loopback/local — self-signed cert)..."

    local cert
    local key
    cert=$(ssl_cert_path "")
    key=$(ssl_key_path "")

    cat > "$CONF_DIR/default.conf" <<NGINX_IP
resolver 127.0.0.11 valid=10s ipv6=off;
resolver_timeout 5s;

map \$http_upgrade \$connection_upgrade {
    default upgrade;
    ''      close;
}

# HTTP -> HTTPS redirect
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;

    location = /nginx-health {
        access_log off;
        return 200 "healthy\n";
        add_header Content-Type text/plain;
    }

    location /.well-known/acme-challenge/ {
        root $WEBROOT_DIR;
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}

# HTTPS server - path-based routing
server {
    listen 443 ssl default_server;
    listen [::]:443 ssl default_server;
    http2 on;
    server_name _;

    ssl_certificate     ${cert};
    ssl_certificate_key ${key};
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305;
    ssl_prefer_server_ciphers off;
    ssl_session_cache   shared:SSL:10m;
    ssl_session_timeout 1d;
    ssl_session_tickets off;

    add_header Strict-Transport-Security "max-age=63072000; includeSubDomains; preload" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-XSS-Protection "1; mode=block" always;
    add_header Referrer-Policy "strict-origin-when-cross-origin" always;
    add_header Content-Security-Policy "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'self'; img-src 'self' data: blob: https:; font-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self' https: wss:; worker-src 'self' blob:; manifest-src 'self'; upgrade-insecure-requests" always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=(), magnetometer=(), gyroscope=(), accelerometer=(), interest-cohort=()" always;

    gzip on;
    gzip_vary on;
    gzip_min_length 1024;
    gzip_types text/plain text/css text/xml text/javascript application/javascript application/json application/xml image/svg+xml;

    client_max_body_size 100M;

    # =========================================================================
    # Health checks
    # =========================================================================
    location = /nginx-health {
        access_log off;
        return 200 "healthy\n";
        add_header Content-Type text/plain;
    }

    location = /health/website {
        set \$backend "website:3000";
        proxy_pass http://\$backend/;
        proxy_http_version 1.1;
        access_log off;
    }

    location = /health/frontend {
        set \$backend "frontend:80";
        proxy_pass http://\$backend/;
        proxy_http_version 1.1;
        access_log off;
    }

    location = /health/backend {
        set \$backend "backend:8000";
        proxy_pass http://\$backend/health;
        proxy_http_version 1.1;
        access_log off;
    }

    location = /health/mcp {
        set \$backend "mcp-gateway:7001";
        proxy_pass http://\$backend/health;
        proxy_http_version 1.1;
        access_log off;
    }

    # =========================================================================
    # Marketing Website (default at root)
    # =========================================================================
    location /_next/static/ {
        set \$backend "website:3000";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        expires 1y;
        add_header Cache-Control "public, immutable";
    }

    location / {
        set \$backend "website:3000";
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$http_host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Connection "";
        proxy_redirect http://website:3000/ /;
        proxy_redirect http://\$host:3000/ /;
        proxy_connect_timeout 10s;
        proxy_read_timeout 30s;
    }

    # =========================================================================
    # Platform App - /app/
    # =========================================================================
    # Vite builds with base="/app", so all asset URLs are /app/assets/*.
    # The rewrite strips /app and forwards to frontend:80.
    # =========================================================================
    location /app/ {
        set \$backend "frontend:80";
        rewrite ^/app(/.*)$ \$1 break;
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$connection_upgrade;
    }

    location = /app {
        return 301 /app/;
    }

    # =========================================================================
    # Backend API - /api/
    # =========================================================================
    location /api/ {
        set \$backend "backend:8000";
        rewrite ^/api(/.*)$ \$1 break;
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Connection "";
        proxy_read_timeout 900s;
        proxy_connect_timeout 60s;
        proxy_send_timeout 900s;
    }

    location = /api {
        return 301 /api/;
    }

    # =========================================================================
    # MCP Gateway - /mcp/
    # =========================================================================
    location /mcp/ {
        set \$backend "mcp-gateway:7001";
        rewrite ^/mcp/.*$ /mcp break;
        proxy_pass http://\$backend;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$connection_upgrade;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }

    location = /mcp {
        set \$backend "mcp-gateway:7001";
        proxy_pass http://\$backend/mcp;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$connection_upgrade;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }
NGINX_IP

    # =========================================================================
    # Brain API - /brain-api/ (only when BRAIN_ENABLED=true)
    # Proxies frontend brain UI calls to brain-api:8080.
    # Set VITE_BRAIN_API_URL=/brain-api in .env to use this route.
    # =========================================================================
    if [ "$BRAIN_ENABLED" = "true" ]; then
        log "IP mode: enabling /brain-api/ proxy location"
        cat >> "$CONF_DIR/default.conf" <<'NGINX_BRAIN'

    location /brain-api/ {
        set $backend "brain-api:8080";
        rewrite ^/brain-api(/.*)$ $1 break;
        proxy_pass http://$backend;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";
        proxy_read_timeout 120s;
        proxy_connect_timeout 10s;
        proxy_send_timeout 120s;
        client_max_body_size 10M;
    }

    location = /brain-api {
        return 301 /brain-api/;
    }
NGINX_BRAIN
    fi

    # =========================================================================
    # MkDocs Internal Docs - /mkdocs/ (only when MKDOCS_ENABLED=true)
    # =========================================================================
    # Named "mkdocs" (not "docs") to avoid colliding with the marketing
    # website's /docs route. Basic auth is handled by the mkdocs container's
    # own nginx — the 401 challenge is forwarded to the browser transparently.
    if [ "$MKDOCS_ENABLED" = "true" ]; then
        log "IP mode: enabling /mkdocs/ proxy location"
        cat >> "$CONF_DIR/default.conf" <<'NGINX_MKDOCS'

    location /mkdocs/ {
        set $backend "mkdocs:80";
        rewrite ^/mkdocs(/.*)$ $1 break;
        proxy_pass http://$backend;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection "";
        # Forward Authorization so basic-auth credentials reach the mkdocs htpasswd check.
        proxy_set_header Authorization $http_authorization;
        proxy_pass_header Authorization;
        proxy_redirect http://$backend/ /mkdocs/;
    }

    location = /mkdocs {
        return 301 /mkdocs/;
    }
NGINX_MKDOCS
    fi

    # Close the HTTPS server block opened by NGINX_IP above.
    printf '}\n' >> "$CONF_DIR/default.conf"
}

# ---------------------------------------------------------------------------
# Background certbot renewal loop
# ---------------------------------------------------------------------------
start_renewal_loop() {
    # Only run when there are Let's Encrypt certs to renew (domain mode).
    if [ "$DOMAIN_MODE" != "true" ]; then
        return 0
    fi

    log "Starting certificate renewal loop (every 12h)..."
    while true; do
        sleep 43200  # 12 hours
        log "Running certbot renew..."
        certbot renew --webroot --webroot-path "$WEBROOT_DIR" --quiet \
            --deploy-hook "nginx -s reload" 2>&1 | while IFS= read -r line; do
                log "  certbot: $line"
            done
        log "Renewal check complete"
    done &
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
main() {
    log "============================================"
    log "  CognitivTrust Proxy Starting"
    log "============================================"

    # Always generate self-signed as a fallback (for initial HTTPS before LE kicks in)
    generate_self_signed

    if [ "$DOMAIN_MODE" = "true" ]; then
        # Phase 1: Generate config with self-signed certs for initial boot
        generate_domain_config

        # Phase 2: Start nginx in background for ACME webroot validation
        log "Starting nginx for initial ACME validation..."
        nginx -g "daemon on;"
        sleep 2

        # Phase 3: Obtain Let's Encrypt certs for each configured domain
        local certs_changed="false"
        for varname in DOMAIN_WEBSITE DOMAIN_PLATFORM DOMAIN_API DOMAIN_MCP DOMAIN_BRAIN DOMAIN_DOCS; do
            eval "domain=\${${varname}:-}"
            if [ -n "$domain" ]; then
                if obtain_letsencrypt_cert "$domain"; then
                    certs_changed="true"
                fi
            fi
        done

        # Phase 4: Regenerate config with real certs and reload
        if [ "$certs_changed" = "true" ]; then
            log "Regenerating config with Let's Encrypt certificates..."
            generate_domain_config
            nginx -s reload
            log "Nginx reloaded with production certificates"
        fi

        # Stop the background nginx (will restart in foreground below)
        nginx -s quit 2>/dev/null || true
        sleep 1

        # Start renewal loop
        start_renewal_loop
    else
        # IP-only fallback: loopback / no public IP — self-signed cert, path routing.
        generate_ip_config
    fi

    log "Starting nginx in foreground..."
    exec nginx -g "daemon off;"
}

main "$@"
