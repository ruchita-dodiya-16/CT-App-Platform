#!/usr/bin/env bash
# Run a command inside brain-api: prefer `docker exec` when the container is
# running (no compose files needed), else `docker compose exec`.
#
# Usage:
#   bash brain/tools/run_in_brain_api.sh sh -c 'cd /app/tools && python seed_demo_change.py'
# Interactive shell (allocate TTY):
#   bash brain/tools/run_in_brain_api.sh --tty bash
set -euo pipefail

SERVICE="${BRAIN_DOCKER_SERVICE:-brain-api}"
USE_TTY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --tty)
      USE_TTY=1
      shift
      ;;
    --service=*)
      SERVICE="${1#*=}"
      shift
      ;;
    *)
      break
      ;;
  esac
done

if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$SERVICE"; then
  if [[ "$USE_TTY" -eq 1 ]]; then
    exec docker exec -it "$SERVICE" "$@"
  fi
  exec docker exec "$SERVICE" "$@"
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

COMPOSE=(docker compose -f docker-compose.yml)
if [[ -f brain/docker-compose.brain.yml ]]; then
  COMPOSE+=( -f brain/docker-compose.brain.yml )
fi

if [[ "$USE_TTY" -eq 1 ]]; then
  exec "${COMPOSE[@]}" exec -it "$SERVICE" "$@"
fi
exec "${COMPOSE[@]}" exec -T "$SERVICE" "$@"
