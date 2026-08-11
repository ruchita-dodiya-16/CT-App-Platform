#!/usr/bin/env bash
set -euo pipefail
cd /opt/cognitivtrust
echo "==> Pulling latest code..."
git pull
echo "==> Building Docker images..."
docker compose build
echo "==> Rolling restart..."
docker compose up -d
echo "==> Update complete!"
docker compose ps
