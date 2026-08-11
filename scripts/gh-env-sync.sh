#!/usr/bin/env bash
# gh-env-sync.sh — sync an .env file to a GitHub Actions environment.
#
# Variables listed in the secrets list are pushed with `gh secret set`.
# Everything else is pushed with `gh variable set`.
#
# Only entries whose value differs from the remote environment are updated
# (variables are compared; existing secrets are skipped because GitHub does
# not expose secret values — use --update-existing-secrets to overwrite them).
#
# Usage:
#   ./scripts/gh-env-sync.sh <env-file> <gh-environment> [options]
#
# Options:
#   --secrets  KEY1,KEY2,...   Comma-separated names to treat as secrets
#   --secrets-file FILE        File with one name per line to treat as secrets
#                              (defaults to scripts/gh-secrets-list.txt if present)
#   --repo     owner/repo      GitHub repository (default: detected from git remote)
#   --dry-run                  Print planned changes without calling gh to set
#   --yes                      Apply changes without interactive confirmation
#   --update-existing-secrets  Include secrets that already exist on the remote
#                              (values cannot be compared; overwrites on confirm)
#
# Examples:
#   # Use the default secrets list next to this script
#   ./scripts/gh-env-sync.sh .env.local LOCAL-DEV
#
#   # Inline secrets list
#   ./scripts/gh-env-sync.sh .env.prod PRODUCTION \
#       --secrets JWT_SECRET,DB_PASSWORD,ANTHROPIC_API_KEY
#
#   # Custom secrets file + explicit repo
#   ./scripts/gh-env-sync.sh .env.prod PRODUCTION \
#       --secrets-file ops/prod-secrets.txt \
#       --repo CognitivTrust/platform
#
#   # Preview without setting anything
#   ./scripts/gh-env-sync.sh .env.local LOCAL-DEV --dry-run
#
# Rules applied:
#   • Comment lines (# …) and blank lines are skipped.
#   • Lines without = are skipped.
#   • Values that are empty or literally "unset" are skipped.
#   • Names starting with GITHUB_ are skipped (GitHub reserved prefix).
#   • Surrounding double- or single-quotes are stripped from values.
#   • Inline comments (two or more spaces before #) are stripped from bare values.
#
# Compatibility: bash 3.2+ (macOS default shell)
set -euo pipefail

# ── helpers ──────────────────────────────────────────────────────────────────

die() { echo "error: $*" >&2; exit 1; }

# gh wrapper that appends --repo when REPO_ARG is set.
# Using a function avoids empty-array / nounset issues on bash 3.
_gh() {
  if [[ -n "$REPO_ARG" ]]; then
    gh "$@" --repo "$REPO_ARG"
  else
    gh "$@"
  fi
}

# is_secret <name> — returns 0 if <name> is in SECRETS_HAYSTACK (:NAME1:NAME2:…:).
SECRETS_HAYSTACK=":"

is_secret() {
  case ":${SECRETS_HAYSTACK}:" in
    *":${1}:"*) return 0 ;;
    *)          return 1 ;;
  esac
}

add_secret_name() {
  local s
  s="$(printf '%s' "$1" | tr -d '[:space:]')"
  if [[ -n "$s" ]]; then
    SECRETS_HAYSTACK="${SECRETS_HAYSTACK}${s}:"
  fi
}

# remote_secret_exists <name>
remote_secret_exists() {
  case ":${REMOTE_SECRETS_HAYSTACK}:" in
    *":${1}:"*) return 0 ;;
    *)          return 1 ;;
  esac
}

# get_remote_var <name> — prints value or empty if not set
get_remote_var() {
  local name="$1"
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" == "${name}"$'\t'* ]] || continue
    printf '%s' "${line#*$'\t'}"
    return 0
  done < "$REMOTE_VARS_FILE"
  return 1
}

# mask_display <value> — shorten sensitive values for the preview table
mask_display() {
  local v="$1"
  local len="${#v}"
  if [[ "$len" -eq 0 ]]; then
    printf '%s' "(empty)"
    return
  fi
  if [[ "$len" -le 8 ]]; then
    printf '%s' "****"
    return
  fi
  printf '%s...%s' "${v:0:4}" "${v: -4}"
}

