#!/bin/sh
# scripts/install-hooks.sh
#
# Installs .githooks/ as the Git hooks directory and checks every prerequisite
# the hooks depend on.  Prints a clear next-steps list for anything missing.
#
# Usage:
#   sh scripts/install-hooks.sh          # Mac / Linux / WSL / Git Bash
#   scripts\install-hooks.bat            # Windows — cmd / PowerShell

set -e

# ── Colour helpers (disabled when not a terminal) ────────────────────────────
if [ -t 1 ]; then
  _G='\033[0;32m' _Y='\033[1;33m' _R='\033[0;31m' _B='\033[1;34m' _N='\033[0m'
else
  _G='' _Y='' _R='' _B='' _N=''
fi

ok()   { printf "${_G}  ✓${_N}  %s\n"     "$*"; }
warn() { printf "${_Y}  !${_N}  %s\n"     "$*"; WARNINGS=$((WARNINGS + 1)); }
fail() { printf "${_R}  ✗${_N}  %s\n"     "$*"; ERRORS=$((ERRORS + 1)); }
info() { printf "     %s\n"               "$*"; }
hdr()  { printf "\n${_B}%s${_N}\n"        "$*"; }

WARNINGS=0
ERRORS=0

# ── 0. Must be inside a git repository ───────────────────────────────────────
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$REPO_ROOT" ]; then
  printf "${_R}ERROR:${_N} Not inside a Git repository.\n"
  printf "       Run this script from the platform project root.\n\n"
  exit 1
fi

printf "\n${_B}Platform — Git hook installer${_N}\n"
printf "Repo: %s\n" "$REPO_ROOT"

# ── 1. Prerequisite checks ────────────────────────────────────────────────────
hdr "Checking prerequisites..."

# 1a. Git version (core.hooksPath requires >= 2.9)
GIT_VERSION_STR="$(git --version 2>/dev/null | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
GIT_MAJOR="$(printf '%s' "$GIT_VERSION_STR" | cut -d. -f1)"
GIT_MINOR="$(printf '%s' "$GIT_VERSION_STR" | cut -d. -f2)"
if [ "${GIT_MAJOR:-0}" -gt 2 ] || { [ "${GIT_MAJOR:-0}" -eq 2 ] && [ "${GIT_MINOR:-0}" -ge 9 ]; }; then
  ok "Git $GIT_VERSION_STR  (core.hooksPath supported)"
else
  fail "Git $GIT_VERSION_STR — need >= 2.9 for core.hooksPath"
  info "Update: https://git-scm.com/downloads"
fi

# 1b. Python 3.8+ — try python3, python, py (handles Windows aliasing)
PYTHON=""
PYTHON_VER=""
for _py in python3 python py; do
  if command -v "$_py" >/dev/null 2>&1; then
    _ver="$("$_py" -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>/dev/null || true)"
    _maj="$(printf '%s' "$_ver" | cut -d. -f1)"
    _min="$(printf '%s' "$_ver" | cut -d. -f2)"
    if [ "${_maj:-0}" -ge 3 ] && [ "${_min:-0}" -ge 8 ]; then
      PYTHON="$_py"
      PYTHON_VER="$_ver"
      ok "Python $_ver  (found as '${_py}')"
      break
    fi
  fi
done
if [ -z "$PYTHON" ]; then
  fail "Python 3.8+ not found  (tried: python3, python, py)"
  info "Install: https://python.org/downloads"
  info "Windows tip: enable the 'Add to PATH' option in the installer."
fi

# 1c. Docker — installed + running?
if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    ok "Docker  (running)"
  else
    warn "Docker is installed but NOT running"
    info "Start Docker Desktop before running 'git push'."
  fi
else
  warn "Docker not installed  (required for pre-push backend tests)"
  info "Install: https://docs.docker.com/get-docker/"
fi

