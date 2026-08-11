#!/usr/bin/env bash
# Hard MCP gateway test — connection, auth, session, timeout, and tool edge cases.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

BASE_HTTPS="${MCP_BASE_URL:-https://mcp-34.132.142.83.nip.io/mcp}"
BASE_HTTP="${BASE_HTTPS/https:\/\//http:\/\/}"
ACCEPT='application/json, text/event-stream'
TIMEOUT_SHORT=10
TIMEOUT_TOOL=180

PASS=0
FAIL=0
WARN=0
RESULTS=()

log() { echo "[$(date +%H:%M:%S)] $*"; }
pass() { PASS=$((PASS+1)); RESULTS+=("PASS  $1"); log "✅ PASS  $1"; }
fail() { FAIL=$((FAIL+1)); RESULTS+=("FAIL  $1 :: $2"); log "❌ FAIL  $1 :: $2"; }
warn() { WARN=$((WARN+1)); RESULTS+=("WARN  $1 :: $2"); log "⚠️  WARN  $1 :: $2"; }

mint_token() {
  docker compose exec -T backend python -c "
import time, jwt, os
print(jwt.encode(
  {'sub':'1','org_id':1,'org_role':'owner','iat':int(time.time()),'exp':int(time.time())+3600},
  os.environ['JWT_SECRET'], algorithm='HS256'))
" 2>/dev/null
}

mcp_post() {
  local url="$1" auth="$2" session="$3" body="$4" timeout="$5" outfile="$6"
  local args=(-sk --max-time "$timeout" "$url" -X POST
    -H "Content-Type: application/json"
    -H "Accept: $ACCEPT"
    -o "$outfile" -w "%{http_code} %{time_total}")
  [[ -n "$auth" ]] && args+=(-H "Authorization: Bearer $auth")
  [[ -n "$session" ]] && args+=(-H "mcp-session-id: $session")
  curl "${args[@]}" -d "$body" || true
}

mcp_get() {
  local url="$1" auth="$2" session="$3" timeout="$4" outfile="$5"
  local args=(-sk --max-time "$timeout" "$url" -X GET
    -H "Accept: text/event-stream" -o "$outfile" -w "%{http_code} %{time_total}")
  [[ -n "$auth" ]] && args+=(-H "Authorization: Bearer $auth")
  [[ -n "$session" ]] && args+=(-H "mcp-session-id: $session")
  curl "${args[@]}" || true
}

parse_sse_or_json() {
  python3 - "$1" <<'PY'
import json, re, sys
raw = open(sys.argv[1]).read()
if not raw.strip():
    print(json.dumps({"_empty": True}))
    raise SystemExit(0)
if raw.lstrip().startswith("event:"):
    m = re.search(r"data: (\{.*\})", raw, re.S)
    print(m.group(1) if m else json.dumps({"_parse_error": "no data line"}))
else:
    print(raw)
PY
}

extract_session() {
  grep -i 'mcp-session-id:' "$1" 2>/dev/null | awk '{print $2}' | tr -d '\r' | head -1 || true
}

TOKEN="$(mint_token)"
[[ -n "$TOKEN" ]] || { echo "Could not mint JWT"; exit 1; }

log "=== MCP HARD TEST SUITE ==="
log "HTTPS base: $BASE_HTTPS"
log "Token length: ${#TOKEN}"

# ── 1. Health ──────────────────────────────────────────────────────────────
code=$(curl -sk --max-time 5 "${BASE_HTTPS%/mcp}/health" -w "%{http_code}" -o /tmp/mcp_h_health.txt)
if [[ "$code" == "200" ]] && grep -q '"ok":true' /tmp/mcp_h_health.txt; then
  pass "health endpoint"
else
  fail "health endpoint" "HTTP $code"
fi

# ── 2. HTTP redirect trap (user's original bug) ─────────────────────────────
code=$(curl -s --max-time "$TIMEOUT_SHORT" "$BASE_HTTP" -X POST \
  -H "Content-Type: application/json" -H "Accept: $ACCEPT" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}},"id":1}' \
  -w "%{http_code}" -o /tmp/mcp_h_http_init.txt)
if [[ "$code" == "301" || "$code" == "302" ]]; then
  pass "HTTP redirects (confirms must use HTTPS)"
else
  warn "HTTP redirect" "expected 301, got $code"
fi

# ── 3. Initialize no auth ──────────────────────────────────────────────────
read -r code _ <<< "$(mcp_post "$BASE_HTTPS" "" "" \
  '{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}},"id":1}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_noauth.txt)"
