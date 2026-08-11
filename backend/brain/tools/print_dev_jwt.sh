#!/usr/bin/env bash
# Mint a short-lived HS256 JWT for org_id=1 (same claims as Makefile brain-jwt).
#
# Works when:
#   - a running container named `brain-api` exists (uses `docker exec`; no cwd needed), or
#   - you run from repo root and `docker compose` can reach `brain-api` (uses all three
#     compose files: docker-compose.yml + docker-compose.dev.yml + docker-compose.brain.yml).
#
# Usage:
#   JWT=$(bash backend/brain/tools/print_dev_jwt.sh)
#   curl -sk -H "Authorization: Bearer $JWT" "https://localhost/brain-api/v1/changes?limit=10"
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

# 2) Repo root: backend/brain/tools -> repo root (3 levels up)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$ROOT"

COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.dev.yml)
if [[ -f docker-compose.brain.yml ]]; then
  COMPOSE+=( -f docker-compose.brain.yml )
fi
if [[ -f .env.brain ]]; then
  COMPOSE+=( --env-file .env.brain )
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
echo "  make brain-up" >&2
echo "  (or ensure a container named brain-api is running)" >&2
exit 1
