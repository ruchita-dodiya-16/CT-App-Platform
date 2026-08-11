#!/usr/bin/env bash
# Minimal health check for Slack/GitHub webhooks → outbox → brain-api → Redpanda → Neo4j.
# Usage: bash scripts/brain-pipeline-check.sh
set -u -o pipefail

RED=$'\033[0;31m'; GRN=$'\033[0;32m'; YEL=$'\033[0;33m'; NC=$'\033[0m'
ok()  { printf "  ${GRN}✓${NC} %s\n" "$1"; }
warn(){ printf "  ${YEL}!${NC} %s\n" "$1"; }
bad() { printf "  ${RED}✗${NC} %s\n" "$1"; FAIL=1; }

FAIL=0
NEO4J_CONTAINER="${NEO4J_CONTAINER:-neo4j-brain-fresh}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-brain-neo4j-please-change}"

echo "Brain pipeline check"
echo "===================="

# ngrok (user-managed)
if command -v ngrok >/dev/null 2>&1; then
  if curl -sf http://127.0.0.1:4040/api/tunnels >/dev/null 2>&1; then
    url=$(curl -sf http://127.0.0.1:4040/api/tunnels | python3 -c "
import json,sys
d=json.load(sys.stdin)
for t in d.get('tunnels',[]):
  if t.get('proto')=='https':
    print(t['public_url']); break
" 2>/dev/null || true)
    if [[ -n "${url:-}" ]]; then
      ok "ngrok HTTPS tunnel: ${url}"
      echo "     GitHub webhook: ${url}/api/webhooks/github"
      echo "     Slack events:   ${url}/api/webhooks/slack/events"
    else
      warn "ngrok API up but no HTTPS tunnel — start: ngrok http https://localhost:443"
    fi
  else
    warn "ngrok not running (optional) — start: ngrok http https://localhost:443"
  fi
else
  warn "ngrok not installed — install and expose https://localhost for webhooks"
fi

# Platform ingest env
for c in backend celery-beat; do
  if docker ps --format '{{.Names}}' | grep -qx "$c"; then
    enabled=$(docker exec "$c" printenv BRAIN_INGEST_ENABLED 2>/dev/null || echo "")
    secret=$(docker exec "$c" printenv BRAIN_INGEST_SHARED_SECRET_CURRENT 2>/dev/null || echo "")
    if [[ "$enabled" == "true" && -n "$secret" ]]; then
      ok "$c BRAIN_INGEST_ENABLED=true, secret set"
    else
      bad "$c ingest misconfigured (enabled=${enabled:-?} secret=${secret:-empty})"
    fi
  else
    warn "container $c not running"
  fi
done

if docker ps --format '{{.Names}}' | grep -qx brain-api; then
  uri=$(docker exec brain-api printenv NEO4J_URI 2>/dev/null || echo "")
  sec=$(docker exec brain-api printenv BRAIN_INGEST_SHARED_SECRET_CURRENT 2>/dev/null || echo "")
  [[ "$uri" == *neo4j-brain-fresh* ]] && ok "brain-api NEO4J_URI=$uri" || warn "brain-api NEO4J_URI=$uri (expected neo4j-brain-fresh)"
  [[ -n "$sec" ]] && ok "brain-api ingest secret set" || bad "brain-api missing BRAIN_INGEST_SHARED_SECRET_CURRENT"
fi

# Postgres: webhooks + outbox
if docker ps --format '{{.Names}}' | grep -qx postgres; then
  wh=$(docker exec postgres psql -U ct_user -d cognitivtrust -tAc "SELECT count(*) FROM webhook_events;" 2>/dev/null || echo "?")
  ob=$(docker exec postgres psql -U ct_user -d cognitivtrust -tAc "SELECT status||':'||count(*) FROM brain_outbox_events GROUP BY status ORDER BY status;" 2>/dev/null | tr '\n' ' ')
  ok "webhook_events count=${wh}"
  [[ -n "$ob" ]] && ok "brain_outbox: $ob" || warn "brain_outbox_events empty or missing"
fi

# Redpanda raw topics
if docker ps --format '{{.Names}}' | grep -qx redpanda; then
  git_hw=$(docker exec redpanda rpk topic describe raw.git -p 2>/dev/null | awk 'NR==2{print $NF}')
  chat_hw=$(docker exec redpanda rpk topic describe raw.chat -p 2>/dev/null | awk 'NR==2{print $NF}')
  ok "raw.git HW=${git_hw:-?}  raw.chat HW=${chat_hw:-?}"
fi

# Neo4j atom counts
if docker ps --format '{{.Names}}' | grep -qx "$NEO4J_CONTAINER"; then
  ext=$(docker exec "$NEO4J_CONTAINER" cypher-shell -u neo4j -p "$NEO4J_PASSWORD" \
    "MATCH (n:ExternalIntelAtom) RETURN count(n);" 2>/dev/null | tail -1 | tr -d ' ')
  disc=$(docker exec "$NEO4J_CONTAINER" cypher-shell -u neo4j -p "$NEO4J_PASSWORD" \
    "MATCH (n:DiscussionAtom) RETURN count(n);" 2>/dev/null | tail -1 | tr -d ' ')
  ok "${NEO4J_CONTAINER}: ExternalIntelAtom=${ext:-?} DiscussionAtom=${disc:-?}"
else
  bad "${NEO4J_CONTAINER} not running"
fi

# Polling beat writable schedule
if docker ps --format '{{.Names}}' | grep -qx brain-extractor-polling; then
  if docker logs brain-extractor-polling 2>&1 | tail -200 | grep -q "celerybeat-schedule"; then
    if docker logs brain-extractor-polling 2>&1 | tail -200 | grep -qi "permission denied.*celerybeat"; then
      bad "brain-extractor-polling celerybeat permission error (rebuild/recreate with /tmp schedule)"
    else
      ok "brain-extractor-polling running"
    fi
  else
    ok "brain-extractor-polling running"
  fi
fi

echo
if [[ "$FAIL" -eq 0 ]]; then
  echo "All checks passed."
  exit 0
fi
echo "Some checks failed."
exit 1
