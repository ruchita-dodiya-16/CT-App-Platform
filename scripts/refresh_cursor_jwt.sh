#!/usr/bin/env bash
# Mint a long-lived JWT and stamp it into every Cursor mcp.json /
# hooks.json the user has under ~/.cursor and ~/work/**/.cursor/.
#
# Cursor reads the workspace-root ``.cursor/mcp.json`` first and falls
# back to the global ``~/.cursor/mcp.json`` — so a single stale
# per-workspace copy is enough to break MCP calls with a 401
# "Token has expired" while the global config looks fine. We update
# every location in one pass and use a 30-day TTL by default to keep
# rotation infrequent.
#
# Usage:
#   bash scripts/refresh_cursor_jwt.sh           # 30-day token (default)
#   TOKEN_DAYS=7 bash scripts/refresh_cursor_jwt.sh
#
# Requirements:
#   * Run from /Users/jimiljoshi/platform (or set PLATFORM_ROOT).
#   * .env contains JWT_SECRET.
#   * Python 3 with PyJWT installed (already true on this host).

set -euo pipefail

PLATFORM_ROOT="${PLATFORM_ROOT:-/Users/jimiljoshi/platform}"
WORK_ROOT="${WORK_ROOT:-$HOME/work}"
TOKEN_DAYS="${TOKEN_DAYS:-30}"

cd "$PLATFORM_ROOT"

TOKEN="$(TOKEN_DAYS="$TOKEN_DAYS" python3 - <<'PY'
import json, os, re, sys, time, jwt
secret_match = re.search(r'^JWT_SECRET=(.*)$', open('.env').read(), re.M)
if not secret_match:
    sys.exit("JWT_SECRET not found in .env")
secret = secret_match.group(1).strip().strip('"').strip("'")
days = int(os.environ.get('TOKEN_DAYS', '30'))
print(jwt.encode(
    {"sub": "1", "org_id": 1, "org_role": "owner",
     "iat": int(time.time()), "exp": int(time.time()) + days * 86400},
    secret, algorithm="HS256",
))
PY
)"

echo "Minted JWT (org_id=1, owner, ${TOKEN_DAYS}d TTL)"
echo "  ${TOKEN:0:40}..."
echo ""

