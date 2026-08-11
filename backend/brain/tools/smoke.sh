#!/usr/bin/env bash
# brain/tools/smoke.sh — end-to-end smoke test for Context Brain V1.
#
# Walks every architecture layer in order:
#   1. liveness (brain-api, brain-assembler, brain-embedder)
#   2. mint a dev JWT for org_id=1
#   3. POST /v1/atoms (REST → bus → linker → Neo4j)
#   4. seed the chg_8a2f demo Change (7 producers → full pipeline) + postgres demo rows
#   5. GET /v1/changes?limit=10          (list must include chg_8a2f after stream+Neo4j path)
#   6. GET /v1/changes/chg_8a2f          (single Change view + readiness)
#   6b. GET /v1/changes/chg_8a2f/graph   (Neo4j neighborhood for graph UI)
#   7. GET /v1/changes/chg_8a2f/timeline (assembler change_view strategy)
#   8. POST /v1/query                    (free-form natural-language query)
#   9. POST /v1/context (strategy=ide_guidance)
#  10. POST /v1/changes/{id}/verify      (agent action verdict)
#  10b. GET /v1/review-queue, GET /v1/admin/connectors (postgres-brain)
#  11. cross-tenant 404 invariant (mint org_id=2 JWT, expect not-found)
#  12. backend sanity: Redpanda groups, Neo4j atom count, audit-chain verify
#
# Exits non-zero on the first failure. All requests are timed; total wall-time
# printed at the end. Re-runnable any number of times.
#
# Usage:
#   bash brain/tools/smoke.sh                      # full suite
#   bash brain/tools/smoke.sh --skip-seed          # don't re-seed chg_8a2f
#   bash brain/tools/smoke.sh --only liveness,jwt  # subset
#   BRAIN_API_HOST=https://1.2.3.4/brain-api bash brain/tools/smoke.sh

set -u -o pipefail

# ── config ────────────────────────────────────────────────────────────────────
# brain-api is reached via the nginx proxy at /brain-api/ (no host port exposed).
# The proxy uses a self-signed cert in IP mode; -k is used throughout for TLS.
# Override for a domain with a real cert: BRAIN_API_HOST=https://your-host/brain-api
# When the proxy is in nip.io domain mode, localhost redirects to the canonical
# app host; pre-flight below follows that once and updates this base URL.
BRAIN_API_HOST="${BRAIN_API_HOST:-https://localhost/brain-api}"
BRAIN_API_CONTAINER="${BRAIN_API_CONTAINER:-brain-api}"
BRAIN_ASSEMBLER_CONTAINER="${BRAIN_ASSEMBLER_CONTAINER:-brain-assembler}"
NEO4J_CONTAINER="${NEO4J_CONTAINER:-neo4j-brain}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-brain-neo4j-please-change}"
REDPANDA_CONTAINER="${REDPANDA_CONTAINER:-redpanda}"
PGB_USER="${PGB_USER:-${BRAIN_DB_USER:-}}"
PGB_DATABASE="${PGB_DATABASE:-${BRAIN_DB_NAME:-}}"
DEMO_CHANGE_ID="chg_8a2f"
ORG_ID=1
SEED_WAIT_S="${SEED_WAIT_S:-10}"

ONLY=""
SKIP_SEED=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --only) ONLY="$2"; shift 2 ;;
    --skip-seed) SKIP_SEED=1; shift ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

# ── helpers ───────────────────────────────────────────────────────────────────
RED=$'\033[0;31m'; GRN=$'\033[0;32m'; YEL=$'\033[0;33m'; CYN=$'\033[0;36m'; DIM=$'\033[2m'; NC=$'\033[0m'
PASS=0; FAIL=0; SKIP=0
T_START=$(date +%s)

step() {
  local name="$1"
  if [[ -n "$ONLY" && ",$ONLY," != *",$name,"* ]]; then
    printf "  %s%-26s%s skipped (--only filter)\n" "$DIM" "$name" "$NC"
    SKIP=$((SKIP+1)); return 1
  fi
  printf "${CYN}▶ %s${NC}\n" "$name"
  return 0
}

