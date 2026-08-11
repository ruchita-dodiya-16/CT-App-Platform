#!/usr/bin/env bash
# =============================================================================
# scripts/smoke-compliance-provenance.sh
#
# End-to-end smoke for the compliance + provenance + advisory verification
# stack. Brings the Brain compose overlay up, fires a synthetic webhook,
# hits every public compliance/provenance/agent-actions/verify/verify-chain
# endpoint, and prints a green/red summary.
#
# Designed to be safe to rerun. Requires:
#   - docker (or compatible)
#   - curl
#   - jq
#   - BRAIN_JWT (set in env or .env.brain) — a JWT trusted by the local
#     Brain instance for the org under test.
#
# Usage:
#   scripts/smoke-compliance-provenance.sh                 # full smoke
#   scripts/smoke-compliance-provenance.sh --no-up         # skip docker compose up
#   scripts/smoke-compliance-provenance.sh --no-webhook    # skip webhook replay
# =============================================================================

set -u
set -o pipefail   # propagate curl failures through `curl … | jq …` pipelines

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

PLATFORM_BASE="${PLATFORM_BASE:-}"   # auto-detected if empty (proxy vs direct)
# Brain-api is host-mapped to 18080 in backend/brain/docker-compose.brain.yml
# (-> container 8080). Allow override; auto-fallback handled in detect_brain_base.
BRAIN_BASE="${BRAIN_BASE:-http://localhost:18080}"
# curl options: -k tolerates the platform proxy's self-signed cert on localhost.
CURL_OPTS=(-fsS -k)
ORG_ID="${SMOKE_ORG_ID:-1}"
PERIOD="${SMOKE_PERIOD:-30d}"
PR_NUMBER="${SMOKE_PR_NUMBER:-142}"
CHANGE_ID="${SMOKE_CHANGE_ID:-PR#142}"

# Two distinct JWTs:
#   PLATFORM_JWT — signed with JWT_SECRET, used for /v1/* platform routes
#   BRAIN_JWT    — signed with BRAIN_JWT_SECRET, used for direct Brain calls
# If only one is set, we fall back (with a yellow warning) so a single-token
# smoke still produces meaningful output for one of the two surfaces.
PLATFORM_JWT="${PLATFORM_JWT:-${BRAIN_JWT:-}}"
BRAIN_JWT="${BRAIN_JWT:-${PLATFORM_JWT:-}}"

DO_UP=1
DO_WEBHOOK=1
for arg in "$@"; do
  case "$arg" in
    --no-up) DO_UP=0 ;;
    --no-webhook) DO_WEBHOOK=0 ;;
    -h|--help)
      grep '^# ' "$0" | sed 's/^# //'
      exit 0 ;;
    *) echo "unknown arg: $arg" >&2; exit 2 ;;
  esac
done

PASS=0
FAIL=0
SKIP=0

green() { printf '\033[32m%s\033[0m\n' "$*"; }
red()   { printf '\033[31m%s\033[0m\n' "$*"; }
yellow(){ printf '\033[33m%s\033[0m\n' "$*"; }

step() {
  local name="$1"; shift
  echo
  echo "── $name ────────────────────────────────────────────────────────"
  if "$@"; then
    green "  ✓ $name"
    PASS=$((PASS+1))
  else
    red "  ✗ $name"
    FAIL=$((FAIL+1))
  fi
}

skip() {
  yellow "  ↪ skipped: $1"
  SKIP=$((SKIP+1))
}

# ─── 0a. detect actual Brain base (host port may differ) ─────────────────────
probe_url() {
  local url="$1"
  curl -k -fsS -o /dev/null --max-time 2 "$url" 2>/dev/null
}

probe_brain() {
  local base="$1"
  probe_url "${base}/healthz" || probe_url "${base}/health"
}

detect_brain_base() {
  if probe_brain "$BRAIN_BASE"; then
    return 0
  fi
  local alt
  case "$BRAIN_BASE" in
    *:18080) alt="${BRAIN_BASE/:18080/:8080}" ;;
    *:8080)  alt="${BRAIN_BASE/:8080/:18080}" ;;
    *)       alt="" ;;
  esac
  if [[ -n "$alt" ]] && probe_brain "$alt"; then
    yellow "  Brain not on ${BRAIN_BASE}; auto-switched to ${alt}"
    BRAIN_BASE="$alt"
    return 0
  fi
  return 1
}

