#!/usr/bin/env bash
# =============================================================================
# Brain Demo Data-Flow Test
# Produces realistic events to all four raw.* topics and verifies that
# extractors create atoms in Neo4j within the expected latency window.
#
# Usage:  bash brain/scripts/demo_data_flow_test.sh
# Prereq: docker compose up (all Brain containers healthy),
#         Neo4j on localhost:7474, Brain API on localhost:18080
# =============================================================================
set -euo pipefail

# ── Configuration ────────────────────────────────────────────────────────────
NEO4J_USER="${NEO4J_USER:-neo4j}"
NEO4J_PASS="${NEO4J_PASSWORD:-brain-neo4j-please-change}"
NEO4J_HTTP="http://localhost:7474"
BRAIN_API="http://localhost:18080"
REDPANDA_CONTAINER="${REDPANDA_CONTAINER:-redpanda}"
POLL_INTERVAL=3
MAX_WAIT=60
CHANGE_ID="chg_demo_$(date +%s)"
TS_NOW="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
TS_EPOCH="$(date +%s).000001"

GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
fail()  { echo -e "${RED}[FAIL]${NC}  $*"; }

# ── Helper: Cypher query via Neo4j HTTP API ──────────────────────────────────
cypher() {
  curl -sf -u "${NEO4J_USER}:${NEO4J_PASS}" \
    -H "Content-Type: application/json" \
    "${NEO4J_HTTP}/db/neo4j/tx/commit" \
    -d "{\"statements\":[{\"statement\":\"$1\"}]}" 2>/dev/null
}

rpk_produce() {
  local topic="$1"; shift
  printf '%s\n' "$@" | docker exec -i "$REDPANDA_CONTAINER" rpk topic produce "$topic" --key "1"
}

# ── Pre-flight checks ───────────────────────────────────────────────────────
info "Running pre-flight checks..."

if ! curl -sf "${NEO4J_HTTP}" >/dev/null 2>&1; then
  fail "Neo4j HTTP not reachable at ${NEO4J_HTTP}"
  exit 1
fi
ok "Neo4j HTTP reachable"

if ! curl -sf "${BRAIN_API}/health" >/dev/null 2>&1; then
  fail "Brain API not reachable at ${BRAIN_API}"
  exit 1
fi
ok "Brain API healthy"

if ! docker exec "$REDPANDA_CONTAINER" rpk topic list >/dev/null 2>&1; then
  fail "Redpanda container '${REDPANDA_CONTAINER}' not accessible"
  exit 1
fi
ok "Redpanda accessible"

echo ""
info "Using Change-ID: ${CHANGE_ID}"
echo "========================================================================"

# ── Snapshot: count atoms before ─────────────────────────────────────────────
BEFORE_COUNT=$(cypher "MATCH (n:Atom) RETURN count(n) as c" | python3 -c "import sys,json; print(json.load(sys.stdin)['results'][0]['data'][0]['row'][0])" 2>/dev/null || echo "0")
info "Atoms before injection: ${BEFORE_COUNT}"
echo ""

# =============================================================================
# STEP 1: Produce test GitHub PR event → raw.git
# =============================================================================
info "Step 1: Producing GitHub PR event to raw.git ..."
rpk_produce raw.git "{\"kind\":\"pr_open\",\"org_id\":1,\"repo\":\"cognitivtrust/platform\",\"pull_request\":{\"number\":999,\"title\":\"feat: add real-time monitoring dashboard\",\"body\":\"Adds Prometheus metrics endpoint and Grafana dashboard. <!-- change-id: ${CHANGE_ID} -->\",\"user\":{\"login\":\"jimil\"},\"head\":{\"ref\":\"feat/${CHANGE_ID}\",\"sha\":\"abc123def456\"},\"base\":{\"ref\":\"main\"},\"html_url\":\"https://github.com/cognitivtrust/platform/pull/999\"},\"actor\":\"jimil\",\"event_time\":\"${TS_NOW}\",\"files\":[{\"filename\":\"brain/api/brain_api/metrics.py\",\"status\":\"modified\",\"path\":\"brain/api/brain_api/metrics.py\",\"content\":\"from prometheus_client import Counter, Histogram\"}],\"diff\":\"\"}"
ok "GitHub PR event produced (PR #999, change_id=${CHANGE_ID})"

# =============================================================================
# STEP 2: Produce test Slack message → raw.chat
# =============================================================================
info "Step 2: Producing Slack message to raw.chat ..."
rpk_produce raw.chat "{\"kind\":\"message\",\"org_id\":1,\"channel\":\"engineering\",\"user\":\"jimil\",\"text\":\"Hey team - the new Brain monitoring dashboard is ready for review. PR #999 adds Prometheus metrics. ${CHANGE_ID} should help us catch issues before they impact IDE guidance.\",\"ts\":\"${TS_EPOCH}\",\"thread_ts\":null,\"event_time\":\"${TS_EPOCH}\"}"
ok "Slack message produced (channel: engineering)"

# =============================================================================
# STEP 3: Produce test IDE hook event → raw.ide
# =============================================================================
info "Step 3: Producing IDE hook event to raw.ide ..."
rpk_produce raw.ide "{\"kind\":\"beforeSubmitPrompt\",\"org_id\":1,\"actor\":\"jimil\",\"ide_kind\":\"cursor\",\"prompt_text\":\"Add error handling to the metrics collection endpoint to gracefully handle Prometheus connection failures\",\"selected_files\":[\"brain/api/brain_api/metrics.py\"],\"change_id\":\"${CHANGE_ID}\",\"event_time\":\"${TS_NOW}\"}"
ok "IDE hook event produced (cursor prompt)"

