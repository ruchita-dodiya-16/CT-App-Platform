#!/usr/bin/env bash
# remote-deploy.sh — Sourced by the CI rolling-deploy step after `git reset --hard`.
#
# Caller must export before sourcing:
#   IMAGE_TAG       — image tag to deploy (e.g. 20260501-181108-ed3c309)
#   COMPOSE_FILES   — compose file flags (e.g. "-f docker-compose.yml -f docker-compose.prod.yml")
#
# Exposed functions:
#   rollback_service <svc>           — re-deploys the previous tag for a service
#   deploy_service   <svc>           — pulls + starts a service, rolls back on failure
#   deploy_brain     [do_init]       — phases up brain storage then app services;
#                                      pass "true" to also run init_stack.sh
#   docker_prune                     — removes old local images, prunes dangling layers
# ──────────────────────────────────────────────────────────────────────────────

rollback_service() {
  local svc="$1"
  local prev_tag
  prev_tag=$(grep "Deploy successful" ~/platform/deploy-history.log 2>/dev/null \
             | tail -n 2 | head -n 1 \
             | awk -F'|' '{print $2}' | tr -d ' ')
  if [ -n "$prev_tag" ]; then
    echo "==> Rolling back ${svc} to ${prev_tag}"
    IMAGE_TAG="$prev_tag" \
      docker compose $COMPOSE_FILES up -d --no-deps --wait --wait-timeout 120 "${svc}" \
      || echo "WARNING: Rollback of ${svc} also failed. Manual intervention required."
  else
    echo "WARNING: No previous version found for rollback of ${svc}."
  fi
}

deploy_service() {
  local svc="$1"
  echo "==> Deploying ${svc} (tag: ${IMAGE_TAG})"
  if ! docker compose $COMPOSE_FILES up -d --no-deps --wait --wait-timeout 120 "${svc}"; then
    echo "FAILED: ${svc} did not become healthy within timeout."
    docker compose $COMPOSE_FILES logs --tail=100 "${svc}"
    rollback_service "${svc}"
    exit 1
  fi
  echo "==> ${svc} is healthy"
}

# deploy_brain — bring up all Context Brain services in the correct order.
#
# Assumes COMPOSE_FILES already includes the brain compose overlay and
# --env-file .env.brain (set by the caller before sourcing this script).
#
# Args:
#   $1  do_init — pass "true" to run init_stack.sh after containers are up
#                 (first-time bootstrap: applies Neo4j schema, Postgres migrations,
#                 creates Redpanda topics).  Default: false.
deploy_brain() {
  local do_init="${1:-false}"

  echo "==> Brain: pre-creating volume directories..."
  mkdir -p \
    volumes/brain/redpanda \
    volumes/brain/neo4j/data volumes/brain/neo4j/logs \
    volumes/brain/neo4j-fresh/data volumes/brain/neo4j-fresh/logs \
    volumes/brain/postgres \
    volumes/brain/minio
  chmod -R 777 volumes/brain

  # Phase B1: Storage — must be healthy before workers connect
  echo "==> Brain: starting storage services..."
  docker compose ${COMPOSE_FILES} up -d --wait --wait-timeout 180 \
    neo4j-brain postgres-brain redpanda minio

  # Phase B2: Core API + assembler + embedder
  echo "==> Brain: deploying core API services..."
  deploy_service brain-api
  deploy_service brain-assembler
  deploy_service brain-embedder

  # Phase B3: Extractors
  echo "==> Brain: deploying extractor services..."
  deploy_service brain-extractor-realtime
  deploy_service brain-extractor-stream
  deploy_service brain-extractor-polling
  deploy_service brain-extractor-generic

  # Phase B4: Linker workers
  echo "==> Brain: deploying linker workers..."
  deploy_service brain-linker-worker
  deploy_service brain-linker-runtime
  deploy_service brain-linker-beat

  # Phase B5: Learning workers
  echo "==> Brain: deploying learning workers..."
  deploy_service brain-learning-worker
  deploy_service brain-learning-beat

  # Optional bootstrap: apply schema / topics / migrations (first-time only)
  if [ "${do_init}" = "true" ]; then
    echo "==> Brain: running init_stack.sh (first-time bootstrap)..."
    bash backend/brain/tools/init_stack.sh
  fi

  echo "==> Brain deploy complete"
}

docker_prune() {
  echo "==> Cleaning up Docker storage..."
  local keep_tags
  keep_tags=$(grep "Deploy successful" ~/platform/deploy-history.log 2>/dev/null \
              | tail -n 3 | awk -F'|' '{print $2}' | tr -d ' ')
  for repo in \
    ghcr.io/cognitivtrust/backend \
    ghcr.io/cognitivtrust/frontend \
    ghcr.io/cognitivtrust/mcp-gateway \
    ghcr.io/cognitivtrust/website \
    ghcr.io/cognitivtrust/proxy \
    ghcr.io/cognitivtrust/brain-api \
    ghcr.io/cognitivtrust/brain-assembler \
    ghcr.io/cognitivtrust/brain-extractor-realtime \
    ghcr.io/cognitivtrust/brain-extractor-polling \
    ghcr.io/cognitivtrust/brain-extractor-generic \
    ghcr.io/cognitivtrust/brain-linker \
    ghcr.io/cognitivtrust/brain-embedder \
    ghcr.io/cognitivtrust/brain-learning \
    ghcr.io/cognitivtrust/brain-mcp; do
    docker images "$repo" --format '{{.Tag}}' | while read -r tag; do
      case "$tag" in latest|main-v2|demo|develop-v2|local-dev) continue ;; esac
      if ! echo "$keep_tags" | grep -qF "$tag"; then
        docker rmi "${repo}:${tag}" 2>/dev/null || true
      fi
    done
  done
  docker image prune -f
  docker container prune -f --filter "until=24h"
  docker builder prune -f --keep-storage 5g 2>/dev/null || true
}
