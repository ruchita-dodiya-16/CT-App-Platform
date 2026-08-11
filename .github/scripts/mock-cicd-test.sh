#!/usr/bin/env bash
# =============================================================================
# mock-cicd-test.sh — Local simulation of the CI/CD `prepare` deploy gate.
#
# Reproduces the exact logic from cicd.yml `prepare` → deploy-* conditions
# without touching GitHub or running any containers.
#
# Usage:
#   bash .github/scripts/mock-cicd-test.sh                  # test current HEAD
#   bash .github/scripts/mock-cicd-test.sh workflow_dispatch # simulate manual trigger
#   bash .github/scripts/mock-cicd-test.sh push <commit>     # test a specific commit
#
# Exit code: 0 if all assertions pass, 1 if any fail.
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

# ── colours ──────────────────────────────────────────────────────────────────
GRN=$'\033[0;32m'; RED=$'\033[0;31m'; YEL=$'\033[0;33m'
CYN=$'\033[0;36m'; BLD=$'\033[1m'; DIM=$'\033[2m'; NC=$'\033[0m'
PASS=0; FAIL=0

ok()   { printf "  ${GRN}✓${NC} %s\n" "$1"; PASS=$((PASS+1)); }
fail() { printf "  ${RED}✗${NC} %s\n" "$1"; FAIL=$((FAIL+1)); }
info() { printf "  ${DIM}→ %s${NC}\n" "$1"; }
section() { echo; printf "${CYN}${BLD}▶ %s${NC}\n" "$1"; }

# ── args ─────────────────────────────────────────────────────────────────────
EVENT="${1:-push}"           # push | workflow_dispatch
TARGET_COMMIT="${2:-HEAD}"   # git ref to test against

# ── reproduce prepare outputs ─────────────────────────────────────────────────
section "Simulating prepare job (event=$EVENT, commit=$TARGET_COMMIT)"

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
SHORT_SHA="$(git rev-parse --short "$TARGET_COMMIT")"
COMMIT_MSG="$(git log -1 --format='%s' "$TARGET_COMMIT")"

info "Branch:     $BRANCH"
info "Commit:     $SHORT_SHA  \"$COMMIT_MSG\""
info "Event:      $EVENT"

# ── branch routing (mirrors prepare step) ─────────────────────────────────────
IS_MAIN=false; IS_DEVELOP=false; IS_LOCAL_DEV=false; IS_BUILD_COMMIT=false
case "$BRANCH" in
  main-v2)           IS_MAIN=true ;;
  develop-v2)        IS_DEVELOP=true ;;
  local-develop-v2)  IS_LOCAL_DEV=true ;;
  *)
    if echo "$COMMIT_MSG" | grep -q "^build:"; then IS_BUILD_COMMIT=true; fi ;;
esac

info "is_main=$IS_MAIN  is_develop=$IS_DEVELOP  is_local_dev=$IS_LOCAL_DEV  is_build=$IS_BUILD_COMMIT"

# ── version change detection (exact copy of prepare shell logic) ──────────────
PROD_VER_CHANGED=false; DEMO_VER_CHANGED=false; LOCAL_DEV_VER_CHANGED=false

if [ "$EVENT" = "workflow_dispatch" ]; then
  PROD_VER_CHANGED=true
  DEMO_VER_CHANGED=true
  LOCAL_DEV_VER_CHANGED=true
  info "workflow_dispatch → all version gates bypassed"
elif git -C "$REPO_ROOT" rev-parse "${TARGET_COMMIT}~1" >/dev/null 2>&1; then
  FILE_DIFF=$(git diff "${TARGET_COMMIT}~1" "${TARGET_COMMIT}" -- deploy/DEPLOY_VERSION 2>/dev/null || true)
  echo "$FILE_DIFF" | grep -q '^+PRODUCTION_VERSION='  && PROD_VER_CHANGED=true  || true
  echo "$FILE_DIFF" | grep -q '^+DEMO_VERSION='        && DEMO_VER_CHANGED=true  || true
  echo "$FILE_DIFF" | grep -q '^+LOCAL_DEV_VERSION='   && LOCAL_DEV_VER_CHANGED=true || true
  if [ -n "$FILE_DIFF" ]; then
    info "deploy/DEPLOY_VERSION changed in this commit"
  else
    info "deploy/DEPLOY_VERSION not changed in this commit"
  fi