# Each entry is the absolute path to a .cursor directory we want to
# (re)write. We always include the global ~/.cursor and the parent
# ~/work/.cursor (Cursor picks that up when the workspace root is
# ~/work itself), plus every immediate sub-directory under ~/work so
# newly cloned repos light up the first time they're opened.
declare -a CONFIG_DIRS=()
CONFIG_DIRS+=("$HOME/.cursor")
CONFIG_DIRS+=("$WORK_ROOT/.cursor")
if [ -d "$WORK_ROOT" ]; then
    for d in "$WORK_ROOT"/*/; do
        [ -d "$d" ] || continue
        CONFIG_DIRS+=("${d%/}/.cursor")
    done
fi

HOOK_SCRIPT="$PLATFORM_ROOT/extension/sidecar/hook.js"
if [ ! -f "$HOOK_SCRIPT" ]; then
    echo "WARN: hook script not found at $HOOK_SCRIPT — hooks.json will not be rewritten"
    HOOK_SCRIPT=""
fi

# Drive the actual JSON manipulation from Python so we get atomic,
# schema-aware writes (preserving any non-cognitivtrust entries the
# user may have added to mcp.json / hooks.json by hand).
TOKEN="$TOKEN" \
HOOK_SCRIPT="$HOOK_SCRIPT" \
CONFIG_DIRS_JSON="$(printf '%s\n' "${CONFIG_DIRS[@]}" | python3 -c 'import json,sys; print(json.dumps([l.strip() for l in sys.stdin if l.strip()]))')" \
python3 - <<'PY'
import json, os, pathlib, sys, time, base64

token = os.environ["TOKEN"]
hook_script = os.environ.get("HOOK_SCRIPT", "") or None
dirs = json.loads(os.environ["CONFIG_DIRS_JSON"])

MCP_KEY = "cognitivtrust"

def resolve_mcp_url() -> str:
    """Pick the MCP endpoint for the active deployment mode."""
    env_path = pathlib.Path(".env")
    env = env_path.read_text() if env_path.exists() else ""
    vals = {}
    for key in ("DOMAIN_MCP", "PUBLIC_IP"):
        m = __import__("re").search(rf"^{key}=(.*)$", env, __import__("re").M)
        vals[key] = (m.group(1).strip().strip('"').strip("'") if m else "")

    domain_mcp = vals["DOMAIN_MCP"]
    public_ip = vals["PUBLIC_IP"]

    if domain_mcp:
        return f"https://{domain_mcp.rstrip('/')}/mcp"
    if public_ip:
        return f"https://mcp-{public_ip}.nip.io/mcp"
    return "https://localhost/mcp"

MCP_ENTRY = {
    "type": "streamableHttp",
    "url": resolve_mcp_url(),
    "headers": {"Authorization": f"Bearer {token}"},
}

# Hook-event set must match the previously installed list so we don't
# accidentally drop events the backend registry expects.
HOOK_EVENTS = [
    "afterAgentResponse", "afterAgentThought", "afterFileEdit",
    "afterMCPExecution", "afterShellExecution", "beforeMCPExecution",
    "beforeReadFile", "beforeShellExecution", "beforeSubmitPrompt",
    "preCompact", "sessionEnd", "sessionStart", "stop",
    "subagentStart", "subagentStop",
]

def load_json(path: pathlib.Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text() or "{}")
    except Exception:
        return {}

def is_cognitivtrust_hook(entry: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    cmd = entry.get("command", "")
    return isinstance(cmd, str) and "extension/sidecar/hook.js" in cmd

for d_str in dirs:
    d = pathlib.Path(d_str)
    d.mkdir(parents=True, exist_ok=True)

    # mcp.json — replace the cognitivtrust entry, keep everything else.
    mcp_path = d / "mcp.json"
    mcp = load_json(mcp_path)
    mcp.setdefault("mcpServers", {})
    mcp["mcpServers"][MCP_KEY] = MCP_ENTRY
    mcp_path.write_text(json.dumps(mcp, indent=2) + "\n")

    # hooks.json — only touched when we have a real hook script path.
    if hook_script:
        hooks_path = d / "hooks.json"
        cfg = load_json(hooks_path)
        hooks = cfg.get("hooks") or {}
        hook_entry = {
            "command": f'node "{hook_script}" --token "{token}" --backend "https://localhost/api" --insecure'
        }
        for event in HOOK_EVENTS:
            current = hooks.get(event) or []
            others = [e for e in current if not is_cognitivtrust_hook(e)]
            hooks[event] = others + [hook_entry]
        cfg["version"] = 1
        cfg["hooks"] = hooks
        hooks_path.write_text(json.dumps(cfg, indent=2) + "\n")

    print(f"  updated {d_str}")
print()
print("=== expiry verification ===")
now = int(time.time())
for d_str in dirs:
    p = pathlib.Path(d_str) / "mcp.json"
    cfg = load_json(p)
    entry = ((cfg.get("mcpServers") or {}).get(MCP_KEY) or {})
    auth = (entry.get("headers") or {}).get("Authorization", "")
    jwt_str = auth.replace("Bearer ", "")
    if not jwt_str:
        print(f"  {p}: (no token)")
        continue
    try:
        body = json.loads(base64.urlsafe_b64decode(jwt_str.split(".")[1] + "=="))
        days_left = (body.get("exp", 0) - now) / 86400
        print(f"  {p}: expires in {days_left:.1f} days")
    except Exception as e:
        print(f"  {p}: (decode error: {e})")
PY

echo ""
echo "Done. In Cursor: Cmd+Shift+P → 'Reload MCP Servers' (or restart Cursor)."
