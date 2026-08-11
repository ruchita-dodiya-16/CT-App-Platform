#!/usr/bin/env bash
# Mint a short-lived HS256 JWT for org_id=1 (same claims as Makefile brain-jwt).
#
# Works when:
#   - a running container named `brain-api` exists (uses `docker exec`; no cwd needed), or
#   - you run from repo root and `docker compose` can reach `brain-api` (uses compose files
#     `docker-compose.yml` plus optional `brain/docker-compose.brain.yml` if present).
#
# Usage:
#   JWT=$(bash brain/tools/print_dev_jwt.sh)
#   curl -s -H "Authorization: Bearer $JWT" "http://localhost:18080/v1/changes?limit=10"
set -euo pipefail

_mint_py() {
  docker exec -i "$1" python - <<'PY'
import os, time, jwt

secret = os.environ.get("BRAIN_JWT_SECRET", "change-me-to-a-real-32+byte-secret")
print(
    jwt.encode(
        {
            "sub": "dev",
            "org_id": 1,
            "role": "admin",
            "aud": "cognitivtrust-platform",
            "iss": "cognitivtrust-platform",
            "iat": int(time.time()),
            "exp": int(time.time()) + 3600,
        },
        secret,
        algorithm="HS256",
    )
)
PY
}

# 1) Prefer a running brain-api container (no compose files required).
if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx 'brain-api'; then
  _mint_py brain-api
  exit 0
fi

# 2) Repo root: brain/tools -> platform root
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

COMPOSE=(docker compose -f docker-compose.yml)
if [[ -f brain/docker-compose.brain.yml ]]; then
  COMPOSE+=( -f brain/docker-compose.brain.yml )
fi

set +e
"${COMPOSE[@]}" exec -T brain-api python - <<'PY'
import os, time, jwt

secret = os.environ.get("BRAIN_JWT_SECRET", "change-me-to-a-real-32+byte-secret")
print(
    jwt.encode(
        {
            "sub": "dev",
            "org_id": 1,
            "role": "admin",
            "aud": "cognitivtrust-platform",
            "iss": "cognitivtrust-platform",
            "iat": int(time.time()),
            "exp": int(time.time()) + 3600,
        },
        secret,
        algorithm="HS256",
    )
)
PY
rc=$?
set -e

if [[ "$rc" -eq 0 ]]; then
  exit 0
fi

echo "error: could not mint JWT — start brain-api first, e.g.:" >&2
echo "  docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml up -d brain-api" >&2
echo "  (or ensure a container named brain-api is running)" >&2
exit 1