else
  ADDED=$(git show --name-only --format="" "${TARGET_COMMIT}" | grep "^deploy/DEPLOY_VERSION$" || true)
  if [ -n "$ADDED" ]; then
    PROD_VER_CHANGED=true; DEMO_VER_CHANGED=true; LOCAL_DEV_VER_CHANGED=true
    info "⚠  First-ever commit — DEPLOY_VERSION introduced → all gates opened"
  else
    info "First-ever commit — DEPLOY_VERSION not touched, gates closed"
  fi
fi

info "version_changed: PROD=$PROD_VER_CHANGED  DEMO=$DEMO_VER_CHANGED  LOCAL=$LOCAL_DEV_VER_CHANGED"

# ── read current version numbers ──────────────────────────────────────────────
PROD_VER=""; DEMO_VER=""; LOCAL_VER=""
if [ -f "deploy/DEPLOY_VERSION" ]; then
  PROD_VER=$(grep  '^PRODUCTION_VERSION=' deploy/DEPLOY_VERSION | cut -d= -f2- | tr -d ' ')
  DEMO_VER=$(grep  '^DEMO_VERSION='       deploy/DEPLOY_VERSION | cut -d= -f2- | tr -d ' ')
  LOCAL_VER=$(grep '^LOCAL_DEV_VERSION='  deploy/DEPLOY_VERSION | cut -d= -f2- | tr -d ' ')
fi
info "versions:       PROD=$PROD_VER  DEMO=$DEMO_VER  LOCAL=$LOCAL_VER"

# ── simulate job-level `if:` for each deploy job ──────────────────────────────
section "Deploy gate decisions"

# deploy-production
PROD_DEPLOYS=false
if $IS_MAIN; then
  if $PROD_VER_CHANGED || [ "$EVENT" = "workflow_dispatch" ]; then
    PROD_DEPLOYS=true
  fi
fi

# deploy-demo
DEMO_DEPLOYS=false
if $IS_DEVELOP; then
  if $DEMO_VER_CHANGED || [ "$EVENT" = "workflow_dispatch" ]; then
    DEMO_DEPLOYS=true
  fi
fi

# deploy-local-dev
LOCAL_DEPLOYS=false
if $IS_LOCAL_DEV; then
  if $LOCAL_DEV_VER_CHANGED || [ "$EVENT" = "workflow_dispatch" ]; then
    LOCAL_DEPLOYS=true
  fi
fi

printf "  %-26s %s\n" "deploy-production" "$(  $PROD_DEPLOYS  && echo "${GRN}WOULD DEPLOY${NC} (PRODUCTION v${PROD_VER})"  || echo "${DIM}skip${NC}")"
printf "  %-26s %s\n" "deploy-demo"       "$(  $DEMO_DEPLOYS  && echo "${GRN}WOULD DEPLOY${NC} (DEMO v${DEMO_VER})"        || echo "${DIM}skip${NC}")"
printf "  %-26s %s\n" "deploy-local-dev"  "$( $LOCAL_DEPLOYS  && echo "${GRN}WOULD DEPLOY${NC} (LOCAL-DEV v${LOCAL_VER})"  || echo "${DIM}skip${NC}")"

# ── scenario assertions ───────────────────────────────────────────────────────
section "Assertions for current state"

