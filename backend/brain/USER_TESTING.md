# Context Brain — End-User Test Guide

This is the "I am a normal Cognitivtrust user, how do I see the Brain in
action?" guide. There are three personas and three ways in.

---

## TL;DR

1. **Operator (you)**: bring everything up + flip the flags.
   ```bash
   make brain-up
   make brain-init          # one-time: schema, topics, migrations
   make brain-smoke         # confirm the pipes are connected
   ```
2. **Backend tester (curl)**: exercise the REST + verify endpoints directly.
   See § 2.
3. **End user (browser)**: log into the platform, click into the new
   `Brain → Changes` nav item. See § 3.
4. **Cursor user (MCP)**: add the `brain-mcp` server to `~/.cursor/mcp.json`
   so the IDE asks the Brain for context inline. See § 4.

---

## 1. One-time operator bootstrap

```bash
# from repo root
cp .env.brain.example .env.brain                          # if not done yet
# edit .env.brain — set BRAIN_JWT_SECRET to a real 32+ byte value

make brain-up            # docker compose up -d (platform + brain overlay)
make brain-init          # apply Neo4j schema, postgres migrations, redpanda topics
make brain-smoke         # 11-check end-to-end smoke; exits non-zero on failure
```

To enable Brain features inside the existing platform, set in `.env`:

```bash
BRAIN_ENABLED=true
BRAIN_PR_ANALYSIS=true       # enrich GitHub/ADO PR analyses
BRAIN_IDE_GUIDANCE=true      # enrich governance check responses
BRAIN_GOVERNANCE=true        # emit governance verdicts to the bus
BRAIN_PHASE3=true            # consult Brain for Phase-3 baseline
BRAIN_SLACK=true             # forward Slack messages
BRAIN_VERIFY_AGENT=true      # gate agent edits via /verify
BRAIN_CHANGE_VIEW=true       # default true; UI Change view
```

…and restart the platform (`docker compose restart backend celery-worker celery-beat`).
See `brain/INTEGRATIONS.md` for the full flag → integration map.

---

## 2. Backend tester (curl) — full pipeline in 30 s

```bash
# Mint a dev JWT (org_id=1, role=admin)
JWT=$(make brain-jwt | tr -d '\r\n')

# Health
curl -s http://localhost:18080/health
curl -s http://localhost:18080/ready

# Submit an Intent atom (REST → producer → bus → linker → Neo4j)
curl -sX POST http://localhost:18080/v1/atoms \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{
    "org_id": 1,
    "type": "intent",
    "source_system": "manual",
    "payload": {"task": "harden /reset-password", "files_touched": ["backend/api/v1/routes/auth.py"]}
  }' | jq .

# Pull recent atoms back
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v1/atoms?type=intent&limit=10" | jq .

# Free-form natural-language query
curl -sX POST http://localhost:18080/v1/query \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{"q":"What changed in /reset-password recently?","org_id":1,"top_k":5}' | jq .

# Strategy-driven context bundle (used by IDE guidance)
curl -sX POST http://localhost:18080/v1/context \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{"strategy":"ide_guidance","org_id":1,"inputs":{"files":["backend/api/v1/routes/auth.py"]}}' | jq .

# Agent-action verify
curl -sX POST http://localhost:18080/v1/changes/chg_8a2f/verify \
  -H "Authorization: Bearer $JWT" -H "Content-Type: application/json" \
  -d '{
    "agent": {"id":"cli-tester","kind":"custom","version":"1.0"},
    "proposed_action": {
      "kind":"code_edit",
      "summary":"add Secure cookie attribute",
      "files":["backend/api/v1/routes/auth.py"]
    }
  }' | jq .
```

The whole flow above is what `make brain-smoke` automates.

---

## 3. End-user (browser) — Brain pages in the platform UI

The frontend already ships five Brain pages, gated by `VITE_BRAIN_ENABLED`.

### 3a. Local-dev (vite dev server)

```bash
cd frontend
echo "VITE_BRAIN_ENABLED=true"          >> .env.local
echo "VITE_BRAIN_API_URL=http://localhost:18080" >> .env.local
echo "VITE_BRAIN_VERIFY_AGENT=true"     >> .env.local
npm run dev
```

Then open:

- http://localhost:5173/brain/changes — list of Change atoms with readiness
  bands (`green`, `yellow`, `red`) computed deterministically from CI +
  policy + threat coverage. Click a row → ChangeView.