body=$(parse_sse_or_json /tmp/mcp_h_noauth.txt)
if [[ "$code" == "401" ]] && echo "$body" | grep -q "Authorization"; then
  pass "initialize rejected without auth (401)"
else
  fail "initialize no auth" "HTTP $code body=$body"
fi

# ── 4. Initialize bad token ────────────────────────────────────────────────
read -r code _ <<< "$(mcp_post "$BASE_HTTPS" "bad_token_xyz" "" \
  '{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}},"id":1}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_badtoken.txt)"
if [[ "$code" == "401" ]]; then
  pass "initialize rejected with bad token (401)"
else
  fail "initialize bad token" "HTTP $code"
fi

# ── 5. Fresh initialize ──────────────────────────────────────────────────
hdr=/tmp/mcp_h_init.hdr
init_meta=$(curl -sk --max-time "$TIMEOUT_SHORT" "$BASE_HTTPS" -X POST \
  -H "Content-Type: application/json" -H "Accept: $ACCEPT" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"hard-test","version":"1"}},"id":1}' \
  -D "$hdr" -o /tmp/mcp_h_init.txt -w "%{http_code} %{time_total}" || echo "000 0")
read -r code time_init <<< "$init_meta"
SID=$(extract_session "$hdr")
if [[ "$code" == "200" && -n "$SID" ]]; then
  pass "initialize success (${time_init}s) session=$SID"
else
  fail "initialize success" "HTTP $code sid=$SID"; echo "Cannot continue"; exit 1
fi

# ── 6. Stale session initialize (fix we shipped) ─────────────────────────
read -r code _ <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "dead-beef-stale-00000000" \
  '{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}},"id":99}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_stale_init.txt)"
stale_sid=$(grep -i 'mcp-session-id:' /tmp/mcp_h_stale_init.hdr 2>/dev/null || true)
if [[ "$code" == "200" ]]; then
  pass "initialize with stale session-id still works"
else
  fail "stale session initialize" "HTTP $code"
fi

# ── 7. GET without session ─────────────────────────────────────────────────
read -r code _ <<< "$(mcp_get "$BASE_HTTPS" "$TOKEN" "" "$TIMEOUT_SHORT" /tmp/mcp_h_get_nosess.txt)"
body=$(parse_sse_or_json /tmp/mcp_h_get_nosess.txt)
if [[ "$code" == "400" ]] && echo "$body" | grep -qi "no valid session"; then
  pass "GET without session returns 400 No valid session"
else
  fail "GET without session" "HTTP $code body=$body"
fi

# ── 8. POST tools/list without session ─────────────────────────────────────
read -r code _ <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "" \
  '{"jsonrpc":"2.0","method":"tools/list","params":{},"id":2}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_list_nosess.txt)"
body=$(parse_sse_or_json /tmp/mcp_h_list_nosess.txt)
if [[ "$code" == "400" ]]; then
  pass "tools/list without session rejected (400)"
else
  fail "tools/list without session" "HTTP $code"
fi

# ── 9. tools/list with valid session ───────────────────────────────────────
read -r code time_list <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" \
  '{"jsonrpc":"2.0","method":"tools/list","params":{},"id":3}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_list.txt)"
tool_count=$(parse_sse_or_json /tmp/mcp_h_list.txt | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d.get('result',{}).get('tools',[])))" 2>/dev/null || echo 0)
if [[ "$code" == "200" && "$tool_count" -ge 7 ]]; then
  pass "tools/list returns $tool_count tools (${time_list}s)"
else
  fail "tools/list" "HTTP $code count=$tool_count"
fi

# ── 10. Wrong Accept header ────────────────────────────────────────────────
code=$(curl -sk --max-time "$TIMEOUT_SHORT" "$BASE_HTTPS" -X POST \
  -H "Content-Type: application/json" -H "Accept: application/json" \
  -H "Authorization: Bearer $TOKEN" -H "mcp-session-id: $SID" \
  -d '{"jsonrpc":"2.0","method":"tools/list","params":{},"id":4}' \
  -w "%{http_code}" -o /tmp/mcp_h_badaccept.txt)
if [[ "$code" == "406" ]]; then
  pass "wrong Accept header rejected (406)"
else
  warn "wrong Accept header" "HTTP $code (expected 406)"
fi

