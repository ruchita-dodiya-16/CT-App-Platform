#!/usr/bin/env bash
# Install / uninstall a launchd agent that runs the test-atom ingestor
# every hour. Keeps Brain's ``test_coverage`` signal fresh as engineers
# add tests in ~/work/* without needing to re-run ingestors by hand.
#
# Usage:
#   scripts/install_test_ingest_schedule.sh install
#   scripts/install_test_ingest_schedule.sh uninstall
#   scripts/install_test_ingest_schedule.sh status
#
# Why launchd: macOS-only stack, and launchd handles "fire every hour
# even if the laptop was asleep at the boundary" better than cron. The
# plist is written under ~/Library/LaunchAgents so install is per-user
# and doesn't need sudo.

set -euo pipefail

LABEL="com.cognitivtrust.brain.ingest-tests"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${HOME}/Library/Logs/cognitivtrust-brain"
INTERVAL_S="${BRAIN_INGEST_INTERVAL_S:-3600}"

mkdir -p "${LOG_DIR}"

_write_plist() {
  cat > "${PLIST}" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>           <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>-lc</string>
    <string>cd "${REPO_ROOT}" &amp;&amp; make brain-ingest-tests &gt;&gt; "${LOG_DIR}/ingest-tests.log" 2&gt;&amp;1</string>
  </array>
  <key>StartInterval</key>   <integer>${INTERVAL_S}</integer>
  <key>RunAtLoad</key>       <true/>
  <key>StandardOutPath</key> <string>${LOG_DIR}/ingest-tests.out.log</string>
  <key>StandardErrorPath</key> <string>${LOG_DIR}/ingest-tests.err.log</string>
  <key>ProcessType</key>     <string>Background</string>
</dict>
</plist>
PLIST
}

case "${1:-status}" in
  install)
    _write_plist
    # bootout is a no-op the first time; swallow its exit code.
    launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "${PLIST}"
    echo "installed: ${LABEL} (interval=${INTERVAL_S}s, log=${LOG_DIR}/ingest-tests.log)"
    ;;
  uninstall)
    if [[ -f "${PLIST}" ]]; then
      launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
      rm -f "${PLIST}"
      echo "uninstalled: ${LABEL}"
    else
      echo "not installed (no ${PLIST})"
    fi
    ;;
  status)
    if launchctl print "gui/$(id -u)/${LABEL}" >/dev/null 2>&1; then
      echo "loaded: ${LABEL}"
      launchctl print "gui/$(id -u)/${LABEL}" | grep -E '(state|last exit code|run interval|program)' | head -8
    else
      echo "not loaded: ${LABEL}"
    fi
    ;;
  *)
    echo "usage: $0 {install|uninstall|status}" >&2
    exit 2
    ;;
esac
