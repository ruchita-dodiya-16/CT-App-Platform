# Example systemd Service Files

These are reference systemd service files for native (non-Docker) deployment.
The bootstrap script uses Docker Compose by default, but these examples are provided for advanced users who prefer native systemd services.

---

## Backend API Service

**File:** `/etc/systemd/system/ct-backend.service`

```ini
[Unit]
Description=CognitivTrust Backend API
After=network.target postgresql.service redis.service rabbitmq-server.service
Wants=postgresql.service redis.service rabbitmq-server.service

[Service]
Type=simple
User=cognitivtrust
Group=cognitivtrust
WorkingDirectory=/opt/cognitivtrust/backend
Environment="PATH=/opt/cognitivtrust/backend/.venv/bin"
Environment="PYTHONPATH=/opt/cognitivtrust/backend"
EnvironmentFile=/opt/cognitivtrust/.env

ExecStart=/opt/cognitivtrust/backend/.venv/bin/python api/app.py

# Restart policy
Restart=always
RestartSec=10s
StartLimitInterval=5min
StartLimitBurst=3

# Resource limits
LimitNOFILE=65536
LimitNPROC=4096

# Logging
StandardOutput=journal
StandardError=journal
SyslogIdentifier=ct-backend

# Security hardening
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/opt/cognitivtrust/volumes/backend

[Install]
WantedBy=multi-user.target
```

---

## Frontend Service (via nginx)

Frontend is served by nginx from pre-built static files.

**Build command:**
```bash
cd /opt/cognitivtrust/frontend
npm ci
npm run build
# Output: dist/
```

**Nginx config already handles serving the static files.**

---

## MCP Gateway Service

**File:** `/etc/systemd/system/ct-mcp-gateway.service`

```ini
[Unit]
Description=CognitivTrust MCP Gateway
After=network.target ct-backend.service
Wants=ct-backend.service

[Service]
Type=simple
User=cognitivtrust
Group=cognitivtrust
WorkingDirectory=/opt/cognitivtrust/mcp-gateway
Environment="NODE_ENV=production"
EnvironmentFile=/opt/cognitivtrust/.env

ExecStart=/usr/bin/node dist/server.js

# Restart policy
Restart=always
RestartSec=10s
StartLimitInterval=5min
StartLimitBurst=3

# Resource limits
LimitNOFILE=65536

# Logging
StandardOutput=journal
StandardError=journal
SyslogIdentifier=ct-mcp-gateway

# Security hardening
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true

[Install]
WantedBy=multi-user.target
```

Set **`MCP_SECURITY_SCA_ENABLED=true`** in the same `.env` the unit loads (and the same value on the **backend**) when you want the **`verify_dependencies`** MCP tool enabled; leave unset or `false` for a secure default.

---

## Celery Worker Service

**File:** `/etc/systemd/system/ct-celery-worker.service`

```ini
[Unit]
Description=CognitivTrust Celery Worker
After=network.target postgresql.service redis.service rabbitmq-server.service ct-backend.service
Wants=postgresql.service redis.service rabbitmq-server.service

[Service]
Type=simple
User=cognitivtrust
Group=cognitivtrust
WorkingDirectory=/opt/cognitivtrust/backend
Environment="PATH=/opt/cognitivtrust/backend/.venv/bin"
Environment="PYTHONPATH=/opt/cognitivtrust/backend"
EnvironmentFile=/opt/cognitivtrust/.env

ExecStart=/opt/cognitivtrust/backend/.venv/bin/celery -A celery_app.celery worker \
    --loglevel=info \
    --autoscale=4,2 \
    --max-tasks-per-child=1000 \
    --time-limit=3600 \
    --soft-time-limit=3300

# Restart policy
Restart=always
RestartSec=10s
StartLimitInterval=5min
StartLimitBurst=3

# Resource limits
LimitNOFILE=65536
LimitNPROC=4096

# Logging
StandardOutput=journal
StandardError=journal
SyslogIdentifier=ct-celery-worker

# Security hardening
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/opt/cognitivtrust/volumes/backend

[Install]
WantedBy=multi-user.target
```

---

## Celery Beat Service

**File:** `/etc/systemd/system/ct-celery-beat.service`