- http://localhost:5173/brain/changes/chg_8a2f — the rich Change page:
  intent → PRs → merges → CI → CVE timeline; readiness tile; reviewers; the
  "explain why this is yellow" panel.
- http://localhost:5173/brain/graph — Cytoscape-rendered atom subgraph for
  the currently-selected Change.
- http://localhost:5173/brain/review-queue — atoms quarantined by the
  confidence/corroboration layer; admin reviewer accepts / rejects.
- http://localhost:5173/brain/admin/connectors — upload generic-connector
  YAML, dry-run, and promote.

The nav item `Brain` appears automatically when `VITE_BRAIN_ENABLED=true`.

### 3b. Docker / production (same-origin Brain API)

The SPA defaults to **`/app/brain-api/`** (see `frontend/nginx.conf`) when
`VITE_BRAIN_API_URL` is unset, so the browser talks to Brain over **HTTPS
without mixed-content** (important for Brave / strict browsers).

Leave `VITE_BRAIN_API_URL` empty in `.env` for Docker. If you maintain a
separate edge proxy, forward `/app/brain-api/` (or `/brain-api/` at root) to
`brain-api:8080` the same way.

Legacy note: some deployments used `location /brain/` → `brain-api:8080/`; the
in-repo frontend image uses **`/app/brain-api/`** to match `VITE_APP_BASE_PATH`.

Rebuild the frontend after flipping Brain flags:

```bash
echo "VITE_BRAIN_ENABLED=true" >> frontend/.env.production
docker compose build frontend
docker compose up -d frontend
```

Now any logged-in platform user automatically sees the Brain nav.

---

## 4. Cursor / Claude Code user (MCP)

The `brain-mcp` container is a stdio MCP server that exposes Brain queries
as Cursor tools (`brain.query`, `brain.context`, `brain.verify`, …).

```bash
# 1. Make sure the image is built
docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml \
  --profile mcp build brain-mcp

# 2. Add to ~/.cursor/mcp.json (or Claude Code equivalent)
{
  "mcpServers": {
    "cognitivtrust-brain": {
      "command": "docker",
      "args": [
        "compose",
        "-f", "/abs/path/to/platform/docker-compose.yml",
        "-f", "/abs/path/to/platform/brain/docker-compose.brain.yml",
        "--profile", "mcp",
        "run", "--rm", "-T", "brain-mcp"
      ],
      "env": {
        "BRAIN_API_INTERNAL_URL": "http://localhost:18080",
        "BRAIN_JWT": "<paste a long-lived JWT here>"
      }
    }
  }
}
```

Restart Cursor → the new tools appear under the MCP icon → ask the agent
"What did the Brain say about backend/api/v1/routes/auth.py?" and you'll see
it call `brain.context` under the hood.

---

## 5. Health, logs, debugging

```bash
make brain-ps               # status of every brain container
make brain-logs             # tail logs of all brain services
make brain-tail SVC=brain-api
make brain-shell-api        # bash inside brain-api
make brain-shell-neo4j      # cypher-shell against neo4j-brain
make brain-shell-pg         # psql against postgres-brain

# Manually replay the demo Change at any time
make brain-seed             # publishes the chg_8a2f event sequence
```

`make brain-smoke` is safe to run anytime; it doesn't mutate Neo4j beyond
re-seeding the demo Change.

---

## 6. Common first-run problems

| Symptom | Likely cause | Fix |
|---|---|---|
| `POST /v1/atoms` hangs ~10 s | spaCy `en_core_web_lg` is auto-downloading | Rebuild brain-api: `make brain-rebuild`. The Dockerfile bakes `en_core_web_sm`. |
| `GET /v1/changes/chg_8a2f` → 404 after seeding | streaming `WebhookExtractor.consume_loop` not yet running as a long-running service (V1.1) | Use the REST path (`POST /v1/atoms`) — that goes through the linker and works today. See `brain/INTEGRATIONS.md` § 4. |
| `network appnet declared as external …` | first-time bring-up before the platform's compose has created `platform_appnet` | Run `docker compose up -d` (no `-f` overlay) once first, or run `make brain-up`. |
| `litellm-proxy` restart loop | optional service active | It's behind `--profile llm`; only enable when you need cost-controlled LLM routing. |
| Frontend `Brain` nav missing | `VITE_BRAIN_ENABLED` not set | See § 3. |
| Cursor doesn't see Brain tools | `brain-mcp` not in `~/.cursor/mcp.json` | See § 4. |