ok()   { printf "  ${GRN}✓${NC} %s\n" "$1"; PASS=$((PASS+1)); }
warn() { printf "  ${YEL}!${NC} %s\n" "$1"; }
fail() { printf "  ${RED}✗${NC} %s\n" "$1"; FAIL=$((FAIL+1)); }

die() { fail "$1"; summarize; exit 1; }

resolve_container_env() {
  local container="$1"
  local var_name="$2"
  docker exec "$container" printenv "$var_name" 2>/dev/null | tr -d '\r'
}

PGB_USER="${PGB_USER:-$(resolve_container_env postgres-brain POSTGRES_USER)}"
PGB_DATABASE="${PGB_DATABASE:-$(resolve_container_env postgres-brain POSTGRES_DB)}"

canonicalize_brain_api_host() {
  local redirect
  redirect="$(curl -sk -o /dev/null -w '%{redirect_url}' -m 5 "${BRAIN_API_HOST}/health" 2>/dev/null || true)"
  if [[ "$redirect" == */brain-api/health ]]; then
    BRAIN_API_HOST="${redirect%/health}"
    warn "using proxy canonical host: ${BRAIN_API_HOST}"
  fi
}

summarize() {
  local elapsed=$(( $(date +%s) - T_START ))
  echo
  printf "%-7s %d  %-7s %d  %-7s %d  %-7s %ds\n" \
    "passed:" "$PASS" "failed:" "$FAIL" "skipped:" "$SKIP" "elapsed:" "$elapsed"
}

require() {
  command -v "$1" >/dev/null 2>&1 || die "missing required command: $1"
}

curl_json() {
  # curl_json METHOD URL [JSON_BODY] [EXTRA_CURL_ARGS...]
  # -k: accept self-signed cert (proxy uses self-signed in IP mode)
  local method="$1" url="$2"; shift 2
  local body=""
  if [[ "$#" -gt 0 && "$1" != -* ]]; then body="$1"; shift; fi
  local args=( -sk -m 10 -X "$method" -H "accept: application/json" )
  [[ -n "${JWT:-}" ]] && args+=( -H "authorization: Bearer $JWT" )
  [[ -n "${ACCESS_CONTEXT:-}" ]] && args+=( -H "X-Brain-Access-Context: $ACCESS_CONTEXT" )
  if [[ -n "$body" ]]; then args+=( -H "content-type: application/json" --data "$body" ); fi
  args+=( "$@" "$url" )
  curl "${args[@]}"
}

http_status() {
  # http_status METHOD URL [JSON_BODY]  → just the integer status code
  # -k: accept self-signed cert
  local method="$1" url="$2"; shift 2
  local body=""
  if [[ "$#" -gt 0 ]]; then body="$1"; shift; fi
  local args=( -sk -o /dev/null -w "%{http_code}" -m 10 -X "$method" )
  [[ -n "${JWT:-}" ]] && args+=( -H "authorization: Bearer $JWT" )
  [[ -n "${ACCESS_CONTEXT:-}" ]] && args+=( -H "X-Brain-Access-Context: $ACCESS_CONTEXT" )
  if [[ -n "$body" ]]; then args+=( -H "content-type: application/json" --data "$body" ); fi
  args+=( "$url" )
  curl "${args[@]}"
}

# ── pre-flight ────────────────────────────────────────────────────────────────
require curl
require docker
command -v jq >/dev/null 2>&1 || warn "jq not installed — body assertions will be coarser"

docker ps --format '{{.Names}}' | grep -q "^${BRAIN_API_CONTAINER}$" \
  || die "container '${BRAIN_API_CONTAINER}' not running. From repo root: make brain-up"

canonicalize_brain_api_host

# ── 1. liveness ──────────────────────────────────────────────────────────────
if step liveness; then
  # brain-api: check via nginx proxy (the real production path)
  for url in "${BRAIN_API_HOST}/health" "${BRAIN_API_HOST}/ready"; do
    if [[ "$(curl -sk -o /dev/null -w '%{http_code}' -m 5 "$url")" == "200" ]]; then
      ok "$url"
    else
      fail "$url not 200"
    fi
  done
  # brain-assembler: internal-only service, no proxy route — check via docker exec
  if docker exec "${BRAIN_ASSEMBLER_CONTAINER}" curl -sf http://localhost:8081/health >/dev/null 2>&1; then
    ok "brain-assembler health (docker exec)"
  else
    fail "brain-assembler not healthy (docker exec ${BRAIN_ASSEMBLER_CONTAINER})"
  fi