# =============================================================================
# STEP 4: Produce governance verdict → raw.governance
# =============================================================================
info "Step 4: Producing governance verdict to raw.governance ..."
rpk_produce raw.governance "{\"kind\":\"verdict\",\"org_id\":1,\"surface\":\"ide_hook\",\"actor\":\"jimil\",\"policy_id\":\"sec-001\",\"verdict\":\"pass\",\"severity\":\"low\",\"confidence\":0.95,\"summary\":\"Code change adds metrics collection, no secrets or sensitive data detected\",\"rationale\":\"Automated scan found no hardcoded credentials, API keys, or PII in the proposed change.\",\"change_id\":\"${CHANGE_ID}\",\"event_time\":\"${TS_NOW}\",\"repo\":\"cognitivtrust/platform\",\"paths\":[\"brain/api/brain_api/metrics.py\"]}"
ok "Governance verdict produced (policy: sec-001, verdict: pass)"

echo ""
echo "========================================================================"
info "All 4 test events produced. Waiting for extractors to process..."
echo "========================================================================"

# =============================================================================
# STEP 5: Poll Neo4j for new atoms (with timeout)
# =============================================================================
QUERY_DEMO="MATCH (n:Atom) WHERE n.change_id = '${CHANGE_ID}' RETURN labels(n) as type, n.id as id, n.type as atom_type ORDER BY n.id"

elapsed=0
found=0
while [ $elapsed -lt $MAX_WAIT ]; do
  sleep $POLL_INTERVAL
  elapsed=$((elapsed + POLL_INTERVAL))

  result=$(cypher "$QUERY_DEMO" 2>/dev/null || echo '{"results":[{"data":[]}]}')
  found=$(echo "$result" | python3 -c "import sys,json; print(len(json.load(sys.stdin)['results'][0]['data']))" 2>/dev/null || echo "0")

  info "  [${elapsed}s] Atoms with change_id=${CHANGE_ID}: ${found}"

  if [ "$found" -ge 4 ]; then
    break
  fi
done

echo ""
echo "========================================================================"
info "RESULTS"
echo "========================================================================"

AFTER_COUNT=$(cypher "MATCH (n:Atom) RETURN count(n) as c" | python3 -c "import sys,json; print(json.load(sys.stdin)['results'][0]['data'][0]['row'][0])" 2>/dev/null || echo "0")
NEW_ATOMS=$((AFTER_COUNT - BEFORE_COUNT))

echo ""
info "Total atoms before: ${BEFORE_COUNT}"
info "Total atoms after:  ${AFTER_COUNT}"
info "New atoms created:  ${NEW_ATOMS}"
echo ""

if [ "$found" -ge 4 ]; then
  ok "Pipeline is working! Found ${found} atoms linked to ${CHANGE_ID}"
elif [ "$found" -ge 2 ]; then
  warn "Partial success: ${found} atoms found (expected >= 4). Some extractors may be slow."
else
  fail "Only ${found} atoms found (expected >= 4). Pipeline may be broken."
fi

# Show the actual atoms created
echo ""
info "Atoms linked to ${CHANGE_ID}:"
echo "------------------------------------------------------------------------"
cypher "$QUERY_DEMO" | python3 -c "
import sys, json
data = json.load(sys.stdin)['results'][0]['data']
for row in data:
    labels = row['row'][0]
    atom_id = row['row'][1]
    atom_type = row['row'][2]
    label = labels[-1] if labels else '?'
    print(f'  {label:<30s} id={atom_id}  type={atom_type}')
" 2>/dev/null || warn "Could not parse atom results"

# Check for edges too
echo ""
info "Edges connected to demo atoms:"
echo "------------------------------------------------------------------------"
EDGE_QUERY="MATCH (n:Atom {change_id: '${CHANGE_ID}'})-[r]-(m:Atom) RETURN n.id as src, type(r) as rel, m.id as dst LIMIT 20"
cypher "$EDGE_QUERY" | python3 -c "
import sys, json
data = json.load(sys.stdin)['results'][0]['data']
if not data:
    print('  (no edges yet — linkers may still be processing)')
for row in data:
    print(f'  {row[\"row\"][0]} --[{row[\"row\"][1]}]--> {row[\"row\"][2]}')
" 2>/dev/null || warn "Could not parse edge results"

# Show extractor health
echo ""
info "Consumer group lag (should be 0 after processing):"
echo "------------------------------------------------------------------------"
for group in github_extractor slack_extractor ide_extractor governance_extractor; do
  lag=$(docker exec "$REDPANDA_CONTAINER" rpk group describe "brain-extractor.${group}" 2>/dev/null | grep "TOTAL-LAG" | awk '{print $2}')
  echo "  brain-extractor.${group}: lag=${lag:-unknown}"
done

echo ""
echo "========================================================================"
if [ "$found" -ge 4 ]; then
  ok "Demo data-flow test PASSED (${found} atoms, ${NEW_ATOMS} total new)"
else
  warn "Demo data-flow test completed with partial results (${found}/4+ atoms)"
  warn "Check extractor logs: docker logs brain-extractor-stream --tail 30"
fi
echo "========================================================================"
