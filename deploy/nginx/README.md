# Nginx Configuration — Reference

> **Note:** Nginx is now managed entirely by the **proxy container** (`deploy/proxy/`).
> You do NOT need to install or configure nginx on the host. The files in this directory
> are kept as reference examples for advanced customization.

---

## Current Architecture

```
Internet ──► :80/:443 ──► proxy container (nginx + certbot)
                              │
                    Docker network (appnet)
                              │
              ┌───────────────┼────────────────┬──────────────┐
              ▼               ▼                ▼              ▼
          website         frontend          backend       mcp-gateway
          :3000           :80               :8000         :7001
```

The proxy container:
- Runs `nginx:1.27-alpine` with certbot and openssl
- Generates its nginx config dynamically at startup (`docker-entrypoint.sh`)
- Handles both domain mode (virtual hosts + Let's Encrypt) and IP mode (path-based + self-signed)

---

## Viewing the Active Config

```bash
# See what nginx is actually using
docker compose exec proxy cat /etc/nginx/conf.d/default.conf

# Test config validity
docker compose exec proxy nginx -t

# Reload after manual edits (config will be overwritten on restart)
docker compose exec proxy nginx -s reload
```

---

## Routing Summary

### IP Mode (path-based)

| Path | Upstream | Notes |
|------|----------|-------|
| `/` | `website:3000` | Marketing site, Next.js |
| `/_next/static/` | `website:3000` | Immutable cache |
| `/app/` | `frontend:80` | Platform SPA (strips `/app` prefix) |
| `/assets/` | `frontend:80` | Vite build assets |
| `/api/` | `backend:8000` | REST API (strips `/api` prefix) |
| `/mcp/` | `mcp-gateway:7001` | MCP protocol (strips `/mcp` prefix) |

### Domain Mode (virtual hosts)

| Domain | Upstream |
|--------|----------|
| `$DOMAIN_WEBSITE` | `website:3000` |
| `$DOMAIN_PLATFORM` | `frontend:80` |
| `$DOMAIN_API` | `backend:8000` |
| `$DOMAIN_MCP` | `mcp-gateway:7001` |

---

## Health Check Endpoints

| URL | What it checks |
|-----|----------------|
| `/nginx-health` | Proxy itself (returns 200) |
| `/health/website` | Proxied to `website:3000/` |
| `/health/frontend` | Proxied to `frontend:80/` |
| `/health/backend` | Proxied to `backend:8000/health` |
| `/health/mcp` | Proxied to `mcp-gateway:7001/health` |

---

## Reference Config Files

| File | Description |
|------|-------------|
| `multi-domain.conf` | Legacy multi-domain Docker proxy config |
| `configs/ip-only.conf` | Legacy minimal IP-only config |
| `docker-host.conf` | Legacy host nginx config |
| `snippets/ssl-params.conf` | SSL protocol/cipher reference |
| `security-headers.conf` | Security header reference |

These are **not used** by the current proxy container. They are kept for reference if you need to customize the embedded templates in `deploy/proxy/docker-entrypoint.sh`.

---

## Customization

To modify the proxy's nginx config:

1. Edit `deploy/proxy/docker-entrypoint.sh` (the `generate_domain_config` or `generate_ip_config` functions)
2. Rebuild and restart:
   ```bash
   docker compose build proxy
   docker compose up -d --force-recreate proxy
   ```

For temporary overrides (lost on restart):
```bash
docker compose exec proxy sh
vi /etc/nginx/conf.d/default.conf
nginx -t && nginx -s reload
```

---

## Troubleshooting

```bash
# View nginx logs
docker compose logs proxy
tail -f volumes/proxy/logs/error.log

# "host not found in upstream"
# → The service container isn't running
docker compose ps

# Port 80/443 already in use
sudo ss -tlnp | grep -E ':80|:443'
sudo systemctl stop nginx  # if host nginx is running
```