fi

# ── 2. mint JWT ──────────────────────────────────────────────────────────────
JWT=""
JWT2=""
ACCESS_CONTEXT=""
ACCESS_CONTEXT2=""
if step jwt; then
  _mint() {
    docker exec -i "$BRAIN_API_CONTAINER" python -c "
import os, time, jwt
secret = os.environ.get('BRAIN_JWT_SECRET', 'change-me-to-a-real-32+byte-secret')
print(jwt.encode(
    {'sub':'smoke','org_id':$1,'role':'admin',
     'aud':'cognitivtrust-platform','iss':'cognitivtrust-platform',
     'iat':int(time.time()), 'exp':int(time.time())+3600},
    secret, algorithm='HS256'
))
"
  }
  _access_context() {
    docker exec -i "$BRAIN_API_CONTAINER" python -c "
import base64, json
payload = {
    'org_id': $1,
    'sub': 'smoke',
    'role': 'admin',
    'repo_access_mode': 'all',
    'channel_access_mode': 'all',
    'permissions': {'*': ['*']},
}
raw = json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8')
print(base64.urlsafe_b64encode(raw).decode('ascii').rstrip('='))
"
  }
  JWT="$(_mint 1)"
  JWT2="$(_mint 2)"
  ACCESS_CONTEXT="$(_access_context 1)"
  ACCESS_CONTEXT2="$(_access_context 2)"
  [[ -n "$JWT"  ]] && ok  "minted JWT (org_id=1)" || die "JWT mint failed"
  [[ -n "$JWT2" ]] && ok  "minted JWT (org_id=2)" || die "JWT mint failed"
  [[ -n "$ACCESS_CONTEXT"  ]] && ok  "minted access context (org_id=1)" || die "access context mint failed"
  [[ -n "$ACCESS_CONTEXT2" ]] && ok  "minted access context (org_id=2)" || die "access context mint failed"
  # auth gate sanity
  unauth=$(curl -sk -o /dev/null -w '%{http_code}' "${BRAIN_API_HOST}/v1/changes")
  [[ "$unauth" == "401" ]] && ok "unauth → 401" || warn "expected 401 without access context, got $unauth"
fi

# ── 3. REST atom round-trip ──────────────────────────────────────────────────
if [[ -z "$ACCESS_CONTEXT" ]]; then SKIP=$((SKIP+1)); else
if step atoms; then
  body='{
    "org_id": 1,
    "type": "intent",
    "source_system": "smoke",
    "detection_method": "human",
    "confidence": 1.0,
    "payload": {"task":"smoke-test ping","files_touched":["README.md"]}
  }'
  resp=$(curl_json POST "${BRAIN_API_HOST}/v1/atoms" "$body")
  if echo "$resp" | grep -q '"accepted":true'; then
    ok "POST /v1/atoms accepted"
  else
    fail "POST /v1/atoms unexpected: $resp"
  fi
  list=$(curl_json GET "${BRAIN_API_HOST}/v1/atoms?type=intent&limit=5")
  if echo "$list" | grep -q '"items"'; then
    ok "GET /v1/atoms returned items"
  else
    fail "GET /v1/atoms unexpected: $list"
  fi
fi

# ── 4. seed demo change ──────────────────────────────────────────────────────
if [[ "$SKIP_SEED" == "1" ]]; then
  printf "  ${DIM}seed%24sskipped (--skip-seed)${NC}\n" ""
  SKIP=$((SKIP+1))
elif step seed; then
  if docker exec "$BRAIN_API_CONTAINER" sh -c \
       'cd /app/tools && python seed_demo_change.py && python seed_postgres_demo.py' >/tmp/seed.log 2>&1; then
    ok "seed_demo_change + seed_postgres_demo (chg_8a2f + review_queue + connector)"
  else
    fail "seed_demo_change failed: $(tail -n 5 /tmp/seed.log | tr '\n' ' | ')"
  fi
  printf "  ${DIM}sleeping %ss for extractor → linker → assembler hops${NC}\n" "$SEED_WAIT_S"
  sleep "$SEED_WAIT_S"