# truncate_col <value> <max>
truncate_col() {
  local v="$1" max="$2"
  if [[ "${#v}" -le "$max" ]]; then
    printf '%s' "$v"
  else
    printf '%s…' "${v:0:$(( max - 1 ))}"
  fi
}

record_change() {
  local kind="$1" name="$2" old="$3" new="$4"
  # kind|name|old|new — fields must not contain |
  printf '%s|%s|%s|%s\n' "$kind" "$name" "$old" "$new" >> "$CHANGES_FILE"
}

# ── argument parsing ─────────────────────────────────────────────────────────

ENV_FILE=""
GH_ENV=""
SECRETS_INLINE=""
SECRETS_FILE=""
REPO_ARG=""
DRY_RUN=false
ASSUME_YES=false
UPDATE_EXISTING_SECRETS=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --secrets)                  SECRETS_INLINE="$2"; shift 2 ;;
    --secrets-file)             SECRETS_FILE="$2";   shift 2 ;;
    --repo)                     REPO_ARG="$2";       shift 2 ;;
    --dry-run)                  DRY_RUN=true;        shift   ;;
    --yes)                      ASSUME_YES=true;     shift   ;;
    --update-existing-secrets)  UPDATE_EXISTING_SECRETS=true; shift ;;
    -*)                         die "Unknown option: $1" ;;
    *)
      if   [[ -z "$ENV_FILE" ]]; then ENV_FILE="$1"
      elif [[ -z "$GH_ENV"   ]]; then GH_ENV="$1"
      else die "Unexpected positional argument: $1"
      fi
      shift ;;
  esac
done

[[ -n "$ENV_FILE" ]] || die "Usage: $0 <env-file> <gh-environment> [options]"
[[ -n "$GH_ENV"   ]] || die "Usage: $0 <env-file> <gh-environment> [options]"
[[ -f "$ENV_FILE" ]] || die "File not found: $ENV_FILE"

# ── populate secrets haystack ────────────────────────────────────────────────

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_SECRETS_FILE="$SCRIPT_DIR/gh-secrets-list.txt"

if [[ -z "$SECRETS_FILE" && -f "$DEFAULT_SECRETS_FILE" ]]; then
  SECRETS_FILE="$DEFAULT_SECRETS_FILE"
fi

if [[ -n "$SECRETS_FILE" ]]; then
  [[ -f "$SECRETS_FILE" ]] || die "Secrets file not found: $SECRETS_FILE"
  while IFS= read -r s || [[ -n "$s" ]]; do
    s="${s%%#*}"
    add_secret_name "$s"
  done < "$SECRETS_FILE"
fi

if [[ -n "$SECRETS_INLINE" ]]; then
  IFS=',' read -ra _sl <<< "$SECRETS_INLINE"
  for s in "${_sl[@]}"; do
    add_secret_name "$s"
  done
fi

# ── header ───────────────────────────────────────────────────────────────────

echo ""
echo "  env file  : $ENV_FILE"
echo "  gh env    : $GH_ENV"
[[ -n "$REPO_ARG" ]]     && echo "  repo      : $REPO_ARG"
[[ -n "$SECRETS_FILE" ]] && echo "  secrets f : $SECRETS_FILE"
$DRY_RUN                 && echo "  mode      : DRY RUN (nothing will be set)"
$UPDATE_EXISTING_SECRETS && echo "  secrets   : will overwrite existing (values not comparable)"
echo ""

# ── fetch remote state ───────────────────────────────────────────────────────

REMOTE_VARS_FILE="$(mktemp)"
REMOTE_SECRETS_HAYSTACK=":"
CHANGES_FILE="$(mktemp)"
trap 'rm -f "$REMOTE_VARS_FILE" "$CHANGES_FILE"' EXIT

echo "Fetching remote environment state…"

if ! _gh variable list --env "$GH_ENV" --json name,value \
    -t '{{range .}}{{.name}}{{"\t"}}{{.value}}{{"\n"}}{{end}}' \
    > "$REMOTE_VARS_FILE" 2>/dev/null; then
  : > "$REMOTE_VARS_FILE"
fi

