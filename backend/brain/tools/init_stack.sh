#!/usr/bin/env bash
# brain/tools/init_stack.sh — first-time / idempotent stack bootstrap.
#
# Applies Neo4j schema + materialized views, Postgres migrations, and creates
# every Redpanda topic listed in backend/brain/infra/redpanda/topics.yaml.
#
# Safe to re-run any number of times. Run after `brain-up` (and any time you
# pull schema changes).

set -u -o pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$ROOT"

NEO4J_PASSWORD="${NEO4J_PASSWORD:-brain-neo4j-please-change}"
PGB_USER="${PGB_USER:-${BRAIN_DB_USER:-}}"
PGB_DATABASE="${PGB_DATABASE:-${BRAIN_DB_NAME:-}}"

GRN=$'\033[0;32m'; YEL=$'\033[0;33m'; RED=$'\033[0;31m'; CYN=$'\033[0;36m'; NC=$'\033[0m'
ok()   { printf "  ${GRN}✓${NC} %s\n" "$1"; }
warn() { printf "  ${YEL}!${NC} %s\n" "$1"; }
fail() { printf "  ${RED}✗${NC} %s\n" "$1"; exit 1; }
step() { printf "${CYN}▶ %s${NC}\n" "$1"; }

resolve_container_env() {
  local container="$1"
  local var_name="$2"
  docker exec "$container" printenv "$var_name" 2>/dev/null | tr -d '\r'
}

# ── 1. wait for healthy backends ──────────────────────────────────────────────
step "wait for healthy backends"
for c in neo4j-brain postgres-brain redpanda brain-api; do
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    s=$(docker inspect -f '{{.State.Health.Status}}' "$c" 2>/dev/null || echo missing)
    [[ "$s" == "healthy" ]] && { ok "$c healthy"; break; }
    [[ "$i" == "15" ]] && fail "$c never became healthy (last status: $s)"
    sleep 4
  done
done

# The compose stack gets its DB settings from `.env`, but this script is run as a
# plain shell script and may not inherit those vars. Read the actual container env
# so bootstrap works with both legacy PGB_* and newer BRAIN_DB_* naming.
PGB_USER="${PGB_USER:-$(resolve_container_env postgres-brain POSTGRES_USER)}"
PGB_DATABASE="${PGB_DATABASE:-$(resolve_container_env postgres-brain POSTGRES_DB)}"
[[ -n "$PGB_USER" ]] || fail "could not resolve postgres-brain user"
[[ -n "$PGB_DATABASE" ]] || fail "could not resolve postgres-brain database"

# ── 2. neo4j schema + materialized views ─────────────────────────────────────
step "apply Neo4j init.cypher + materialized_views.cypher"
docker cp backend/brain/infra/neo4j/init.cypher              neo4j-brain:/tmp/init.cypher
docker cp backend/brain/infra/neo4j/materialized_views.cypher neo4j-brain:/tmp/mv.cypher
if docker exec neo4j-brain cypher-shell -u neo4j -p "$NEO4J_PASSWORD" \
   -f /tmp/init.cypher > /tmp/cy_init.log 2>&1; then
  init_rc=0
else
  init_rc=$?
fi
if [[ "$init_rc" -ne 0 ]] || grep -qiE "error|invalid input|unable|failed|exception" /tmp/cy_init.log; then
  warn "init.cypher reported errors (see /tmp/cy_init.log)"
else
  ok "init.cypher applied"
fi
if docker exec neo4j-brain cypher-shell -u neo4j -p "$NEO4J_PASSWORD" \
   -f /tmp/mv.cypher > /tmp/cy_mv.log 2>&1; then
  mv_rc=0
else
  mv_rc=$?
fi
if [[ "$mv_rc" -ne 0 ]] || grep -qiE "error|invalid input|unable|failed|exception" /tmp/cy_mv.log; then
  warn "materialized_views.cypher reported errors (see /tmp/cy_mv.log)"
else
  ok "materialized_views.cypher applied"
fi

# ── 3. postgres-brain migrations ─────────────────────────────────────────────
step "apply Postgres migrations"
for f in backend/brain/infra/postgres/migrations/*.sql; do
  base="$(basename "$f")"
  docker cp "$f" "postgres-brain:/tmp/$base"
  log_path="/tmp/pg_${base%.sql}.log"
  if docker exec postgres-brain psql -U "$PGB_USER" -d "$PGB_DATABASE" -v ON_ERROR_STOP=1 \
       -f "/tmp/$base" >"$log_path" 2>&1; then
    ok "$base"
  else
    # Surface the actual psql error so we don't silently mask real failures
    # (cross-DB references, missing tables, syntax errors). Re-runs of
    # CREATE ... IF NOT EXISTS are harmless, but a real error must be visible.
    warn "$base FAILED — last 5 lines of psql output:"
    tail -n 5 "$log_path" 2>/dev/null | sed 's/^/      /'
  fi
done

# ── 4. redpanda topics ───────────────────────────────────────────────────────
step "create Redpanda topics"
TOPICS_YAML="backend/brain/infra/redpanda/topics.yaml"
[[ -f "$TOPICS_YAML" ]] || fail "missing $TOPICS_YAML"

# Parse topic name + partitions from YAML using a tiny python helper inside
# brain-api (which has pyyaml available). Use -i so stdin heredoc actually
# reaches the container.
docker cp "$TOPICS_YAML" brain-api:/tmp/topics.yaml
docker exec -i brain-api python <<'PY' > /tmp/topic_plan.txt
import yaml
with open('/tmp/topics.yaml') as f: spec = yaml.safe_load(f)
defaults = spec.get('defaults', {})
for t in spec.get('topics', []):
    p = t.get('partitions', defaults.get('partitions', 3))
    r = t.get('replication', defaults.get('replication', 1))
    rt = t.get('retention_ms', defaults.get('retention_ms', 604800000))
    print(f"{t['name']} {p} {r} {rt}")
PY

created=0; existed=0
while read -r name partitions replication retention; do
  [[ -z "$name" ]] && continue
  out=$(docker exec redpanda rpk topic create "$name" \
        --partitions "$partitions" --replicas "$replication" \
        --topic-config "retention.ms=$retention" 2>&1)
  if echo "$out" | grep -qE 'OK|Created'; then
    created=$((created+1))
  elif echo "$out" | grep -qE 'TOPIC_ALREADY_EXISTS|already exists'; then
    existed=$((existed+1))
  else
    warn "rpk: $name → $out"
  fi
done < /tmp/topic_plan.txt

ok "redpanda topics — created: $created, already-existed: $existed"

# ── 5. minio buckets ─────────────────────────────────────────────────────────
step "ensure MinIO buckets"
docker run --rm --network appnet \
  -e MC_HOST_local="http://${MINIO_ACCESS_KEY:-brainminio}:${MINIO_SECRET_KEY:-brainminio-please-change}@minio:9000" \
  minio/mc -- bash -c '
    for b in brain-raw brain-artifacts brain-cache brain-backups brain-eval-fixtures; do
      mc mb -p "local/$b" >/dev/null 2>&1 || true
    done
    mc ls local/
  ' 2>&1 | grep -E "^\[" | while read -r line; do ok "$line"; done

echo
ok "init complete — run \`make brain-smoke\` to verify"