# 1d. pre-commit package — used by the pre-commit hook
if [ -n "$PYTHON" ] && "$PYTHON" -c "import pre_commit" 2>/dev/null; then
  _pcver="$("$PYTHON" -mpre_commit --version 2>/dev/null | head -1)"
  ok "pre-commit  (${_pcver})"
else
  warn "pre-commit package not installed  (needed for commit linting)"
  info "Fix: pip install pre-commit"
fi

# 1e. Backend virtual environment
if [ -f "$REPO_ROOT/backend/.venv/bin/python" ] || \
   [ -f "$REPO_ROOT/backend/.venv/Scripts/python.exe" ]; then
  ok "Backend venv at backend/.venv"
elif [ -f "$REPO_ROOT/backend/venv/bin/python" ] || \
     [ -f "$REPO_ROOT/backend/venv/Scripts/python.exe" ]; then
  ok "Backend venv at backend/venv"
else
  warn "No backend venv found  (pre-push will use system Python)"
  info "Recommended:"
  info "  cd backend"
  info "  python -m venv .venv"
  info "  pip install -r requirements.txt -r requirements-test.txt"
fi

# ── 2. Stop if hard prerequisites failed ──────────────────────────────────────
if [ "$ERRORS" -gt 0 ]; then
  printf "\n${_R}%d required prerequisite(s) failed.${_N}\n" "$ERRORS"
  printf "Fix the issues above and re-run this script.\n\n"
  exit 1
fi

# ── 3. Register hooks path ────────────────────────────────────────────────────
hdr "Installing hooks..."

cd "$REPO_ROOT"
git config core.hooksPath .githooks
ok "core.hooksPath set to .githooks/"

# Make hook scripts executable (no-op on Windows, safe on Unix)
chmod +x .githooks/pre-commit .githooks/pre-push 2>/dev/null || true

# ── 4. Summary ───────────────────────────────────────────────────────────────
printf "\n${_G}Hooks installed successfully!${_N}\n"
printf "\n"
printf "  Hook            Trigger      What it does\n"
printf "  pre-commit      git commit   Linting via pre-commit framework\n"
printf "  pre-push        git push     Backend tests, coverage >= 87%%\n"
printf "\n"
printf "  Skip a push:    SKIP_BACKEND_TESTS=1 git push\n"
printf "  Skip a commit:  git commit --no-verify  (or SKIP env var)\n"
printf "\n"

# ── 5. Next steps (only if there were warnings) ───────────────────────────────
if [ "$WARNINGS" -gt 0 ]; then
  printf "${_Y}Next steps to resolve warnings:${_N}\n"

  if ! command -v docker >/dev/null 2>&1; then
    printf "\n  [Docker missing]\n"
    printf "  Install Docker Desktop: https://docs.docker.com/get-docker/\n"
  elif ! docker info >/dev/null 2>&1; then
    printf "\n  [Docker not running]\n"
    printf "  Open Docker Desktop and wait for it to start before pushing.\n"
  fi

  if [ -n "$PYTHON" ] && ! "$PYTHON" -c "import pre_commit" 2>/dev/null; then
    printf "\n  [pre-commit missing]\n"
    printf "  %s -m pip install pre-commit\n" "$PYTHON"
  fi

  if ! [ -f "$REPO_ROOT/backend/.venv/bin/python" ] && \
     ! [ -f "$REPO_ROOT/backend/.venv/Scripts/python.exe" ] && \
     ! [ -f "$REPO_ROOT/backend/venv/bin/python" ] && \
     ! [ -f "$REPO_ROOT/backend/venv/Scripts/python.exe" ]; then
    printf "\n  [Backend venv missing]\n"
    printf "  cd \"%s/backend\"\n" "$REPO_ROOT"
    printf "  %s -m venv .venv\n" "${PYTHON:-python}"
    printf "  pip install -r requirements.txt -r requirements-test.txt\n"
  fi

  printf "\n"
fi