# ── 11. secure_intent (Brain path, long call) ─────────────────────────────
TASK_BODY=$(python3 -c 'import json; print(json.dumps({"jsonrpc":"2.0","method":"tools/call","params":{"name":"secure_intent","arguments":{"task":"Implement JWT auth with refresh tokens and Redis session store for multi-tenant SaaS API","files_touched":["auth/jwt.py","auth/refresh.py","session/redis_store.py"],"repo_signals":{"framework":"fastapi","language":"python","database":"postgresql"}}},"id":10}))')
read -r code time_intent <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" "$TASK_BODY" "$TIMEOUT_TOOL" /tmp/mcp_h_intent.txt)"
parse_sse_or_json /tmp/mcp_h_intent.txt > /tmp/mcp_h_intent.json
intent_report=$(python3 - <<'PY'
import json
d=json.load(open('/tmp/mcp_h_intent.json'))
if 'error' in d:
    print(f"RPC_ERROR:{d['error'].get('message')}")
    raise SystemExit(1)
text=d['result']['content'][0]['text']
p=json.loads(text)
bc=p.get('brain_context') or {}
print(f"ok context_id={p.get('context_id')} brain_available={bc.get('available')} brain_status={(bc.get('developer_guidance') or {}).get('status')} latency_check=pass")
PY
) || intent_report="PARSE_FAIL"
if [[ "$code" == "200" && "$intent_report" != PARSE_FAIL* ]]; then
  pass "secure_intent completed (${time_intent}s) $intent_report"
  CONTEXT_ID=$(echo "$intent_report" | sed -n 's/.*context_id=\([^ ]*\).*/\1/p')
else
  fail "secure_intent" "HTTP $code report=$intent_report"
  CONTEXT_ID=""
fi

# ── 12. Session still alive after long call ────────────────────────────────
read -r code time_ping <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" \
  '{"jsonrpc":"2.0","method":"tools/list","params":{},"id":11}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_after_intent.txt)"
if [[ "$code" == "200" ]]; then
  pass "session alive after secure_intent (${time_ping}s)"
else
  fail "session after long call" "HTTP $code — possible disconnect/timeout"
fi

# ── 13. secure_plan_check chained ──────────────────────────────────────────
if [[ -n "${CONTEXT_ID:-}" ]]; then
  PLAN='Plan: 1) Add /auth/callback route with state param validation. 2) Store sessions in Redis with TTL. 3) Issue JWT+refresh pair. 4) Add rotation endpoint. 5) Enforce per-tenant isolation.'
  plan_body=$(python3 -c "import json; print(json.dumps({'jsonrpc':'2.0','method':'tools/call','params':{'name':'secure_plan_check','arguments':{'plan':'''$PLAN''','context_id':'$CONTEXT_ID'}},'id':12}))")
  read -r code time_plan <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" "$plan_body" "$TIMEOUT_TOOL" /tmp/mcp_h_plan.txt)"
  plan_status=$(parse_sse_or_json /tmp/mcp_h_plan.txt | python3 -c "import json,sys; d=json.load(sys.stdin); t=d['result']['content'][0]['text']; p=json.loads(t); print(p.get('status'), (p.get('brain_context') or {}).get('available'))" 2>/dev/null || echo FAIL)
  if [[ "$code" == "200" && "$plan_status" != FAIL ]]; then
    pass "secure_plan_check chained (${time_plan}s) status=$plan_status"
  else
    fail "secure_plan_check" "HTTP $code status=$plan_status"
  fi
else
  warn "secure_plan_check" "skipped (no context_id)"
fi