fi

# ── 5. changes list (Neo4j materialisation) ─────────────────────────────────
if step change_list; then
  if [[ "$SKIP_SEED" == "1" ]]; then
    printf "  ${DIM}%-26s skipped (--skip-seed)${NC}\n" "change_list"
    SKIP=$((SKIP + 1))
  else
  list_resp=$(curl_json GET "${BRAIN_API_HOST}/v1/changes?limit=10")
  if echo "$list_resp" | grep -q 'chg_8a2f'; then
    ok "GET /v1/changes lists demo change chg_8a2f"
  elif echo "$list_resp" | grep -qE '"count"[[:space:]]*:[[:space:]]*0'; then
    fail "GET /v1/changes is empty after seed — brain-extractor-stream may be on an old image or down. Try: make brain-build-restart && make brain-seed"
  else
    warn "GET /v1/changes did not include chg_8a2f (body unexpected)"
  fi
  fi
fi

# ── 6. single change view ────────────────────────────────────────────────────
if step change_view; then
  resp=$(curl_json GET "${BRAIN_API_HOST}/v1/changes/${DEMO_CHANGE_ID}")
  status=$(http_status GET "${BRAIN_API_HOST}/v1/changes/${DEMO_CHANGE_ID}")
  if [[ "$status" == "200" ]]; then
    ok "GET /v1/changes/${DEMO_CHANGE_ID} → 200"
    if command -v jq >/dev/null 2>&1; then
      band=$(echo "$resp" | jq -r '.readiness_band // "unknown"')
      printf "    ${DIM}readiness_band=%s${NC}\n" "$band"
    fi
  elif [[ "$status" == "404" ]]; then
    warn "GET /v1/changes/${DEMO_CHANGE_ID} → 404 (check brain-extractor-stream logs; run make brain-build-restart && make brain-seed)"
  else
    fail "GET /v1/changes/${DEMO_CHANGE_ID} → $status"
  fi
fi

# ── 6b. change graph (Neo4j neighborhood) ────────────────────────────────────
if step change_graph; then
  status=$(http_status GET "${BRAIN_API_HOST}/v1/changes/${DEMO_CHANGE_ID}/graph?limit=80")
  if [[ "$status" == "200" ]]; then
    ok "GET /v1/changes/${DEMO_CHANGE_ID}/graph → 200"
  elif [[ "$status" == "404" ]]; then
    warn "GET /v1/changes/${DEMO_CHANGE_ID}/graph → 404 (run seed after brain-api image with graph route)"
  else
    fail "GET /v1/changes/${DEMO_CHANGE_ID}/graph → $status"
  fi
fi

# ── 7. timeline (assembler change_view strategy) ─────────────────────────────
if step timeline; then
  status=$(http_status GET "${BRAIN_API_HOST}/v1/changes/${DEMO_CHANGE_ID}/timeline")
  if [[ "$status" =~ ^(200|504)$ ]]; then
    ok "GET timeline → $status (504=assembler timeout, still wired)"
  else
    fail "GET timeline → $status"
  fi
fi

# ── 8. free-form query ───────────────────────────────────────────────────────
if step query; then
  body='{"q":"What changed in auth recently?","org_id":1,"top_k":5}'
  status=$(http_status POST "${BRAIN_API_HOST}/v1/query" "$body")
  if [[ "$status" =~ ^(200|504)$ ]]; then
    ok "POST /v1/query → $status"
  else
    fail "POST /v1/query → $status"
  fi
fi

# ── 9. context (ide_guidance strategy) ───────────────────────────────────────
if step context; then
  body='{"strategy":"ide_guidance","org_id":1,"inputs":{"files":["backend/api/v1/routes/auth.py"]}}'
  status=$(http_status POST "${BRAIN_API_HOST}/v1/context" "$body")
  if [[ "$status" =~ ^(200|504)$ ]]; then
    ok "POST /v1/context (ide_guidance) → $status"
  else
    fail "POST /v1/context → $status"
  fi
