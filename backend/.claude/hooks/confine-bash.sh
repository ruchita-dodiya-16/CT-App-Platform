#!/usr/bin/env bash
set -euo pipefail

require_cmd() {
  local cmd
  for cmd in "$@"; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
      echo "BLOCKED: required dependency '$cmd' is unavailable." >&2
      exit 2
    fi
  done
}

require_cmd awk date dirname basename mkdir pwd

extract_tool_input_string() {
  local field_name="$1"
  printf '%s' "$INPUT" | awk -v field_name="$field_name" '
    function skip_ws(s, i, c) {
      while (i <= length(s)) {
        c = substr(s, i, 1)
        if (c !~ /[[:space:]]/) {
          return i
        }
        i++
      }
      return i
    }

    function read_json_string(s, i, out, c, esc) {
      out = ""
      i++
      esc = 0
      while (i <= length(s)) {
        c = substr(s, i, 1)
        if (esc) {
          if (c == "\"" || c == "\\" || c == "/") {
            out = out c
          } else if (c == "b" || c == "f") {
            out = out " "
          } else if (c == "n" || c == "r" || c == "t") {
            out = out " "
          } else if (c == "u") {
            out = out "?"
            i += 4
          } else {
            out = out c
          }
          esc = 0
          i++
          continue
        }
        if (c == "\\") {
          esc = 1
          i++
          continue
        }
        if (c == "\"") {
          JSON_STRING = out
          return i + 1
        }
        out = out c
        i++
      }
      return 0
    }

    function find_matching_delim(s, start, open_char, close_char, i, c, depth, in_string, esc) {
      depth = 0
      in_string = 0
      esc = 0
      for (i = start; i <= length(s); i++) {
        c = substr(s, i, 1)
        if (in_string) {
          if (esc) {
            esc = 0
          } else if (c == "\\") {
            esc = 1
          } else if (c == "\"") {
            in_string = 0
          }
          continue
        }
        if (c == "\"") {
          in_string = 1
          continue
        }
        if (c == open_char) {
          depth++
        } else if (c == close_char) {
          depth--
          if (depth == 0) {
            return i
          }
        }
      }
      return 0
    }

    function find_matching_brace(s, start) {
      return find_matching_delim(s, start, "{", "}")
    }

    function skip_json_value(s, i, c, end_idx) {
      i = skip_ws(s, i)
      c = substr(s, i, 1)

      if (c == "\"") {
        return read_json_string(s, i)
      }

      if (c == "{") {
        end_idx = find_matching_delim(s, i, "{", "}")
        return end_idx ? end_idx + 1 : 0
      }

      if (c == "[") {
        end_idx = find_matching_delim(s, i, "[", "]")
        return end_idx ? end_idx + 1 : 0
      }

      while (i <= length(s)) {
        c = substr(s, i, 1)
        if (c == "," || c == "}" || c == "]" || c ~ /[[:space:]]/) {
          return i
        }
        i++
      }

      return i
    }

    function extract_field_from_object(obj, key, i, key_end, c) {
      i = 2
      while (i <= length(obj)) {
        i = skip_ws(obj, i)
        c = substr(obj, i, 1)
        if (c == "}") {
          return ""
        }
        if (c != "\"") {
          i++
          continue
        }
        key_end = read_json_string(obj, i)
        if (!key_end) {
          return ""
        }
        i = skip_ws(obj, key_end)
        if (substr(obj, i, 1) != ":") {
          i = key_end
          continue
        }
        i = skip_ws(obj, i + 1)
        if (JSON_STRING == key && substr(obj, i, 1) == "\"") {
          if (read_json_string(obj, i)) {
            return JSON_STRING
          }
          return ""
        }

        i = skip_json_value(obj, i)
        if (!i) {
          return ""
        }

        i = skip_ws(obj, i)
        if (substr(obj, i, 1) == ",") {
          i++
        }
      }
      return ""
    }

    BEGIN {
      data = ""
    }

    {
      data = data $0 ORS
    }

    END {
      if (match(data, /"tool_input"[[:space:]]*:[[:space:]]*\{/)) {
        obj_start = RSTART + RLENGTH - 1
        obj_end = find_matching_brace(data, obj_start)
        if (obj_end) {
          obj = substr(data, obj_start, obj_end - obj_start + 1)
          value = extract_field_from_object(obj, field_name)
          if (value != "") {
            print value
            exit 0
          }
        }
      }

      if (match(data, "\"" field_name "\"[[:space:]]*:[[:space:]]*\"")) {
        value_start = RSTART + RLENGTH - 1
        if (read_json_string(data, value_start)) {
          print JSON_STRING
          exit 0
        }
      }

      exit 1
    }
  '
}

tokenize_command() {
  printf '%s' "$CMD" | awk '
    function flush_token() {
      if (token != "") {
        print token
        token = ""
      }
    }

    BEGIN {
      token = ""
      quote = ""
      escaped = 0
    }

    {
      line = $0
      for (i = 1; i <= length(line); i++) {
        ch = substr(line, i, 1)

        if (quote == "single") {
          if (ch == "'\''") {
            quote = ""
          } else {
            token = token ch
          }
          continue
        }

        if (quote == "double") {
          if (escaped) {
            token = token ch
            escaped = 0
            continue
          }
          if (ch == "\\") {
            escaped = 1
            continue
          }
          if (ch == "\"") {
            quote = ""
            continue
          }
          token = token ch
          continue
        }

        if (escaped) {
          token = token ch
          escaped = 0
          continue
        }

        if (ch == "\\") {
          escaped = 1
          continue
        }

        if (ch == "'\''") {
          quote = "single"
          continue
        }

        if (ch == "\"") {
          quote = "double"
          continue
        }

        if (ch ~ /[[:space:]]/) {
          flush_token()
          continue
        }

        if (ch ~ /[|&;<>]/) {
          flush_token()
          op = ch
          if (i < length(line)) {
            next_ch = substr(line, i + 1, 1)
            if ((ch == ">" && next_ch == ">") || (ch == "<" && next_ch == "<") || (ch == "|" && next_ch == "|") || (ch == "&" && next_ch == "&")) {
              op = op next_ch
              i++
            }
          }
          print op
          continue
        }

        token = token ch
      }

      flush_token()
    }

    END {
      flush_token()
    }
  '
}

within_root() {
  local candidate="$1"
  [[ "$candidate" == "$PROJECT_ROOT" || "$candidate" == "$PROJECT_ROOT/"* ]]
}

resolve_candidate_path() {
  local base_dir="$1"
  local raw_path="$2"
  local target_path parent_dir leaf_name resolved_parent

  if [[ -z "$raw_path" ]]; then
    return 1
  fi

  if [[ "$raw_path" == /* ]]; then
    target_path="$raw_path"
  else
    target_path="$base_dir/$raw_path"
  fi

  parent_dir=$(dirname -- "$target_path")
  leaf_name=$(basename -- "$target_path")
  resolved_parent=$(cd -P -- "$parent_dir" 2>/dev/null && pwd -P) || return 1
  printf '%s/%s\n' "$resolved_parent" "$leaf_name"
}

log_event() {
  mkdir -p -- "$(dirname -- "$LOGFILE")"
  printf '[%s] %s\n' "$(date -u +%FT%TZ)" "$1" >> "$LOGFILE"
}

block() {
  local reason="$1"
  log_event "BLOCKED | $reason"
  echo "BLOCKED: $reason" >&2
  exit 2
}

validate_path() {
  local raw_path="$1"
  local reason_prefix="$2"
  local resolved_path

  case "$raw_path" in
    /tmp|/tmp/*|/var/tmp|/var/tmp/*)
      block "$reason_prefix '$raw_path' uses a temporary directory outside the project workspace."
      ;;
  esac

  if [[ "$raw_path" != /* && "$raw_path" != ../* && "$raw_path" != */../* && "$raw_path" != .. ]]; then
    return 0
  fi

  resolved_path=$(resolve_candidate_path "$EXEC_CWD" "$raw_path") || block "Unable to resolve $reason_prefix path '$raw_path' safely."

  if ! within_root "$resolved_path"; then
    block "$reason_prefix path '$raw_path' resolves outside project root ($PROJECT_ROOT)."
  fi
}

is_path_like() {
  local token="$1"
  [[ "$token" == /* || "$token" == ../* || "$token" == */../* || "$token" == .. ]]
}

is_operator() {
  case "$1" in
    "|"|"||"|"&"|"&&"|";"|">"|">>"|"<"|"<<" )
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

INPUT=$(</dev/stdin)

# Resolve hook location robustly regardless of how $0 is passed.
HOOK_DIR=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
PROJECT_ROOT=$(cd -P -- "$HOOK_DIR/../.." && pwd -P)
LOGFILE="$PROJECT_ROOT/.claude_hook.log"

CMD=$(extract_tool_input_string command) || block "Hook input did not contain a parseable command string."
TOOL_CWD=$(extract_tool_input_string cwd || true)

if [[ -n "${TOOL_CWD:-}" ]]; then
  EXEC_CWD=$(resolve_candidate_path "$PROJECT_ROOT" "$TOOL_CWD") || block "Hook input reported an unreadable cwd '$TOOL_CWD'."
  within_root "$EXEC_CWD" || block "Hook input reported cwd '$TOOL_CWD' outside project root ($PROJECT_ROOT)."
else
  EXEC_CWD="$PROJECT_ROOT"
fi

log_event "HOOK FIRED | root=$PROJECT_ROOT | cwd=$EXEC_CWD | cmd=${CMD:0:160}"

mapfile -t TOKENS < <(tokenize_command)

current_cmd=""
for ((i = 0; i < ${#TOKENS[@]}; i++)); do
  token="${TOKENS[i]}"

  case "$token" in
    ";"|"&&"|"||"|"|"|"&")
      current_cmd=""
      continue
      ;;
  esac

  case "$token" in
    ">"|">>")
      if (( i + 1 >= ${#TOKENS[@]} )); then
        block "Malformed redirection in command."
      fi
      validate_path "${TOKENS[i + 1]}" "Write target"
      i=$((i + 1))
      continue
      ;;
    "<")
      if (( i + 1 >= ${#TOKENS[@]} )); then
        block "Malformed input redirection in command."
      fi
      validate_path "${TOKENS[i + 1]}" "Read target"
      i=$((i + 1))
      continue
      ;;
    "<<")
      continue
      ;;
  esac

  if [[ -z "$current_cmd" ]]; then
    current_cmd="$token"
    continue
  fi

  case "$current_cmd" in
    cd)
      validate_path "$token" "cd target"
      current_cmd=""
      continue
      ;;
    cat|less|head|tail|find|ls|stat|file|wc|sed|awk|grep|rg)
      if [[ "$token" != -* ]] && is_path_like "$token"; then
        validate_path "$token" "Read"
      fi
      ;;
    tee|touch|mkdir|install|cp|mv|ln|mktemp|rm|truncate|dd)
      if [[ "$token" != -* ]] && is_path_like "$token"; then
        validate_path "$token" "Write"
      fi
      ;;
  esac

  if is_path_like "$token"; then
    case "$token" in
      /tmp|/tmp/*|/var/tmp|/var/tmp/*)
        block "Path '$token' uses a temporary directory outside the project workspace."
        ;;
    esac
  fi
done

exit 0
