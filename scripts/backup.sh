#!/usr/bin/env bash
set -euo pipefail
BACKUP_DIR="/backups/ct-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BACKUP_DIR"
cp -r /opt/cognitivtrust/.env "$BACKUP_DIR/"
docker compose -f /opt/cognitivtrust/docker-compose.yml exec -T postgres pg_dump -U ct_user cognitivtrust > "$BACKUP_DIR/database.sql"
echo "Backup saved to: $BACKUP_DIR"