while IFS= read -r sname || [[ -n "$sname" ]]; do
  sname="$(printf '%s' "$sname" | tr -d '[:space:]')"
  [[ -n "$sname" ]] && REMOTE_SECRETS_HAYSTACK="${REMOTE_SECRETS_HAYSTACK}${sname}:"
done < <(
  _gh secret list --env "$GH_ENV" --json name \
    -t '{{range .}}{{.name}}{{"\n"}}{{end}}' 2>/dev/null || true
)

# ── counters ─────────────────────────────────────────────────────────────────

skip=0
skipped_names=""
unchanged=0
unchanged_names=""
skipped_existing_secrets=0

# ── pass 1: diff local .env against remote ─────────────────────────────────────

while IFS= read -r line || [[ -n "$line" ]]; do

  [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
  [[ "$line" != *=* ]] && continue

  name="${line%%=*}"
  raw_value="${line#*=}"

  name="$(printf '%s' "$name" | tr -d '[:space:]')"
  [[ -z "$name" ]] && continue

  case "$name" in
    GITHUB_*)
      printf "  %-10s %s\n" "skip" "$name  (reserved GITHUB_ prefix)"
      skip=$(( skip + 1 ))
      skipped_names="$skipped_names $name"
      continue ;;
  esac

  if [[ "$raw_value" =~ ^\"(.*)\"[[:space:]]*(#.*)?$ ]]; then
    value="${BASH_REMATCH[1]}"
  elif [[ "$raw_value" =~ ^\'(.*)\'[[:space:]]*(#.*)?$ ]]; then
    value="${BASH_REMATCH[1]}"
  else
    value="${raw_value%%  #*}"
    value="${value%% }"
  fi

  if [[ -z "$value" || "$value" == "unset" ]]; then
    printf "  %-10s %s\n" "skip" "$name  (empty/unset)"
    skip=$(( skip + 1 ))
    skipped_names="$skipped_names $name"
    continue
  fi

  if is_secret "$name"; then
    kind="secret"
    if remote_secret_exists "$name"; then
      if $UPDATE_EXISTING_SECRETS; then
        record_change "$kind" "$name" "(set, hidden)" "$(mask_display "$value")"
      else
        skipped_existing_secrets=$(( skipped_existing_secrets + 1 ))
        unchanged=$(( unchanged + 1 ))
        unchanged_names="$unchanged_names $name"
      fi
      continue
    fi
    record_change "$kind" "$name" "(not set)" "$(mask_display "$value")"
    continue
  fi

  kind="var"
  remote_val=""
  remote_val="$(get_remote_var "$name" 2>/dev/null)" || remote_val=""

  if [[ "$remote_val" == "$value" ]]; then
    unchanged=$(( unchanged + 1 ))
    unchanged_names="$unchanged_names $name"
    continue
  fi

  if [[ -z "$remote_val" ]]; then
    record_change "$kind" "$name" "(not set)" "$value"
  else
    record_change "$kind" "$name" "$remote_val" "$value"
  fi

done < "$ENV_FILE"

# ── planned changes table ────────────────────────────────────────────────────

change_count=0
if [[ -f "$CHANGES_FILE" ]]; then
  change_count="$(wc -l < "$CHANGES_FILE" | tr -d '[:space:]')"
fi

echo ""
echo "Planned updates (remote diff):"
echo ""

if [[ "$change_count" -eq 0 ]]; then
  echo "  (none — local file matches remote variables; no new secrets to add)"
else
  printf "  %-8s %-36s %-28s %s\n" "TYPE" "NAME" "OLD" "NEW"
  printf "  %-8s %-36s %-28s %s\n" "────" "────" "───" "───"
  while IFS='|' read -r kind name old new || [[ -n "$kind" ]]; do
    [[ -z "$kind" ]] && continue
    if [[ "$kind" == "secret" ]]; then
      old_disp="$(truncate_col "$old" 28)"
      new_disp="$(truncate_col "$new" 28)"
    else
      old_disp="$(truncate_col "$old" 28)"
      new_disp="$(truncate_col "$new" 28)"
    fi
    printf "  %-8s %-36s %-28s %s\n" "$kind" "$name" "$old_disp" "$new_disp"
  done < "$CHANGES_FILE"
fi

echo ""
echo "────────────────────────────────────────"
printf "  to update      : %d\n" "$change_count"
printf "  unchanged      : %d" "$unchanged"
[[ -n "$unchanged_names" ]] && printf "  (%s)" "$unchanged_names"
echo ""
printf "  skipped        : %d" "$skip"
[[ -n "$skipped_names" ]] && printf "  (%s)" "$skipped_names"
echo ""
if [[ "$skipped_existing_secrets" -gt 0 ]]; then
  printf "  secrets kept   : %d  (already on remote; use --update-existing-secrets to overwrite)\n" \
    "$skipped_existing_secrets"
fi
echo "────────────────────────────────────────"

if [[ "$change_count" -eq 0 ]]; then
  exit 0
fi

if $DRY_RUN; then
  echo ""
  echo "Dry run complete — no changes applied."
  exit 0
fi

# ── confirmation ─────────────────────────────────────────────────────────────

if ! $ASSUME_YES; then
  echo ""
  read -r -p "Apply ${change_count} update(s) to environment '${GH_ENV}'? [y/N] " confirm
  case "$confirm" in
    [yY]|[yY][eE][sS]) ;;
    *) echo "Aborted."; exit 0 ;;
  esac
fi

# ── pass 2: apply changes ────────────────────────────────────────────────────

vars_ok=0;   vars_fail=0
secs_ok=0;   secs_fail=0

echo ""
echo "Applying updates…"

while IFS='|' read -r kind name _old _new || [[ -n "$kind" ]]; do
  [[ -z "$kind" ]] && continue

  # Re-read actual value from env file (table may mask secrets)
  value=""
  while IFS= read -r eline || [[ -n "$eline" ]]; do
    [[ "$eline" != "${name}="* ]] && continue
    raw_value="${eline#*=}"
    if [[ "$raw_value" =~ ^\"(.*)\"[[:space:]]*(#.*)?$ ]]; then
      value="${BASH_REMATCH[1]}"
    elif [[ "$raw_value" =~ ^\'(.*)\'[[:space:]]*(#.*)?$ ]]; then
      value="${BASH_REMATCH[1]}"
    else
      value="${raw_value%%  #*}"
      value="${value%% }"
    fi
    break
  done < "$ENV_FILE"

  if [[ -z "$value" ]]; then
    printf "  %-10s %s\n" "FAIL" "$name  (missing from env file)"
    if [[ "$kind" == "secret" ]]; then secs_fail=$(( secs_fail + 1 ))
    else                               vars_fail=$(( vars_fail + 1 ))
    fi
    continue
  fi

  if [[ "$kind" == "secret" ]]; then
    if _gh secret set "$name" --env "$GH_ENV" --body "$value" 2>&1; then
      printf "  %-10s %s\n" "updated" "$name  (secret)"
      secs_ok=$(( secs_ok + 1 ))
    else
      printf "  %-10s %s\n" "FAIL" "$name  (secret)"
      secs_fail=$(( secs_fail + 1 ))
    fi
  else
    if _gh variable set "$name" --env "$GH_ENV" --body "$value" 2>&1; then
      printf "  %-10s %s\n" "updated" "$name  (variable)"
      vars_ok=$(( vars_ok + 1 ))
    else
      printf "  %-10s %s\n" "FAIL" "$name  (variable)"
      vars_fail=$(( vars_fail + 1 ))
    fi
  fi
done < "$CHANGES_FILE"

# ── summary ──────────────────────────────────────────────────────────────────

total_fail=$(( vars_fail + secs_fail ))

echo ""
echo "────────────────────────────────────────"
printf "  variables set  : %d\n" "$vars_ok"
printf "  secrets set    : %d\n" "$secs_ok"
printf "  failed         : %d\n" "$total_fail"
[[ "$vars_fail" -gt 0 ]] && printf "    variable failures : %d\n" "$vars_fail"
[[ "$secs_fail" -gt 0 ]] && printf "    secret failures   : %d\n" "$secs_fail"
echo "────────────────────────────────────────"

[[ "$total_fail" -eq 0 ]]