# ─── 0b. detect actual platform base (proxy vs direct) ──────────────────────
probe_platform() {
  local base="$1"
  probe_url "${base}/health" || probe_url "${base}/healthz" || probe_url "${base}/"
}

detect_platform_base() {
  if [[ -n "$PLATFORM_BASE" ]]; then
    if probe_platform "$PLATFORM_BASE"; then
      return 0
    fi
    yellow "  Platform not reachable at user-supplied ${PLATFORM_BASE} — trying defaults"
  fi
  local candidates=(
    "https://localhost/api"
    "http://localhost:8000"
    "http://localhost/api"
  )
  for cand in "${candidates[@]}"; do
    if probe_platform "$cand"; then
      PLATFORM_BASE="$cand"
      return 0
    fi
  done
  return 1
}

# ─── 1. compose up ───────────────────────────────────────────────────────────
compose_up() {
  if [[ "$DO_UP" -eq 0 ]]; then
    skip "docker compose up (--no-up)"
    return 0
  fi
  if detect_brain_base; then
    yellow "  Brain already healthy at ${BRAIN_BASE} — skipping compose up"
    return 0
  fi
  if ! command -v docker >/dev/null 2>&1; then
    red "  docker not on PATH — cannot bring Brain up"
    return 1
  fi
  ( cd "$ROOT" && docker compose -f backend/brain/docker-compose.brain.yml up -d ) || return 1
  return 0
}

# ─── 2. health check loop ────────────────────────────────────────────────────
wait_healthy() {
  for i in $(seq 1 60); do
    if detect_brain_base; then
      return 0
    fi
    sleep 2
  done
  red "  Brain did not come up healthy in 120s at ${BRAIN_BASE} (or alternate)"
  return 1
}

# ─── 3. helpers ───────────────────────────────────────────────────────────────
brain_auth_header() {
  if [[ -n "${BRAIN_JWT:-}" ]]; then
    echo "-H Authorization: Bearer ${BRAIN_JWT}"
  fi
}

platform_auth_header() {
  if [[ -n "${PLATFORM_JWT:-}" ]]; then
    echo "-H Authorization: Bearer ${PLATFORM_JWT}"
  fi
}

curl_brain() {
  # shellcheck disable=SC2046
  curl "${CURL_OPTS[@]}" $(brain_auth_header) "$@"
}

curl_platform() {
  # shellcheck disable=SC2046
  curl "${CURL_OPTS[@]}" $(platform_auth_header) "$@"
}

# ─── 4. webhook replay ───────────────────────────────────────────────────────
replay_webhook() {
  if [[ "$DO_WEBHOOK" -eq 0 ]]; then
    skip "webhook replay (--no-webhook)"
    return 0
  fi
  local payload='{
    "action": "opened",
    "number": '"$PR_NUMBER"',
    "pull_request": {
      "number": '"$PR_NUMBER"',
      "head": {"sha": "deadbeefcafe1234", "ref": "feature/smoke"},
      "base": {"sha": "1234deadbeefcafe", "ref": "main"},
      "user": {"login": "alice"}
    },
    "repository": {"full_name": "cognitivtrust/platform", "name": "platform", "id": 1}
  }'
  curl "${CURL_OPTS[@]}" -X POST -H 'Content-Type: application/json' \
    -H 'X-Hub-Signature-256: sha256=test' \
    -d "$payload" \
    "${PLATFORM_BASE}/v1/plugins/github/webhooks" >/dev/null
}

