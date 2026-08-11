#!/usr/bin/env sh
set -eu

CONTAINER="${REDPANDA_CONTAINER:-redpanda}"
MAX_LAG="${MAX_LAG:-0}"

if ! docker exec "$CONTAINER" rpk topic list --internal | awk '$1 == "__consumer_offsets" {found=1} END {exit found ? 0 : 1}'; then
  echo "CRITICAL: __consumer_offsets topic is missing" >&2
  exit 2
fi

status=0
groups="$(docker exec "$CONTAINER" rpk group list | awk 'NR > 1 {print $2}')"
for group in $groups; do
  desc="$(docker exec "$CONTAINER" rpk group describe "$group")"
  state="$(printf '%s\n' "$desc" | awk '$1 == "STATE" {print $2; exit}')"
  lag="$(printf '%s\n' "$desc" | awk '$1 == "TOTAL-LAG" {print $2; exit}')"
  lag="${lag:-0}"
  case "$lag" in
    ''|*[!0-9]*) lag=0 ;;
  esac
  if [ "$state" != "Stable" ] || [ "$lag" -gt "$MAX_LAG" ]; then
    echo "WARN: group=$group state=$state lag=$lag" >&2
    status=1
  else
    echo "OK: group=$group state=$state lag=$lag"
  fi
done

exit "$status"
