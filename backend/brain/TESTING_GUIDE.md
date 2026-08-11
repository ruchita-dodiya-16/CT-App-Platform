# CognitivTrust Brain — Local Testing Guide (GitHub + Slack Integration)

**Audience:** New team members who have never worked with Brain, webhooks, ngrok, or this platform before.

**Platforms:** macOS and Windows

---

## Prerequisites

### Software to Install

| Tool | macOS | Windows |
|------|-------|---------|
| Docker Desktop | [docker.com/products/docker-desktop](https://www.docker.com/products/docker-desktop/) | Same link, choose Windows |
| Git | `brew install git` or [git-scm.com](https://git-scm.com) | [git-scm.com](https://git-scm.com) (includes Git Bash) |
| ngrok | `brew install ngrok` | [ngrok.com/download](https://ngrok.com/download) → Windows zip |
| GitHub CLI (optional) | `brew install gh` | `winget install GitHub.cli` |
| A terminal | Terminal.app or iTerm2 | Git Bash, PowerShell, or Windows Terminal |

### Docker Settings

- **Memory:** Allocate at least **10 GB RAM** to Docker Desktop (Settings → Resources → Memory)
- **Disk:** Ensure at least **10 GB free** disk space

### Accounts Needed

- GitHub account (personal is fine)
- Slack workspace access (ask your team lead)
- ngrok account (free at [ngrok.com](https://ngrok.com) — sign up with GitHub)

---

## Step 1: Clone the Repository

```bash
# macOS / Windows (Git Bash)
git clone https://github.com/CognitivTrust/platform.git
cd platform
git checkout <commit-hash-your-lead-gives-you>
```

---

## Step 2: Get Environment Files

Ask your team lead for these two files (they contain secrets — never commit them):

1. **`.env`** — goes in the `platform/` root folder
2. **`.env.brain`** — goes in the `platform/` root folder

These contain all the shared app credentials (GitHub App keys, Slack tokens, etc.).

---

## Step 3: Start Everything

```bash
# Start the platform + Brain stack
docker compose -f docker-compose.yml -f docker-compose.dev.yml -f backend/brain/docker-compose.brain.yml up -d
```

Wait 2–3 minutes for all containers to start. Check status:

```bash
docker ps --format "table {{.Names}}\t{{.Status}}" | sort
```

You should see ~30+ containers running. Key ones:

| Container | What it does |
|-----------|-------------|
| `backend` | Main platform API — receives webhooks |
| `brain-api` | Brain service — queries the graph |
| `brain-extractor-stream` | Processes raw events into graph atoms |
| `neo4j-brain-fresh` | Graph database — stores all Brain data |
| `redpanda` | Message broker — connects everything |

---

## Step 4: Set Up ngrok (Public URL for Webhooks)

### Why ngrok?

GitHub and Slack need to **send** webhook events to your machine. But your machine is behind a router/firewall. ngrok creates a public URL that tunnels traffic to your local Docker containers.

```
┌─────────┐     webhook      ┌───────────┐     tunnel      ┌─────────────────┐
│ GitHub  │ ──────────────► │   ngrok   │ ──────────────► │ Your localhost  │
│ / Slack │                  │  (cloud)  │                  │ (Docker)        │
└─────────┘                  └───────────┘                  └─────────────────┘
```

### 4a. Create ngrok Account

1. Go to [ngrok.com](https://ngrok.com) → Sign up (free)
2. After login, go to **Your Authtoken** page
3. Copy your authtoken

### 4b. Authenticate ngrok

**macOS:**
```bash
ngrok config add-authtoken YOUR_TOKEN_HERE
```

**Windows (PowerShell):**
```powershell
ngrok config add-authtoken YOUR_TOKEN_HERE
```

### 4c. Start ngrok

**macOS:**
```bash
ngrok http https://localhost:443
```

**Windows:**
```powershell
ngrok http https://localhost:443
```

You'll see output like:

```
Session Status   online
Forwarding       https://a1b2c3d4e5.ngrok-free.app → https://localhost:443
```

**Copy that `https://....ngrok-free.app` URL.** This is your public webhook URL.

> **Important:**
> - Keep this terminal open! If you close it, the URL dies and webhooks stop working.
> - Each time you restart ngrok, you get a NEW URL and must update GitHub/Slack settings.
> - You can check your ngrok dashboard at http://127.0.0.1:4040

---

## Step 5: Set Up GitHub App Webhook

### What is a GitHub App?

A GitHub App is a bot that GitHub sends events to (like "a PR was opened" or "code was pushed"). Our platform's GitHub App is already created — you just need to point its webhook URL to YOUR ngrok.

### 5a. Get Access

Ask your team lead for access to the GitHub App settings page:
- Go to: https://github.com/settings/apps (or the org's app settings)
- Find the app named **"webhookcloud"** (or whatever your team uses)

### 5b. Update Webhook URL

1. Click the app → **General** tab
2. Find **Webhook URL** field
3. Set it to:
   ```
   https://YOUR-NGROK-URL.ngrok-free.app/api/v1/plugins/github/webhooks
   ```
   (Replace `YOUR-NGROK-URL` with your actual ngrok subdomain)
4. **Webhook secret** — should already be set. Don't change it.
5. Click **Save changes**

### 5c. Install the App on Test Repos

1. In the same GitHub App settings → **Install App** (left sidebar)
2. Install it on the test GitHub account (e.g., `jimil-ct`)
3. Choose **"All repositories"** or select specific test repos

### 5d. Verify It Works

Open a new terminal and run:

```bash
docker logs backend 2>&1 | grep "github/webhooks" | tail -5
```

Then create a test PR in any installed repo. You should see log lines like:

```
POST /v1/plugins/github/webhooks
brain_bridge: emitted to raw.git org_id=1 kind=pr_open repo=...
```

---

## Step 6: Set Up Slack App Webhook

### What is a Slack App?

A Slack App listens to messages in channels. When someone posts a message, Slack sends an event to our platform. The Brain then indexes those discussions and can correlate them with PRs and code changes.

### 6a. Get Access

Ask your team lead for access to the Slack App settings:
- Go to: https://api.slack.com/apps
- Find the app (ask your lead for the name)

### 6b. Update Event Subscriptions URL

1. Click the app → **Event Subscriptions** (left sidebar)
2. Toggle **Enable Events** = ON
3. Set **Request URL** to:
   ```
   https://YOUR-NGROK-URL.ngrok-free.app/api/v1/plugins/slack/webhooks
   ```
4. Slack will send a verification challenge. If your backend is running, it will respond automatically and you'll see a green checkmark ✓
5. Click **Save Changes**

> If verification fails, check:
> - Is your backend container running? (`docker ps | grep backend`)
> - Is ngrok running and showing the correct URL?
> - Try refreshing and re-entering the URL

### 6c. Verify Bot Event Subscriptions

Under **Subscribe to bot events**, ensure these are present:
- `message.channels`
- `message.groups`
- `message.im`

If not, click "Add Bot User Event" and add them.

### 6d. Verify It Works

1. Post a message in the connected Slack channel (ask your lead which channel)
2. Check logs:
   ```bash
   docker logs backend 2>&1 | grep -i "slack" | tail -10
   ```
3. You should see entries like:
   ```
   POST /v1/plugins/slack/webhooks
   brain_bridge: emitted to raw.chat org_id=1 ...
   ```

---

## Step 7: Verify the Brain Pipeline

### 7a. Open Neo4j Browser

Open in your web browser:
- **URL:** http://localhost:7475
- **Username:** `neo4j`
- **Password:** `brain-neo4j-please-change`

### 7b. Run Verification Queries

Copy and paste these into the Neo4j query box (one at a time):

**See all data types and counts:**
```cypher
MATCH (n:Atom) RETURN DISTINCT n.type AS type, count(n) AS count ORDER BY count DESC;
```

**See recent PRs/changes:**
```cypher
MATCH (n:Atom {type: 'change'}) RETURN n.id, n.title, n.event_time ORDER BY n.event_time DESC LIMIT 5;
```

**See Slack messages:**
```cypher
MATCH (n:Atom {type: 'discussion'}) RETURN n.id, n.summary ORDER BY n.event_time DESC LIMIT 5;
```

**See governance policies:**
```cypher
MATCH (n:Atom {type: 'policy'}) RETURN n.id, n.title;
```

**See security threats detected:**
```cypher
MATCH (n:Atom {type: 'threat'}) RETURN n.id, n.title, n.summary LIMIT 5;
```

**See all relationships:**
```cypher
MATCH ()-[r]->() RETURN type(r) AS relationship, count(r) AS count ORDER BY count DESC;
```

### 7c. Check Topic Flow (Command Line)

```bash
# See all Redpanda topics
docker exec redpanda rpk topic list

# Check if GitHub events are flowing (LAG should be 0)
docker exec redpanda rpk group describe brain-extractor.github_extractor

# Check if Slack events are flowing (LAG should be 0)
docker exec redpanda rpk group describe brain-extractor.slack_extractor

# Check governance events
docker exec redpanda rpk group describe brain-extractor.governance_extractor
```

---

## Step 8: Testing Checklist

### GitHub Integration

- [ ] Create a PR in a connected repo
- [ ] Check `docker logs backend 2>&1 | grep "raw.git"` for webhook receipt
- [ ] Wait 5–10 seconds for processing
- [ ] In Neo4j: `MATCH (n:Atom {type: 'change'}) RETURN n.id, n.event_time ORDER BY n.event_time DESC LIMIT 3;`
- [ ] In Neo4j: `MATCH (n:Atom {type: 'code'}) RETURN n.id LIMIT 5;`
- [ ] In Neo4j: `MATCH (n:Atom {type: 'threat'}) RETURN n.id, n.title LIMIT 5;`

### Slack Integration

- [ ] Post a message in the connected channel
- [ ] Check `docker logs backend 2>&1 | grep -i "slack"` for webhook
- [ ] Wait 5–10 seconds for processing
- [ ] In Neo4j: `MATCH (n:Atom {type: 'discussion'}) RETURN n.id, n.summary ORDER BY n.event_time DESC LIMIT 3;`

### Governance (Policies)

- [ ] Open https://localhost/app/governance in browser
- [ ] Create a new policy (any name/description)
- [ ] Wait 5–10 seconds
- [ ] In Neo4j: `MATCH (n:Atom {type: 'policy'}) RETURN n.id, n.title;`

---

## Troubleshooting

### Webhooks Not Arriving

| Symptom | Cause | Fix |
|---------|-------|-----|
| No log entries for webhooks | ngrok not running | Start ngrok: `ngrok http https://localhost:443` |
| 502 errors in ngrok dashboard | Backend container crashed | `docker restart backend` |
| Slack URL verification failed | Backend not responding | Check `docker ps` → backend must be "healthy" |
| GitHub shows "failed delivery" | Wrong URL or ngrok restarted | Update webhook URL in GitHub App settings |

### Data Not Appearing in Neo4j

| Symptom | Cause | Fix |
|---------|-------|-----|
| No atoms after webhook | Extractor not running | `docker restart brain-extractor-stream` |
| Extractor crash-looping | Check its logs | `docker logs brain-extractor-stream 2>&1 \| tail -30` |
| Neo4j not accessible | Container down | `docker restart neo4j-brain-fresh` |
| Consumer LAG growing | Extractor stuck | `docker restart brain-extractor-stream` |

### Docker Issues

| Symptom | Cause | Fix |
|---------|-------|-----|
| Containers exiting with code 137 | Out of memory | Increase Docker RAM to 10+ GB |
| "port already in use" | Another service using port | Stop other containers: `docker stop $(docker ps -q)` |
| Images fail to pull | Auth issue | `docker login ghcr.io` with your GitHub token |
| Containers won't start | Network missing | Run `docker compose up -d` without brain first, then add brain |

### Windows-Specific Issues

| Symptom | Cause | Fix |
|---------|-------|-----|
| Line ending errors in `.env` | Windows CRLF vs Unix LF | `git config --global core.autocrlf input` and re-clone |
| Docker won't start | WSL 2 not enabled | Docker Settings → General → Use WSL 2 backend |
| `localhost` not resolving | Windows networking | Use `127.0.0.1` instead of `localhost` |
| Permission denied errors | Need admin access | Run terminal as Administrator |
| Slow container startup | WSL 2 file system | Clone repo inside WSL: `\\wsl$\Ubuntu\home\...` |

---

## Understanding What You're Testing

### The Data Flow

```
You type in Slack            You open a PR on GitHub          You create a Policy
       │                            │                               │
       ▼                            ▼                               ▼
   Slack sends                 GitHub sends                   Platform saves
   webhook event               webhook event                  & emits event
       │                            │                               │
       ▼                            ▼                               ▼
   ngrok tunnels ──────────► Your local machine ◄─────────── (direct, no ngrok needed)
       │                            │                               │
       ▼                            ▼                               ▼
   Backend receives ────► Produces to Redpanda (message broker) ◄───┘
                                    │
              ┌─────────────────────┼─────────────────────┐
              ▼                     ▼                     ▼
        raw.chat              raw.git              raw.governance
         topic                 topic                   topic
              │                     │                     │
              └─────────────────────┼─────────────────────┘
                                    ▼
                      brain-extractor-stream
                      (consumes events, extracts data,
                       detects threats, parses code)
                                    │
                                    ▼
                           Neo4j Graph Database
                      (atoms + relationships = the Brain)
```

### What the Brain Extracts from Each Source

| Source | What gets extracted | Example |
|--------|-------------------|---------|
| GitHub PR | Code files, functions, threats (SQL injection, hardcoded secrets, etc.), dependencies | "Possible SQL Injection in export_customer_data" |
| Slack message | Discussion atoms linked to PRs/changes via keywords | "feat/payment is ready to review" → linked to that PR |
| Governance policy | PolicyAtom with rules, enforcement mode | "Block code containing rm -rf" |
| External APIs (NVD) | CVE vulnerabilities matched to your dependencies | "CVE-2025-XXXXX affects urllib3 1.26.5" |

### What is a change_id?

Every event in the graph is linked to a **change_id** — a unique identifier for one logical piece of work. Think of it as a thread connecting: intent → code → PR → review → merge → deploy.

Format: `chg_01KRABCDEF26CHARS...`

If you don't explicitly provide one (most cases), the system auto-creates one for each event.

---

## Quick Reference Card

```
╔══════════════════════════════════════════════════════════════════╗
║  URLS                                                            ║
╠══════════════════════════════════════════════════════════════════╣
║  Platform UI:      https://localhost/app                          ║
║  Neo4j Browser:    http://localhost:7475                          ║
║  Brain API docs:   http://localhost:18080/docs                    ║
║  ngrok dashboard:  http://127.0.0.1:4040                         ║
╠══════════════════════════════════════════════════════════════════╣
║  WEBHOOK URLS (replace NGROK with your ngrok domain)             ║
╠══════════════════════════════════════════════════════════════════╣
║  GitHub:  https://NGROK/api/v1/plugins/github/webhooks           ║
║  Slack:   https://NGROK/api/v1/plugins/slack/webhooks            ║
╠══════════════════════════════════════════════════════════════════╣
║  USEFUL COMMANDS                                                 ║
╠══════════════════════════════════════════════════════════════════╣
║  Start all:        docker compose -f docker-compose.yml          ║
║                    -f docker-compose.dev.yml                      ║
║                    -f backend/brain/docker-compose.brain.yml up -d ║
║                                                                  ║
║  Check status:     docker ps                                     ║
║  Backend logs:     docker logs backend -f                        ║
║  Extractor logs:   docker logs brain-extractor-stream -f         ║
║  Restart backend:  docker restart backend                        ║
║  Stop everything:  docker compose -f docker-compose.yml          ║
║                    -f docker-compose.dev.yml                      ║
║                    -f backend/brain/docker-compose.brain.yml down  ║
║                                                                  ║
║  Neo4j shell:      docker exec -i neo4j-brain-fresh              ║
║                    cypher-shell -u neo4j                          ║
║                    -p 'brain-neo4j-please-change'                 ║
║                                                                  ║
║  Topic status:     docker exec redpanda rpk topic list           ║
║  Consumer lag:     docker exec redpanda rpk group list           ║
╚══════════════════════════════════════════════════════════════════╝
```

---

## PRS v2 Validation

Use this checklist when validating the Prod Readiness Score flow against
`implementation_docs/Prod-Readiness-Score/DESIGN.md`.

1. Bring up the Brain stack:

```powershell
docker compose -f docker-compose.yml `
  -f docker-compose.dev.yml `
  -f backend/brain/docker-compose.brain.yml `
  --env-file .env.brain up -d
```

2. Replay the deterministic demo change:

```powershell
docker exec brain-api sh -lc "python /src/brain/tools/seed_demo_change.py"
```

3. Verify the four PRS v2 read surfaces:

```powershell
$jwt = docker exec brain-api python -c "import os,time,jwt; s=os.environ['BRAIN_JWT_SECRET']; print(jwt.encode({'sub':'dev','org_id':1,'role':'admin','aud':'cognitivtrust-platform','iss':'cognitivtrust-platform','iat':int(time.time()),'exp':int(time.time())+3600}, s, algorithm='HS256'))"

curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/changes/chg_8a2f/readiness?org_id=1"
curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/changes/chg_8a2f/readiness/history?org_id=1"
curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/changes/chg_8a2f/readiness/explain?org_id=1"
curl.exe -H "Authorization: Bearer $jwt" "http://localhost:18080/v1/readiness/timeseries?org_id=1&from=2026-05-18&to=2026-05-20"
```

Expected results:

- `readiness` returns `schema_version = "readiness.v2"` and the 9 v2 components:
  `plan_check`, `ci`, `risk`, `human_review`, `precedent`, `rollback`,
  `antipattern`, `service_crit`, `agent_track`.
- `history` returns immutable recompute snapshots from `readiness_timeseries`.
- `explain` returns `200`; if the LLM backend is unavailable it must degrade
  with `narrative = null` and `degraded_reason = "llm_unavailable"` instead of
  failing the route.
- `timeseries` returns sprint/service/agent aggregates directly from
  `readiness_timeseries` even if the materialized views are absent.

4. Confirm the write path if the read path looks suspicious:

```powershell
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change "MATCH (n:Atom {org_id:1, change_id:'chg_8a2f', type:'readiness_snapshot'}) RETURN count(n)"
docker exec postgres-brain psql -U brain -d brain -c "SELECT count(*) FROM readiness_timeseries WHERE org_id = 1 AND change_id = 'chg_8a2f';"
```

The PRS feature is considered healthy only when both the immutable snapshot
write path and all four read surfaces succeed on the same replay.

---

## FAQ

**Q: Can multiple people test at the same time?**
A: Only one person can use the shared webhook URL at a time. Whoever has ngrok running receives the webhooks. To test simultaneously, each person needs their own ngrok URL and must update the GitHub/Slack app settings when it's their turn.

**Q: My ngrok URL changed — what do I do?**
A: Update both the GitHub App webhook URL and Slack Event Subscriptions URL with your new ngrok domain. Then the webhooks will reach you again.

**Q: How do I know if data is flowing?**
A: Check the ngrok dashboard at http://127.0.0.1:4040 — you'll see every request coming in. Green = success, Red = error.

**Q: I see errors about "DateTime parsing" in extractor logs — what do I do?**
A: This is a known issue with certain timestamp formats. Report it to your team lead with the full error message from `docker logs brain-extractor-stream`.

**Q: Where do I see the Brain data visually?**
A: Neo4j Browser at http://localhost:7475. Log in with `neo4j` / `brain-neo4j-please-change`. Run: `MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 50;` to see a visual graph.

**Q: I created a policy but it doesn't show in Neo4j?**
A: Wait 5–10 seconds for processing. If still missing, check `docker logs brain-extractor-stream 2>&1 | grep governance`. If no logs, restart the backend: `docker restart backend`.

---

## PRS v2 Testing Note

When validating PRS v2, cover the `/v2/changes/...`, `/v2/projects/...`, `/v2/readiness/...`, and `POST /v2/prs/presentation` paths together. The expected contract is that the score, band, confidence, and merge verdict remain deterministic while the human-readable text falls back safely when the explainer is disabled or degraded.