# ─── 5. endpoint coverage ────────────────────────────────────────────────────
hit_brain_compliance_coverage()  { curl_brain "${BRAIN_BASE}/v1/compliance/coverage?framework=soc2&since=${PERIOD}" | jq '.overall_coverage_pct' >/dev/null; }
hit_brain_compliance_evidence()  { curl_brain -X POST -H 'Content-Type: application/json' "${BRAIN_BASE}/v1/compliance/evidence" -d '{"framework":"soc2","period":"'"$PERIOD"'"}' | jq '.chain_hash' >/dev/null; }
hit_brain_verify_chain()         { curl_brain -X POST "${BRAIN_BASE}/v1/compliance/verify-chain" -d '{}' -H 'Content-Type: application/json' | jq '.valid' >/dev/null; }
hit_brain_agent_actions()        { curl_brain "${BRAIN_BASE}/v1/agent-actions?org_id=${ORG_ID}&limit=10" | jq '.count' >/dev/null; }
hit_platform_metrics_summary()   { curl_platform "${PLATFORM_BASE}/v1/metrics/compliance/summary?period_days=30" | jq '.enabled' >/dev/null; }
hit_platform_metrics_gaps()      { curl_platform "${PLATFORM_BASE}/v1/metrics/compliance/gaps?period_days=30" | jq '.enabled' >/dev/null; }
hit_platform_trust_score()       { curl_platform "${PLATFORM_BASE}/v1/metrics/governance/trust-score?period_days=30" | jq '.enabled' >/dev/null; }
hit_platform_rollback_rate()     { curl_platform "${PLATFORM_BASE}/v1/metrics/governance/agent-rollback-rate?period_days=30" | jq '.enabled' >/dev/null; }
hit_platform_heatmap()           { curl_platform "${PLATFORM_BASE}/v1/metrics/governance/risk-heatmap?period_days=30" | jq '.enabled' >/dev/null; }
hit_platform_violations()        { curl_platform "${PLATFORM_BASE}/v1/metrics/governance/policy-violations?period_days=30" | jq '.enabled' >/dev/null; }
hit_platform_deploy_outcomes()   { curl_platform "${PLATFORM_BASE}/v1/metrics/governance/deployment-outcomes?period_days=30" | jq '.enabled' >/dev/null; }
hit_platform_verify_change()     { curl_platform "${PLATFORM_BASE}/v1/metrics/governance/verification/$(printf %s "$CHANGE_ID" | jq -sRr @uri)" | jq '.enabled' >/dev/null; }
hit_platform_verify_chain()      { curl_platform -X POST "${PLATFORM_BASE}/v1/compliance/verify-chain" -d '{}' -H 'Content-Type: application/json' | jq '.valid' >/dev/null; }

# ─── run ─────────────────────────────────────────────────────────────────────
if ! detect_platform_base; then
  red "Platform not reachable on any default base — set PLATFORM_BASE and retry"
  exit 1
fi
echo "Smoke target: platform=${PLATFORM_BASE}  brain=${BRAIN_BASE}  org_id=${ORG_ID}"
if [[ -z "${PLATFORM_JWT:-}" ]]; then
  yellow "  PLATFORM_JWT not set — platform-route assertions will likely 401"
fi
if [[ -z "${BRAIN_JWT:-}" ]]; then
  yellow "  BRAIN_JWT not set — direct Brain calls will likely 401"
fi
if [[ -n "${PLATFORM_JWT:-}" ]] && [[ -n "${BRAIN_JWT:-}" ]] && [[ "$PLATFORM_JWT" == "$BRAIN_JWT" ]]; then
  yellow "  PLATFORM_JWT and BRAIN_JWT are the same value — only the surface whose secret matches will accept it"
fi

step "docker compose up (Brain stack)" compose_up
step "Brain health"                    wait_healthy
step "Webhook replay"                  replay_webhook
step "Brain · /compliance/coverage"    hit_brain_compliance_coverage
step "Brain · /compliance/evidence"    hit_brain_compliance_evidence
step "Brain · /compliance/verify-chain" hit_brain_verify_chain
step "Brain · /agent-actions"          hit_brain_agent_actions
step "Platform · metrics/compliance/summary" hit_platform_metrics_summary
step "Platform · metrics/compliance/gaps"    hit_platform_metrics_gaps
step "Platform · governance/trust-score"     hit_platform_trust_score
step "Platform · governance/agent-rollback"  hit_platform_rollback_rate
step "Platform · governance/risk-heatmap"    hit_platform_heatmap
step "Platform · governance/policy-violations" hit_platform_violations
step "Platform · governance/deployment-outcomes" hit_platform_deploy_outcomes
step "Platform · governance/verification/{change_id}" hit_platform_verify_change
step "Platform · /v1/compliance/verify-chain (proxy)" hit_platform_verify_chain

echo
echo "==================================="
echo " SUMMARY"
echo "  PASS : $PASS"
echo "  FAIL : $FAIL"
echo "  SKIP : $SKIP"
echo "==================================="
if [[ "$FAIL" -gt 0 ]]; then
  red "Smoke FAILED"
  exit 1
fi
green "Smoke PASSED"
