# CognitivTrust Platform — VM Bootstrap Guide

## Overview

The `vm-bootstrap.sh` script (v4.0.0) transforms a fresh Ubuntu/Debian VM into a complete CognitivTrust deployment. The VM only needs **Docker** and **ports 80/443 open** — everything else (nginx, SSL, certbot) runs inside containers.

---

## Prerequisites

### Server Requirements

| Requirement | Specification |
|-------------|--------------|
| **OS** | Ubuntu 22.04+, Debian 11+ |
| **RAM** | 4GB minimum, 8GB recommended |
| **Disk** | 20GB minimum, 50GB+ recommended |
| **CPU** | 2 cores minimum |
| **Network** | Public IP address, ports 80 + 443 open |
| **Access** | Root or sudo privileges |

### Domain Requirements (Optional)

For custom domains with automatic Let's Encrypt SSL:

- DNS A records pointing to your server's public IP
- DNS must be fully propagated before running the script

```
example.com         A    203.0.113.45
app.example.com     A    203.0.113.45
api.example.com     A    203.0.113.45
mcp.example.com     A    203.0.113.45
```

---

## Quick Start

```bash
# 1. Prepare VM
sudo apt update && sudo apt install -y git
git clone https://github.com/CognitivTrust/platform.git
cd platform

# 2. Run bootstrap
sudo ./deploy/vm-bootstrap.sh

# 3. Follow interactive prompts
# 4. Edit .env with secrets
# 5. Done — all services running behind proxy
```

---

## What Gets Installed

The bootstrap script installs **only what's needed on the host**:

| Package | Purpose |
|---------|---------|
| Docker 27.x | Container orchestration |
| UFW | Firewall (SSH + 80/443 only) |
| Git, curl, jq, etc. | Base utilities |
| fail2ban | SSH brute-force protection |

**Not installed on the host** (handled by containers):
- Nginx (runs inside proxy container)
- Certbot (runs inside proxy container)
- Python (backend runs in Docker)
- Node.js (frontend/MCP run in Docker)

---

## Deployment Modes

### Mode 1: Domain Mode (production)

Configure domains during interactive setup. The proxy container auto-obtains Let's Encrypt certificates.

```
Service domains:
  website:     example.com
  frontend:    app.example.com
  backend:     api.example.com
  mcp-gateway: mcp.example.com
```

Result:
- `https://example.com` — Marketing website
- `https://app.example.com` — Platform SPA
- `https://api.example.com` — Backend API
- `https://mcp.example.com` — MCP Gateway
- HTTP automatically redirects to HTTPS
- Certificates auto-renew every 12 hours

### Mode 2: IP Mode (testing / internal)

Leave all domain prompts empty. The proxy generates a self-signed certificate and uses path-based routing.

Result:
- `https://<ip>/` — Marketing website
- `https://<ip>/app/` — Platform SPA
- `https://<ip>/api/` — Backend API
- `https://<ip>/mcp/` — MCP Gateway
- Browsers show a self-signed cert warning (expected)

---

## Architecture

```
Internet ──► :80/:443 ──► proxy container (nginx + certbot)
                              │
                    Docker network (appnet)
                              │
    ┌────────┬────────────────┼──────────────────┬──────────────┐
    ▼        ▼                ▼                  ▼              ▼
 website  frontend         backend          mcp-gateway    redis/rabbitmq
 :3000    :80              :8000            :7001          (internal)
```

No service ports are exposed to the host. All traffic flows through the proxy.

---

## Directory Structure

After installation:

```
/opt/cognitivtrust/
├── .env                     # Environment configuration
├── docker-compose.yml       # All services + proxy
├── deploy/
│   └── proxy/               # Proxy container (nginx + certbot)
├── volumes/
│   ├── proxy/
│   │   ├── certs/           # Self-signed certificates
│   │   ├── letsencrypt/     # Let's Encrypt certificates
│   │   ├── certbot-webroot/ # ACME challenge files
│   │   └── logs/            # Nginx logs
│   ├── redis/
│   ├── rabbitmq/
│   ├── backend/
│   └── celerybeat/
└── scripts/
    ├── backup.sh
    └── update.sh

/etc/cognitivtrust/
└── bootstrap.conf           # Saved configuration (domains, SSL email)

/var/log/
└── ct-setup-*.log           # Installation logs
```