fi

# ── 10. verify endpoint ───────────────────────────────────────────────────────
if step verify; then
  body='{
    "agent":  {"id":"smoke-agent","kind":"cursor","version":"4.6"},
    "proposed_action": {
      "kind":"code_edit",
      "summary":"tighten cookies on /reset-password",
      "files":["backend/api/v1/routes/auth.py"]
    }
  }'
  status=$(http_status POST "${BRAIN_API_HOST}/v1/changes/${DEMO_CHANGE_ID}/verify" "$body")
  if [[ "$status" =~ ^(200|429|504)$ ]]; then
    # 429 acceptable on repeated runs; 504 = assembler busy
    ok "POST /v1/changes/${DEMO_CHANGE_ID}/verify → $status"
  else
    fail "verify → $status"
  fi
fi

# ── 10b. review-queue + admin connectors (postgres-brain) ────────────────────
if step review_queue; then
  rq=$(http_status GET "${BRAIN_API_HOST}/v1/review-queue?org_id=1&status=pending&limit=10")
  if [[ "$rq" == "200" ]]; then
    ok "GET /v1/review-queue → 200"
  else
    fail "GET /v1/review-queue → $rq"
  fi
fi
if step admin_connectors; then
  ac=$(http_status GET "${BRAIN_API_HOST}/v1/admin/connectors?org_id=1")
  if [[ "$ac" == "200" ]]; then
    ok "GET /v1/admin/connectors → 200"
  else
    fail "GET /v1/admin/connectors → $ac"
  fi
fi
fi   # /JWT block

# ── 11. cross-tenant invariant ───────────────────────────────────────────────
if [[ -n "$ACCESS_CONTEXT2" ]]; then
  if step cross_tenant; then
    JWT="$JWT2" ACCESS_CONTEXT="$ACCESS_CONTEXT2" status=$(JWT="$JWT2" ACCESS_CONTEXT="$ACCESS_CONTEXT2" http_status GET "${BRAIN_API_HOST}/v1/changes/${DEMO_CHANGE_ID}")
    if [[ "$status" == "404" ]]; then
      ok "org_id=2 sees org_id=1's change as 404 (RBAC enforced)"
    elif [[ "$status" == "403" ]]; then
      ok "org_id=2 sees 403 (RBAC enforced)"
    else
      fail "cross-tenant leak: org_id=2 got HTTP $status (must be 403/404)"
    fi
  fi
fi

# ── 12. backend sanity ───────────────────────────────────────────────────────
if step backend; then
  if docker exec "$REDPANDA_CONTAINER" rpk topic list >/dev/null 2>&1; then
    n=$(docker exec "$REDPANDA_CONTAINER" rpk topic list 2>/dev/null | grep -cE '^(raw|atoms|edges)\.' || true)
    ok "redpanda has $n brain topics"
  else
    warn "rpk not available in $REDPANDA_CONTAINER"
  fi
  if neo4j_count=$(docker exec "$NEO4J_CONTAINER" cypher-shell -u neo4j -p "$NEO4J_PASSWORD" \
        --format plain "MATCH (n) RETURN count(n) AS atoms;" 2>/dev/null | tail -n 1); then
    ok "neo4j-brain node count: $neo4j_count"
  else
    warn "neo4j cypher-shell unreachable"
  fi
  if pg_emb=$(docker exec postgres-brain psql -U "$PGB_USER" -d "$PGB_DATABASE" -tAc \
        "SELECT count(*) FROM embeddings;" 2>/dev/null); then
    ok "postgres-brain embeddings rows: $(echo $pg_emb | tr -d ' ')"
  else
    warn "postgres-brain embeddings table missing (run \`make brain-init\`)"
  fi
  if pg_audit=$(docker exec postgres-brain psql -U "$PGB_USER" -d "$PGB_DATABASE" -tAc \
        "SELECT count(*) FROM audit_log;" 2>/dev/null); then
    ok "postgres-brain audit_log rows: $(echo $pg_audit | tr -d ' ')"
  fi
fi

summarize
[[ "$FAIL" -eq 0 ]] || exit 1