```ini
[Unit]
Description=CognitivTrust Celery Beat Scheduler
After=network.target redis.service rabbitmq-server.service ct-backend.service
Wants=redis.service rabbitmq-server.service

[Service]
Type=simple
User=cognitivtrust
Group=cognitivtrust
WorkingDirectory=/opt/cognitivtrust/backend
Environment="PATH=/opt/cognitivtrust/backend/.venv/bin"
Environment="PYTHONPATH=/opt/cognitivtrust/backend"
EnvironmentFile=/opt/cognitivtrust/.env

ExecStart=/opt/cognitivtrust/backend/.venv/bin/celery -A celery_app.celery beat \
    --loglevel=info \
    --pidfile=/tmp/celerybeat.pid \
    --schedule=/opt/cognitivtrust/volumes/celerybeat/celerybeat-schedule

# Restart policy
Restart=always
RestartSec=10s
StartLimitInterval=5min
StartLimitBurst=3

# Logging
StandardOutput=journal
StandardError=journal
SyslogIdentifier=ct-celery-beat

# Security hardening
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/opt/cognitivtrust/volumes/celerybeat

[Install]
WantedBy=multi-user.target
```

---

## Installation Steps (Native Deployment)

### 1. Create Service User

```bash
sudo useradd -r -s /bin/bash -d /opt/cognitivtrust -m cognitivtrust
```

### 2. Setup Application

```bash
sudo -u cognitivtrust bash << 'EOF'
cd /opt/cognitivtrust

# Backend
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# MCP Gateway
cd ../mcp-gateway
npm ci
npm run build
EOF
```

### 3. Install Service Files

```bash
# Copy all service files to systemd
sudo cp *.service /etc/systemd/system/

# Reload systemd
sudo systemctl daemon-reload

# Enable services
sudo systemctl enable ct-backend
sudo systemctl enable ct-mcp-gateway
sudo systemctl enable ct-celery-worker
sudo systemctl enable ct-celery-beat

# Start services
sudo systemctl start ct-backend
sudo systemctl start ct-mcp-gateway
sudo systemctl start ct-celery-worker
sudo systemctl start ct-celery-beat
```

### 4. Verify Services

```bash
# Check status
sudo systemctl status ct-backend
sudo systemctl status ct-mcp-gateway
sudo systemctl status ct-celery-worker
sudo systemctl status ct-celery-beat

# View logs
sudo journalctl -u ct-backend -f
sudo journalctl -u ct-mcp-gateway -f
sudo journalctl -u ct-celery-worker -f
sudo journalctl -u ct-celery-beat -f
```

---

## Management Commands

### Start/Stop/Restart

```bash
# Individual service
sudo systemctl start ct-backend
sudo systemctl stop ct-backend
sudo systemctl restart ct-backend

# All services
sudo systemctl start ct-*
sudo systemctl stop ct-*
sudo systemctl restart ct-*
```

### View Logs

```bash
# Real-time logs
sudo journalctl -u ct-backend -f

# Last 100 lines
sudo journalctl -u ct-backend -n 100

# Since specific time
sudo journalctl -u ct-backend --since "2026-04-10 10:00:00"

# All CT services
sudo journalctl -u "ct-*" -f
```

### Health Checks

```bash
# Backend API
curl http://localhost:8000/health

# MCP Gateway
curl http://localhost:7001/health

# Celery worker (check if tasks are being processed)
sudo journalctl -u ct-celery-worker -n 50 | grep "Task"
```

---

## Advantages of Systemd Deployment

✅ **Native performance** - No container overhead
✅ **Fine-grained control** - Per-service resource limits
✅ **System integration** - Native logging, monitoring
✅ **Faster startup** - No Docker daemon dependency

## Disadvantages

❌ **Complex setup** - More manual configuration
❌ **Dependency management** - Manual Python/Node versions
❌ **Harder rollback** - No image versioning
❌ **Less portable** - Server-specific setup

---

## Recommendation

**Use Docker Compose** (default in vm-bootstrap.sh) unless you have specific requirements for native deployment.

Docker Compose provides:
- Easier deployment and rollback
- Built-in health checks and orchestration
- Portable configuration
- Simpler dependency management
