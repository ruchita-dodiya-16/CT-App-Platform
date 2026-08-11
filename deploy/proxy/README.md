# CognitivTrust Proxy Service

Standalone reverse proxy that handles **all** incoming traffic, manages TLS certificates, and routes requests to internal services over Docker networking.

## Architecture

```
Internet
   │
   ├── :80  ─┐
   └── :443 ─┤
              ▼
         ┌─────────┐
         │  proxy   │  (nginx + certbot)
         └────┬─────┘
              │  Docker internal network (appnet)
    ┌─────────┼────────────┬──────────────┐
    ▼         ▼            ▼              ▼
 website   frontend     backend       mcp-gateway
 :3000     :80          :8000         :7001
```

**Only ports 80 and 443 are exposed to the host.** All other services communicate exclusively over the `appnet` Docker network.

## Quick Start

### IP Mode (no domain)

```bash
# Generates self-signed cert, path-based routing
docker compose up -d
```

Access via raw IP:

- `https://<PUBLIC_IP>/` — Marketing website
- `https://<PUBLIC_IP>/app/` — Platform app
- `https://<PUBLIC_IP>/api/` — Backend API
- `https://<PUBLIC_IP>/mcp/` — MCP Gateway

Access via nip.io (when `PUBLIC_IP` is a public address and `SSL_EMAIL` is set, a Let's Encrypt cert is auto-requested for `<PUBLIC_IP>.nip.io`):

- `https://<PUBLIC_IP>.nip.io/`
- `https://<PUBLIC_IP>.nip.io/app/`
- `https://<PUBLIC_IP>.nip.io/api/`
- `https://<PUBLIC_IP>.nip.io/mcp/`

### Domain Mode

Add to your `.env`:

```bash
DOMAIN_WEBSITE=example.com
DOMAIN_PLATFORM=app.example.com
DOMAIN_API=api.example.com
DOMAIN_MCP=mcp.example.com
SSL_EMAIL=admin@example.com
```

```bash
docker compose up -d
```

Access:

- `https://example.com` — Marketing website
- `https://app.example.com` — Platform app
- `https://api.example.com` — Backend API
- `https://mcp.example.com` — MCP Gateway

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `DOMAIN_WEBSITE` | — | Domain for the marketing website (`website:3000`) |
| `DOMAIN_PLATFORM` | — | Domain for the platform SPA (`frontend:80`) |
| `DOMAIN_API` | — | Domain for the backend API (`backend:8000`) |
| `DOMAIN_MCP` | — | Domain for the MCP gateway (`mcp-gateway:7001`) |
| `DOMAIN_BRAIN` | — | Domain for the Brain API (`brain-api:8080`) — requires `BRAIN_ENABLED=true` |
| `DOMAIN_DOCS` | — | Domain for internal MkDocs (`mkdocs:80`) — requires `MKDOCS_ENABLED=true` |
| `SSL_EMAIL` | — | Email for Let's Encrypt registration |
| `PUBLIC_IP` | `127.0.0.1` | Server public IP; used for self-signed cert SAN and nip.io subdomain auto-population |
| `CERT_RENEW_BEFORE_DAYS` | `30` | Days before expiry at which to regenerate the self-signed cert |
| `CERT_SKIP_IP_CHECK` | `true` | Skip IP SAN check on existing self-signed cert (useful for dynamic IPs) |
| `BRAIN_ENABLED` | `false` | When `true`: enables `/brain-api/` proxy location, `DOMAIN_BRAIN` nip.io auto-domain, and brain virtual-host block. Set only when `brain-api` is running. |
| `MKDOCS_ENABLED` | `false` | When `true`: enables `/mkdocs/` proxy location, `DOMAIN_DOCS` nip.io auto-domain, and docs virtual-host block. Set only when `mkdocs` is running. |

## How It Works

### Startup Sequence

1. **nip.io auto-population** — When `PUBLIC_IP` is a real public address and all `DOMAIN_*` vars are empty, the proxy automatically sets one subdomain per service: `www-`, `app-`, `api-`, `mcp-` + `<IP>.nip.io`. `brain-` and `docs-` subdomains are only auto-populated when `BRAIN_ENABLED=true` and `MKDOCS_ENABLED=true` respectively, enabling domain mode without any manual configuration.
2. **Self-signed cert generated** — Always created as a fallback so HTTPS works immediately. The cert SAN covers `IP:<PUBLIC_IP>`, all configured `DOMAIN_*` names, `DNS:localhost`, and `IP:127.0.0.1`.
3. **Mode detection** — If any `DOMAIN_*` variable is set (including auto-populated nip.io ones), switches to domain mode; otherwise IP-only mode (loopback/local).
4. **Config generation** — Nginx config is dynamically generated. In domain mode: one virtual-host server block per domain plus a catch-all `default_server` that redirects raw-IP access to the primary domain.
5. **Let's Encrypt** (domain mode with `SSL_EMAIL` set):
   - Nginx starts temporarily with self-signed certs to serve the ACME webroot challenge.
   - Certbot requests a cert for each configured domain via HTTP-01 webroot challenge.
   - Config is regenerated with the real certs; nginx reloads.
6. **Renewal loop** — Background process runs `certbot renew` every 12 hours (domain mode only).

### Certificate Storage

All certificate data is stored in bind-mount volumes that survive `docker compose down`:

```
volumes/proxy/
├── certs/              # Self-signed certificate (selfsigned.crt / selfsigned.key)
├── letsencrypt/        # Let's Encrypt certificates + renewal configs
├── certbot-webroot/    # ACME challenge files
└── logs/               # Nginx access + error logs
```

### Routing

**Domain mode** — Each domain gets its own HTTPS `server {}` block with service-specific optimisations:

| Domain | Backend | Special handling | Requires |
|---|---|---|---|
| `DOMAIN_WEBSITE` | `website:3000` | Next.js static caching, gzip | always |
| `DOMAIN_PLATFORM` | `frontend:80` | Vite asset caching, WebSocket support | always |
| `DOMAIN_API` | `backend:8000` | 900s timeouts, 100MB uploads, SSE | always |
| `DOMAIN_MCP` | `mcp-gateway:7001` | 3600s timeouts, no buffering, SSE | always |
| `DOMAIN_BRAIN` | `brain-api:8080` | 120s timeouts, 10MB uploads | `BRAIN_ENABLED=true` |
| `DOMAIN_DOCS` | `mkdocs:80` | Basic-auth passthrough | `MKDOCS_ENABLED=true` |

The platform (`DOMAIN_PLATFORM`) block also includes path aliases `/brain-api/` and `/mkdocs/` when `BRAIN_ENABLED=true` and `MKDOCS_ENABLED=true` respectively.

**IP mode** — Single server block with path-based routing:

| Path | Backend | Requires |
|---|---|---|
| `/` | `website:3000` | always |
| `/app/` | `frontend:80` | always |
| `/api/` | `backend:8000` | always |
| `/mcp` | `mcp-gateway:7001` | always |
| `/brain-api/` | `brain-api:8080` | `BRAIN_ENABLED=true` |
| `/mkdocs/` | `mkdocs:80` | `MKDOCS_ENABLED=true` |

!!! note "MCP path preservation"
    In IP mode, the proxy forwards Cursor's `https://<host>/mcp` request to `mcp-gateway:7001/mcp`. A trailing slash is tolerated for compatibility, but clients should use `/mcp` because the gateway itself expects that exact path.

## Health Checks

```bash
# Proxy itself
curl http://localhost/nginx-health

# IP mode only — per-service health
curl -k https://<PUBLIC_IP>/health/website
curl -k https://<PUBLIC_IP>/health/frontend
curl -k https://<PUBLIC_IP>/health/backend
curl -k https://<PUBLIC_IP>/health/mcp
```

## Operations

### View logs

```bash
# All proxy logs
docker compose logs -f proxy

# Nginx access log
tail -f volumes/proxy/logs/access.log

# Nginx error log
tail -f volumes/proxy/logs/error.log
```

### Force certificate renewal

```bash
docker compose exec proxy certbot renew \
    --webroot --webroot-path /var/www/certbot --force-renewal
docker compose exec proxy nginx -s reload
```

### Reload nginx config

```bash
docker compose exec proxy nginx -s reload
```

### Inspect the active certificate

```bash
# Self-signed (IP mode fallback)
docker compose exec proxy openssl x509 \
    -in /etc/nginx/certs/selfsigned.crt -text -noout \
    | grep -E "Subject:|DNS:|IP Address:|Not After"

# nip.io Let's Encrypt cert
docker compose exec proxy openssl x509 \
    -in /etc/letsencrypt/live/<PUBLIC_IP>.nip.io/fullchain.pem \
    -text -noout | grep -E "Subject:|DNS:|Not After"
```

### Switch from IP mode to domain mode

1. Update `.env` with `DOMAIN_*` and `SSL_EMAIL`.
2. `docker compose up -d proxy` — recreates the container with the new env.
3. Proxy auto-obtains Let's Encrypt certs on startup.

## Troubleshooting

### Browser shows certificate warning

Expected in IP mode when accessing via raw IP (self-signed cert). Options:
- Use the nip.io domain instead (`https://<PUBLIC_IP>.nip.io/`) — trusted LE cert when `SSL_EMAIL` is set.
- Import `volumes/proxy/certs/selfsigned.crt` into your OS/browser trust store once.
- Use `curl -k` for API testing.

### Certbot fails to obtain certificate

- Ensure port 80 is open in your cloud firewall and reachable from the internet.
- For `DOMAIN_*` certs: ensure DNS A records point to this server's IP.
- Check logs: `docker compose logs proxy | grep -i certbot`

### nip.io cert not obtained

- Confirm `PUBLIC_IP` is set to a real public IP (not `127.0.0.1`).
- Confirm `SSL_EMAIL` is set.
- Confirm port 80 is publicly reachable (nip.io LE uses the same HTTP-01 challenge).
- Check: `docker compose logs proxy | grep -i "nip\.io"`

### 502 Bad Gateway

A backend service is not yet healthy:

```bash
docker compose ps                    # service status
docker compose logs <service-name>   # service logs
```

### Nginx config inspection

```bash
docker compose exec proxy cat /etc/nginx/conf.d/default.conf
docker compose exec proxy nginx -T   # full effective config
```
