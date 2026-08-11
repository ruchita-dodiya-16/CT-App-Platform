#!/usr/bin/env bash
# setup-demo-account.sh — one-command demo account provisioning for CognitivTrust.
#
# Usage:
#   ./scripts/setup-demo-account.sh --email user@example.com
#   ./scripts/setup-demo-account.sh --email user@example.com --dry-run
#   ./scripts/setup-demo-account.sh --email user@example.com --resume
#
# Configuration: scripts/demo-account/.env (see config.example.env)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DEMO_DIR="${SCRIPT_DIR}/demo-account"
ENV_FILE="${DEMO_DIR}/.env"
PROVISION_PY="${DEMO_DIR}/provision.py"

EMAIL=""
DRY_RUN=false
RESUME=false
INSECURE=false

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --email)
      EMAIL="${2:-}"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=true
      shift
      ;;
    --resume)
      RESUME=true
      shift
      ;;
    --insecure)
      INSECURE=true
      shift
      ;;
    -h|--help)
      usage 0
      ;;
    *)
      echo "error: unknown argument: $1" >&2
      usage 1
      ;;
  esac
done

if [[ -z "${EMAIL}" ]]; then
  echo "error: --email is required" >&2
  usage 1
fi

if [[ ! "${EMAIL}" =~ ^[^@]+@[^@]+\.[^@]+$ ]]; then
  echo "error: invalid email address: ${EMAIL}" >&2
  exit 1
fi

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
elif [[ -f "${DEMO_DIR}/config.example.env" ]]; then
  echo "note: using defaults; copy ${DEMO_DIR}/config.example.env to ${ENV_FILE} for credentials" >&2
fi

STATE_DIR="${DEMO_STATE_DIR:-${HOME}/.cognitivtrust/demo-provision}"
STATE_DIR="${STATE_DIR/#\~/$HOME}"
mkdir -p "${STATE_DIR}"
STATE_FILE="${STATE_DIR}/$(echo -n "${EMAIL}" | sha256sum | awk '{print $1}').json"

PY_ARGS=(--email "${EMAIL}" --state-file "${STATE_FILE}")
if [[ "${DRY_RUN}" == true ]]; then
  PY_ARGS+=(--dry-run)
fi
if [[ "${RESUME}" == true ]]; then
  PY_ARGS+=(--resume)
fi
if [[ "${INSECURE}" == true ]]; then
  PY_ARGS+=(--insecure)
fi

echo "CognitivTrust demo provisioning"
echo "  email:      ${EMAIL}"
echo "  state file: ${STATE_FILE}"
if [[ "${DRY_RUN}" == true ]]; then
  echo "  mode:       dry-run (no API mutations)"
fi
echo ""

exec python3 "${PROVISION_PY}" "${PY_ARGS[@]}"