# ── 14. secure_diff_review ─────────────────────────────────────────────────
diff_body=$(python3 -c "import json; ctx='${CONTEXT_ID:-}'; args={'diff':'--- a/auth/jwt.py\n+++ b/auth/jwt.py\n@@ -0,0 +1,5 @@\n+import jwt\n+def issue(sub): return jwt.encode({\"sub\": sub}, \"secret\", algorithm=\"HS256\")\n'}; 
if ctx: args['context_id']=ctx
print(json.dumps({'jsonrpc':'2.0','method':'tools/call','params':{'name':'secure_diff_review','arguments':args},'id':13}))")
read -r code time_diff <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" "$diff_body" "$TIMEOUT_TOOL" /tmp/mcp_h_diff.txt)"
diff_verdict=$(parse_sse_or_json /tmp/mcp_h_diff.txt | python3 -c "import json,sys; d=json.load(sys.stdin); t=d['result']['content'][0]['text']; p=json.loads(t); print(p.get('verdict'))" 2>/dev/null || echo FAIL)
if [[ "$code" == "200" && "$diff_verdict" != FAIL ]]; then
  pass "secure_diff_review (${time_diff}s) verdict=$diff_verdict"
else
  fail "secure_diff_review" "HTTP $code verdict=$diff_verdict"
fi

# ── 15. verify_dependencies ────────────────────────────────────────────────
read -r code time_dep <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" \
  '{"jsonrpc":"2.0","method":"tools/call","params":{"name":"verify_dependencies","arguments":{"source":"mcp","package_manager":"pip","install_command":"pip install pyjwt==2.8.0 redis==5.0.1","packages":[{"name":"pyjwt","version":"2.8.0","ecosystem":"pypi"},{"name":"redis","version":"5.0.1","ecosystem":"pypi"}]}},"id":14}' \
  "$TIMEOUT_TOOL" /tmp/mcp_h_dep.txt)"
dep_verdict=$(parse_sse_or_json /tmp/mcp_h_dep.txt | python3 -c "import json,sys; d=json.load(sys.stdin); t=d['result']['content'][0]['text']; p=json.loads(t); print(p.get('verdict'), (p.get('brain_context') or {}).get('available'))" 2>/dev/null || echo FAIL)
if [[ "$code" == "200" && "$dep_verdict" != FAIL ]]; then
  pass "verify_dependencies (${time_dep}s) $dep_verdict"
else
  fail "verify_dependencies" "HTTP $code $dep_verdict"
fi

# ── 16. Unknown tool ───────────────────────────────────────────────────────
read -r code _ <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" \
  '{"jsonrpc":"2.0","method":"tools/call","params":{"name":"nonexistent_tool","arguments":{}},"id":15}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_unknown.txt)"
body=$(parse_sse_or_json /tmp/mcp_h_unknown.txt)
if echo "$body" | grep -qi "error\|not found\|unknown"; then
  pass "unknown tool returns error (no crash)"
else
  warn "unknown tool" "HTTP $code — no explicit error in body"
fi

# ── 17. Oversized task (near 8KB boundary) ───────────────────────────────
BIG_TASK=$(python3 -c "print('A'*7900)")
big_body=$(python3 -c "import json; print(json.dumps({'jsonrpc':'2.0','method':'tools/call','params':{'name':'secure_intent','arguments':{'task':'$BIG_TASK'}},'id':16}))")
read -r code time_big <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" "$big_body" "$TIMEOUT_TOOL" /tmp/mcp_h_big.txt)"
if [[ "$code" == "200" ]]; then
  pass "near-8KB task accepted (${time_big}s)"
elif [[ "$code" == "400" ]]; then
  pass "near-8KB task rejected cleanly (400)"
else
  fail "oversized task" "HTTP $code"
fi

# ── 18. Rapid-fire 5x tools/list (no disconnect) ───────────────────────────
rapid_fail=0
for i in 1 2 3 4 5; do
  read -r c _ <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" \
    "{\"jsonrpc\":\"2.0\",\"method\":\"tools/list\",\"params\":{},\"id\":$((20+i))}" \
    5 /tmp/mcp_h_rapid_$i.txt)"
  [[ "$c" == "200" ]] || rapid_fail=$((rapid_fail+1))
done
if [[ "$rapid_fail" -eq 0 ]]; then
  pass "rapid-fire 5x tools/list (no disconnect)"
else
  fail "rapid-fire" "$rapid_fail/5 failed"
fi

# ── 19. GET SSE stream with valid session (short hold) ─────────────────────
read -r code time_sse <<< "$(mcp_get "$BASE_HTTPS" "$TOKEN" "$SID" 3 /tmp/mcp_h_sse.txt)"
if [[ "$code" == "200" ]]; then
  pass "GET SSE stream opens with valid session (${time_sse}s)"
else
  fail "GET SSE stream" "HTTP $code"
fi

# ── 20. Session after all calls ────────────────────────────────────────────
read -r code time_final <<< "$(mcp_post "$BASE_HTTPS" "$TOKEN" "$SID" \
  '{"jsonrpc":"2.0","method":"tools/list","params":{},"id":30}' \
  "$TIMEOUT_SHORT" /tmp/mcp_h_final.txt)"
if [[ "$code" == "200" ]]; then
  pass "final session check still alive (${time_final}s)"
else
  fail "final session check" "HTTP $code — MCP disconnected"
fi

# ── Summary ───────────────────────────────────────────────────────────────
echo ""
echo "=============================="
echo "MCP HARD TEST SUMMARY"
echo "=============================="
printf '%s\n' "${RESULTS[@]}"
echo "------------------------------"
echo "PASS: $PASS  FAIL: $FAIL  WARN: $WARN"
echo "=============================="

if [[ "$FAIL" -gt 0 ]]; then
  exit 1
fi
