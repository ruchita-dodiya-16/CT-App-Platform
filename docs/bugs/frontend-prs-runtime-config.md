---
title: "Bug: Frontend PRS flags and API base URL"
tags: [bugs, frontend, prs, nginx, configuration]
---

# Frontend PRS flags and API base URL

**Fixed in**: `34d3ca4`, `5c97816f`, `59d7d1d` (2026-05-23)  
**Components**: `frontend/docker-entrypoint.sh`, `frontend/nginx` config, `runtime-env` / `api.js`

---

## Symptom

- Readiness tab missing on project detail despite Brain deployed.
- API calls went to `http://localhost:8000` or wrong host → CORS / 404.
- After changing flags in compose, UI still showed old behavior until hard refresh failed.

---

## Root cause

1. **`VITE_API_BASE_URL`** defaulted to a dev port instead of same-origin `/api`, breaking the platform **read proxy** path (`/api/v2/...`).
2. **PRS feature flags** defaulted off in `.env.example` while product expected demo-on behavior.
3. **`env.js`** could be cached by nginx/browser between container restarts.

---

## Fix

- Default `VITE_API_BASE_URL` empty → `buildApiUrl()` uses same-origin `/api`.
- `docker-entrypoint.sh` defaults `VITE_PRS_V2_ENABLED` and `VITE_PRS_PROJECT_TAB_ENABLED` to **true** in Docker.
- Nginx config prevents caching of runtime `env.js`.

---

## Troubleshooting

```bash
# Inspect generated runtime config inside frontend container
docker compose exec frontend cat /usr/share/nginx/html/env.js

# Expect PRS flags true when using stock entrypoint
curl -s http://localhost/app/env.js | grep PRS
```

Platform `.env` overrides (restart frontend only):

```bash
VITE_PRS_V2_ENABLED=true
VITE_PRS_PROJECT_TAB_ENABLED=true
VITE_API_BASE_URL=
docker compose up -d --no-deps frontend
```

Verify network path:

```bash
curl -s -o /dev/null -w "%{http_code}" \
  -H "Authorization: Bearer $JWT" \
  http://localhost/api/v2/projects/1/readiness
```

Expect `200` (or `403` if RBAC), not `404`.

---

## Prevention

- Prefer empty `VITE_API_BASE_URL` behind the platform proxy.
- Set explicit `false` in production if PRS UI should be hidden — do not rely on absent vars.
- See [PRS v2 Rollout](../features/governance/prs-v2-rollout.md).

---

## Related

- [Environment Variables — Frontend PRS](../development/environment-variables.md#prs-production-readiness-score)