case "$EVENT" in
  push)
    # On push without version bump: only the branch's environment should deploy,
    # and only if its version line actually changed.
    if $IS_LOCAL_DEV; then
      if $LOCAL_DEV_VER_CHANGED; then
        ok "LOCAL-DEV deploys because LOCAL_DEV_VERSION changed"
      else
        ok "LOCAL-DEV skips — LOCAL_DEV_VERSION not bumped in this commit (correct gate)"
      fi
      $PROD_DEPLOYS && fail "PRODUCTION should NOT deploy on local-develop-v2 push" || ok "PRODUCTION correctly skipped on local-develop-v2"
      $DEMO_DEPLOYS && fail "DEMO should NOT deploy on local-develop-v2 push" || ok "DEMO correctly skipped on local-develop-v2"
    fi

    if $IS_DEVELOP; then
      $PROD_DEPLOYS && fail "PRODUCTION should NOT deploy on develop-v2 push" || ok "PRODUCTION correctly skipped on develop-v2"
      $LOCAL_DEPLOYS && fail "LOCAL-DEV should NOT deploy on develop-v2 push" || ok "LOCAL-DEV correctly skipped on develop-v2"
    fi

    if $IS_MAIN; then
      $DEMO_DEPLOYS && fail "DEMO should NOT deploy on main-v2 push" || ok "DEMO correctly skipped on main-v2"
      $LOCAL_DEPLOYS && fail "LOCAL-DEV should NOT deploy on main-v2 push" || ok "LOCAL-DEV correctly skipped on main-v2"
    fi

    if ! $IS_MAIN && ! $IS_DEVELOP && ! $IS_LOCAL_DEV; then
      $PROD_DEPLOYS && fail "PRODUCTION should NOT deploy on feature branch" || ok "PRODUCTION correctly skipped on feature branch"
      $DEMO_DEPLOYS && fail "DEMO should NOT deploy on feature branch" || ok "DEMO correctly skipped on feature branch"
      $LOCAL_DEPLOYS && fail "LOCAL-DEV should NOT deploy on feature branch" || ok "LOCAL-DEV correctly skipped on feature branch"
    fi
    ;;

  workflow_dispatch)
    # Manual trigger on local-develop-v2: only local-dev should deploy.
    if $IS_LOCAL_DEV; then
      $LOCAL_DEPLOYS && ok "LOCAL-DEV deploys on workflow_dispatch (intended)" \
                     || fail "LOCAL-DEV should deploy on workflow_dispatch"
      $PROD_DEPLOYS  && fail "PRODUCTION must not deploy from local-develop-v2 workflow_dispatch" \
                     || ok "PRODUCTION correctly skipped (wrong branch)"
      $DEMO_DEPLOYS  && fail "DEMO must not deploy from local-develop-v2 workflow_dispatch" \
                     || ok "DEMO correctly skipped (wrong branch)"
    fi
    ;;
esac

# ── known edge cases ──────────────────────────────────────────────────────────
section "Edge case checks"

# Check for first-commit vulnerability
if ! git rev-parse "${TARGET_COMMIT}~1" >/dev/null 2>&1; then
  fail "[B-EC1] First-ever commit: if DEPLOY_VERSION exists, ALL three gates open (all envs deploy)"
  info "  Fix: treat first commit same as 'no change' when no previous commit exists"
else
  ok "Not first-ever commit — first-commit edge case not applicable"
fi

# Check for DEPLOY_VERSION existing
if [ ! -f "deploy/DEPLOY_VERSION" ]; then
  fail "[B-EC2] deploy/DEPLOY_VERSION missing — prepare step cannot read version numbers"
else
  ok "deploy/DEPLOY_VERSION present"
fi

# Warn about workflow_dispatch always bypassing
  if [ "$EVENT" = "workflow_dispatch" ]; then
  printf "  ${YEL}!${NC} workflow_dispatch always deploys — this is the most likely cause of\n"
  printf "    unexpected deploys when no version was bumped. Use it intentionally.\n"
  printf "  ${YEL}!${NC} To distinguish manual vs version-bump deploys, check the GitHub Actions\n"
  printf "    run trigger column (shows 'push' vs 'workflow_dispatch').\n"
fi

# Check all-version-changed on file introduction (harmless but noisy)
if git rev-parse "${TARGET_COMMIT}~1" >/dev/null 2>&1; then
  FILE_DIFF_CHECK=$(git diff "${TARGET_COMMIT}~1" "${TARGET_COMMIT}" -- deploy/DEPLOY_VERSION 2>/dev/null || true)
  if echo "$FILE_DIFF_CHECK" | grep -q '^+PRODUCTION_VERSION=' && \
     echo "$FILE_DIFF_CHECK" | grep -q '^+DEMO_VERSION=' && \
     echo "$FILE_DIFF_CHECK" | grep -q '^+LOCAL_DEV_VERSION='; then
    printf "  ${YEL}!${NC} [EC-allver] All three version lines changed in one commit.\n"
    printf "    This is normal when the file is first introduced.\n"
    printf "    Deploy still only runs for the current branch's environment.\n"
  fi
fi

# ── summary ───────────────────────────────────────────────────────────────────
section "Summary"
echo
printf "  Branch: ${BLD}%s${NC}   Event: ${BLD}%s${NC}   Commit: ${DIM}%s${NC}\n" "$BRANCH" "$EVENT" "$SHORT_SHA"
printf "  passed: ${GRN}%d${NC}   failed: ${RED}%d${NC}\n" "$PASS" "$FAIL"
echo

[[ $FAIL -eq 0 ]] || exit 1