---

## Post-Installation

### 1. Configure Secrets

```bash
sudo nano /opt/cognitivtrust/.env
```

Set at minimum:
```bash
ANTHROPIC_API_KEY=sk-ant-xxxxx
GOOGLE_CLIENT_ID=xxxxx.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=xxxxx
```

### 2. Restart Services

```bash
cd /opt/cognitivtrust
docker compose restart
```

### 3. Create Admin User

```bash
docker compose exec backend python manage.py create-superuser \
  --email admin@example.com \
  --password "YourSecurePassword" \
  --name "Admin"
```

### 4. Verify

```bash
# All containers healthy
docker compose ps

# Proxy serving traffic
curl http://localhost/nginx-health

# Services responding
curl -k https://localhost/
curl -k https://localhost/app/
curl -k https://localhost/api/health
```

---

## SSL Certificate Management

SSL is fully managed by the proxy container. No host-level certbot needed.

```bash
# Check certificate status
docker compose exec proxy certbot certificates

# Force renewal
docker compose exec proxy certbot renew --force-renewal
docker compose exec proxy nginx -s reload

# View proxy nginx config
docker compose exec proxy cat /etc/nginx/conf.d/default.conf
```

---

## Firewall

The script configures UFW with only three ports open:

| Port | Service |
|------|---------|
| 22 | SSH |
| 80 | HTTP (ACME challenges + HTTPS redirect) |
| 443 | HTTPS (all traffic) |

```bash
sudo ufw status verbose
```

---

## Maintenance

### Backup

```bash
sudo /opt/cognitivtrust/scripts/backup.sh
```

### Update

```bash
sudo /opt/cognitivtrust/scripts/update.sh
# Pulls latest code, rebuilds images, restarts services
```

### Logs

```bash
docker compose logs -f               # All services
docker compose logs -f proxy          # Proxy / SSL
docker compose logs -f backend        # API
tail -f volumes/proxy/logs/access.log # Nginx access log
cat /var/log/ct-setup-*.log           # Setup log
```

---

## Troubleshooting

### Script Fails

```bash
sudo cat /var/log/ct-setup-*.log
```

Common causes: insufficient disk space, no internet, port conflict.

### Services Won't Start

```bash
docker compose ps -a
docker compose logs <service-name>
```

### SSL Certificate Fails

```bash
# Check DNS
dig app.example.com +short

# Check certbot output
docker compose logs proxy | grep certbot

# Verify port 80 accessible
curl http://app.example.com/
```

### Port 80/443 Conflict

```bash
sudo ss -tlnp | grep -E ':80|:443'
sudo systemctl stop nginx && sudo systemctl disable nginx
```

### Reset Everything

```bash
cd /opt/cognitivtrust
docker compose down
sudo rm -rf volumes/proxy/  # Clear certs
docker compose up -d        # Fresh start
```

---

## Re-running the Script

The script is idempotent. On re-run it detects existing configuration:

1. **Use saved config** — reuses previous domain/IP choices
2. **Reconfigure everything** — fresh interactive setup
3. **Add/update domains only** — change individual service domains

```bash
sudo ./deploy/vm-bootstrap.sh
# Choose option [1] to keep existing config
```

---

## Advanced

### Switch from IP Mode to Domain Mode

1. Set domain variables in `.env`
2. Update `/etc/cognitivtrust/bootstrap.conf`
3. Recreate proxy: `docker compose up -d --force-recreate proxy`

### Custom Nginx Configuration

Edit the entrypoint template:

```bash
nano deploy/proxy/docker-entrypoint.sh
docker compose build proxy
docker compose up -d --force-recreate proxy
```

### Performance Tuning

Nginx worker settings are in `deploy/proxy/nginx.conf`. Rebuild proxy after changes.

Celery concurrency:
```yaml
celery-worker:
  command: celery -A celery_app.celery worker --autoscale=10,4
```

---

**Script Version:** 4.0.0
**Last Updated:** 2026-04-10
