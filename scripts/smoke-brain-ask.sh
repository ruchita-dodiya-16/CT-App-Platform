#!/usr/bin/env bash
# =============================================================================
# scripts/smoke-brain-ask.sh
#
# Smoke test for ``POST /v1/brain/ask`` (plan §4.7). Walks every fusion
# strategy plus the semantic-search fallback by issuing one question
# crafted to deterministically hit the matching intent-router rule.
#
# Requires:
#   - curl, jq
#   - PLATFORM_JWT (a JWT trusted by the local Platform)
#   - BRAIN_ASK_ENABLED=true (and BRAIN_ENABLED=true) on the Platform.
#
# Usage:
#   scripts/smoke-brain-ask.sh
#   PLATFORM_BASE=http://localhost:8000 scripts/smoke-brain-ask.sh
# =============================================================================
set -u
set -o pipefail

PLATFORM_BASE="${PLATFORM_BASE:-http://localhost:8000}"
PLATFORM_JWT="${PLATFORM_JWT:-${BRAIN_JWT:-}}"

if [[ -z "$PLATFORM_JWT" ]]; then
  echo "error: PLATFORM_JWT (or BRAIN_JWT) must be set in env" >&2
  exit 2
fi

CURL_OPTS=(-fsS -k -H "Authorization: Bearer ${PLATFORM_JWT}" -H "Content-Type: application/json")
PASS=0
FAIL=0

green() { printf '\033[32m%s\033[0m\n' "$*"; }
red()   { printf '\033[31m%s\033[0m\n' "$*"; }

ask() {
  local label="$1"
  local question="$2"
  local expected_strategy="$3"
  local body
  body=$(jq -nc --arg q "$question" '{question:$q, budget_tokens:2000, explain:true}')
  echo
  echo "── $label ────────────────────────────────────────────────────────"
  echo "  q: $question"
  local resp
  if ! resp=$(curl "${CURL_OPTS[@]}" "${PLATFORM_BASE}/v1/brain/ask" -d "$body"); then
    red "  ✗ HTTP failed"
    FAIL=$((FAIL+1))
    return
  fi
  local got_strategy
  got_strategy=$(printf '%s' "$resp" | jq -r '.strategy_used // "?"')
  local degraded
  degraded=$(printf '%s' "$resp" | jq -r '.degraded // false')
  if [[ "$got_strategy" == "$expected_strategy" ]]; then
    green "  ✓ strategy_used=$got_strategy (degraded=$degraded)"
    PASS=$((PASS+1))
  else
    red "  ✗ expected strategy=$expected_strategy got=$got_strategy"
    printf '%s\n' "$resp" | jq '.' || true
    FAIL=$((FAIL+1))
  fi
}

ask "compliance"        "Are we SOC2 ready for prod?"            "compliance_evidence"
ask "change_view"       "why did we ship #4231?"                  "change_view"
ask "slack_qa.owner"    "who owns the auth-service?"              "slack_qa"
ask "slack_qa.findings" "findings on api-gateway"                 "slack_qa"
ask "slack_qa.similar"  "anything like last week's outage"        "slack_qa"
ask "ship_now"          "can I ship now?"                         "ship_now"
ask "design_history"    "ADR for tenant isolation"                "design_history"
ask "incident_response" "what broke yesterday in checkout?"       "incident_response"
ask "expert_finder"     "expert on neo4j?"                        "expert_finder"
ask "org_context"       "are we on track for Q3 OKRs?"            "org_context"
ask "pr_value"          "is this PR safe to merge?"               "pr_value"
ask "fallback"          "tell me something interesting"           "brain_query"

echo
echo "═════════════════════════════════════════════════════════════════"
echo "  PASS: $PASS    FAIL: $FAIL"
echo "═════════════════════════════════════════════════════════════════"
[[ "$FAIL" -eq 0 ]]
