---
title: Operations Troubleshooting
tags: [troubleshooting, docker, proxy, database, redis, rabbitmq, celery, cors, oauth]
---

# Operations Troubleshooting

## 502 Bad Gateway

**Cause**: An upstream service is not running or not healthy.

```bash
# Check which services are up
docker compose ps

# Check the specific service
docker compose logs <service-name>

# Restart a stuck service
docker compose restart <service-name>
```

---

## SSL Certificate Warnings

Self-signed certificates in IP mode trigger browser warnings. Expected behavior. Use `curl -k` or accept the certificate in your browser for development.

---

## Can't Access Services Externally

### Symptom: browser shows "took too long to respond" for the VM IP

The app can be healthy on the VM while still unreachable from your laptop. Check **two** firewalls:

1. **Guest OS (UFW)** on the VM — configured by `deploy/vm-bootstrap.sh`
2. **GCP VPC firewall** — must allow TCP 80 and 443 to the instance

On the VM, compare packet counts:

```bash
sudo iptables -L ufw-user-input -n -v | grep -E 'dpt:22|dpt:80|dpt:443'
```

If port 22 has many packets but 80/443 have almost none, traffic is blocked **before** it reaches the VM. Fix GCP (below), not Docker.

**Fix (run from [Cloud Shell](https://console.cloud.google.com/cloudshell?project=prodsec-445116) or a machine with `gcloud` + `compute.securityAdmin`):**

```bash
git clone https://github.com/CognitivTrust/platform.git /tmp/platform
/tmp/platform/deploy/gcp-firewall.sh
```

Or create the rules manually in **VPC network → Firewall**.

The VM must have network tags `http-server` and `https-server` (standard GCE tags). Verify:

```bash
curl -s -H "Metadata-Flavor: Google" \
  http://metadata.google.internal/computeMetadata/v1/instance/tags
```

### Other checks (on the VM)

```bash
# Verify proxy is healthy
curl http://localhost/nginx-health

# Check UFW — only ports 22, 80, 443 should be open
sudo ufw status verbose

# Check nothing else is on port 80/443
sudo ss -tlnp | grep -E ':80|:443'

# If host nginx is running, stop it
sudo systemctl stop nginx && sudo systemctl disable nginx
```

---

## Database Connection Refused

**Symptom**: Backend fails to start with `connection refused` on port 5432.

```bash
# For Cloud SQL proxy
COMPOSE_PROFILES=prod docker compose logs cloudsql-proxy

# For local dev
docker compose logs postgres

# Verify connection
docker compose exec backend python -c \
  "from sqlalchemy import create_engine; e = create_engine('$DATABASE_URL'); e.connect(); print('OK')"
```

---

## Redis Unavailable

**Symptom**: `ConnectionError: Error connecting to redis://redis:6379/0`

```bash
docker compose logs redis
docker compose restart redis
docker compose exec redis redis-cli ping   # should return PONG
```

Check that `./volumes/redis` has write permissions.

---

## RabbitMQ Not Starting

**Symptom**: RabbitMQ container restarts in a loop.

```bash
docker compose logs rabbitmq

# If corrupted data, clear and restart
docker compose down
rm -rf ./volumes/rabbitmq
docker compose up -d rabbitmq
```

---

## Celery Worker Not Processing Tasks

**Symptom**: Tasks queued in RabbitMQ but not processed.

```bash
docker compose logs celery-worker
docker compose exec celery-worker celery -A celery_app.celery inspect ping
docker compose restart celery-worker
```

Common causes:
- `RABBITMQ_URL` mismatch between backend and worker
- Worker started before RabbitMQ is healthy
- Task import errors — check worker startup logs

---

## Frontend CORS Errors

**Symptom**: Browser console shows `Access-Control-Allow-Origin` errors.

1. Verify `FRONTEND_URL` in `.env` exactly matches the URL in the browser address bar
2. In domain mode: `https://app.example.com` (no trailing slash)
3. In IP mode: `https://<ip>/app`
4. Check the CORS allow list in `backend/api/app.py`

---

## MCP Gateway Connection Refused

**Symptom**: Cursor or `curl` reports `ECONNREFUSED` on `127.0.0.1:7001`.

**Cause**: In `docker-compose.yml` only the **proxy** publishes host ports (`80`/`443`). The MCP gateway listens on `7001` **inside** the Docker network. Tools on your machine must use the HTTPS proxy path.

**Fix**:

**Through the local proxy** — use `https://localhost/mcp/mcp` as the MCP URL (path is doubled so nginx’s `/mcp/` strip leaves `/mcp` on the gateway). Ensure the `proxy` container is healthy; trust or skip-verify TLS for self-signed certs.

```bash
# Through proxy (TLS on 443)
curl -k https://localhost/health/mcp

# Inside the gateway container (always works if the service is up)
docker compose exec mcp-gateway wget -qO- http://localhost:7001/health

# Check backend is reachable from gateway
docker compose exec mcp-gateway wget -qO- http://backend:8000/health
```

---

## Alembic Migration Errors

```bash
docker compose exec backend alembic current
docker compose exec backend alembic history --verbose

# If stuck in a bad state, stamp to current and investigate
docker compose exec backend alembic stamp head
```

---

## OAuth Callback Failures

**Symptoms**: Login redirects with `Invalid OAuth state` or `redirect_uri_mismatch`.

- Ensure `API_BASE` in `.env` matches the **public URL** used to reach the backend
- Verify the provider's registered redirect URI is `{API_BASE}/v1/auth/oauth/{provider}/callback`
- Check that `SESSION_SECRET` hasn't changed (invalidates in-progress OAuth flows)
- Clear browser cookies and retry

---

## Container Health Check Failures

```bash
# See health check output
docker inspect --format='{{json .State.Health}}' <container-name> | jq
```

Common cause on Alpine: health checks should use `127.0.0.1`, not `localhost` (IPv6 resolution issues inside Alpine containers).

---

## Viewing Logs

```bash
# All services
docker compose logs -f

# Specific service
docker compose logs -f proxy

# Proxy nginx logs (persisted to volume)
tail -f volumes/proxy/logs/access.log
tail -f volumes/proxy/logs/error.log

# VM setup script log
cat /var/log/ct-setup-*.log
```

---

## Brain / PRS

### brain-api `/ready` fails on `apoc` or `readiness_data`

```bash
curl -s http://localhost:18080/ready | jq .
bash backend/brain/tools/init_stack.sh
```

| Check | Fix |
|-------|-----|
| `apoc: fail` | APOC plugin not installed on Neo4j — verify Brain Neo4j image/init |
| `readiness_data: fail` | Postgres migration failed — see [init_stack migration errors](../bugs/init-stack-migration-errors.md) |
| `neo4j: fail` | Wait for `neo4j-brain` healthy; verify `NEO4J_PASSWORD` |

### Ingest 401 / outbox not draining

Backend and brain-api must share the same ingest JWT secret name/value. See [Brain ingest JWT mismatch](../bugs/brain-ingest-jwt-secret-mismatch.md).

```bash
docker compose exec backend printenv BRAIN_INGEST_JWT_HS256_SECRET
docker compose exec brain-api printenv BRAIN_INGEST_JWT_HS256_SECRET_CURRENT
```

### Platform `/api/v2/...` returns 404 or CORS errors

- Set `VITE_API_BASE_URL` empty for same-origin `/api`.
- Enable `PRS_V2_ENABLED` on brain-api and `VITE_PRS_V2_ENABLED` on frontend; restart frontend.
- See [Frontend PRS runtime config](../bugs/frontend-prs-runtime-config.md).

### Readiness score stale or “Why this score” broken

Trigger recompute and review linker logs. See [stale presentation](../bugs/readiness-presentation-stale-scores.md) and [PR persistence](../bugs/pr-readiness-persistence-stale-snapshots.md).

---

## See Also

- [Deployment Guide](deployment.md)
- [Context Brain & PRS](deployment.md#context-brain--prs)
- [Bug fixes index](../bugs/README.md)
- [Scaling](scaling.md)
- [Authentication Troubleshooting](../features/authentication/troubleshooting.md)
- [IDE Integration Troubleshooting](../features/ide-integration/troubleshooting.md)
- [Governance Troubleshooting](../features/governance/troubleshooting.md)
- [Integrations Troubleshooting](../features/integrations/troubleshooting.md)
