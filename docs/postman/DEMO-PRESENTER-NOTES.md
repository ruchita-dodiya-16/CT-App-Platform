# Postman Demo — Presenter Notes

## One-time setup (before the meeting)

```bash
# 1. Generate a token and paste it into the Postman environment {{token}} field
python3 -c "
import re, time, jwt, pathlib
s = re.search(r'^JWT_SECRET=(.*)$', pathlib.Path('/Users/jimiljoshi/platform/.env').read_text(), re.M).group(1).strip().strip('\"').strip(\"'\")
tok = jwt.encode({'sub':'1','org_id':1,'org_role':'owner','roles':['admin'],'iat':int(time.time()),'exp':int(time.time())+86400}, s, algorithm='HS256')
print(tok)
"

# 2. Seed Brain data (safe to re-run — idempotent)
python3 /Users/jimiljoshi/platform/scripts/ingest_demo_data.py \
  --neo4j-uri bolt://localhost:7687 \
  --neo4j-pass "brain-neo4j-please-change" \
  --org-id 1
# Expected output: 14 atoms in ~0.7s

# 3. Ensure backend is up with Brain flags
cd /Users/jimiljoshi/platform
docker compose -f docker-compose.yml -f /tmp/brain-demo-flags.yml up -d backend
```

---

## Collection structure — what to run and when

| Folder | Time | Best for |
|---|---|---|
| 🚀 0 — Health | 30s | Always start here |
| 🧠 1 — Brain Knows Your Team | 4 min | Technical audience — they want to understand the data model |
| 🛠️ 2 — AI-Assisted Development | 5 min | Developer audience — show the tools they'd actually use |
| 📊 3 — Audit Trail | 1 min | Security / compliance audience |
| 🏛️ 4 — Leadership View | 3 min | CTO / VP Eng — board-level questions |
| ⚡ 5 — Speed Run | 3 min | Short slot, or closing a demo |

---

## The 3 WOW moments (folder 5 — speed run)

Run these in order. Each one is self-contained. Each one needs one click.

### WOW 1 — `⚡ WOW 1 — Brain knows about last week's incident`

**What to say as you hit Send:**
> "A developer typed 8 words: 'Add a Stripe webhook handler for payment events.' Before Cursor wrote anything, this fired."

**What to point at in the response:**
- Open the Postman Console (`View → Show Postman Console`)
- You'll see the printed output:
  ```
  Incidents Brain found: 4
    • PROD INCIDENT 2026-05-22: Stripe webhook replay attack...
    • INC-001 P1 — Stripe charge endpoint double-billed 142 customers...
  Code owners: ['Jimil Joshi', 'Priya Sharma']
  ```
- Alternatively, in the response body, expand `brain_context.recent_incidents`

**What to say after:**
> "Brain read the postmortem from 6 days ago. The developer didn't. Their AI coding tool did — before they wrote a line."

---

### WOW 2 — `⚡ WOW 2 — Vulnerable package blocked instantly`

**What to say:**
> "Same developer. They think: I need lodash. They type it in Cursor. This fires."

**What to point at:**
- `verdict: "block"` — in the response body, top field
- `summary: "Blocked 1 package"`
- Check the Console: `WOW 2 RESULT: verdict = block`

**What to say after:**
> "They never touched package.json. Before the command ran, it was already blocked. That's the only moment it's free to stop it — at the thought."

**Pro tip — show the contrast:**
- Change `npm_package` to `express`, `npm_version` to `4.18.2` → `verdict: allow`
- "Safe packages go through. Only vulnerable ones are stopped."

---

### WOW 3 — `⚡ WOW 3 — Ask in plain English, get team knowledge back`

**What to say:**
> "New developer, day one. They ask one question."

**What to point at:**
- `citations` array length (typically 10–15 items)
- Each citation has `type: "decision"` or `type: "incident"` or `type: "policy"` — real atoms
- `chain_hash` — starts with `sha256:`

**What to say after:**
> "Every fact in that answer traces back to a source. Slack message from April. ADR from May. Production incident from last week. The chain_hash at the bottom lets your auditors verify it wasn't hallucinated."

**Closing line:**
> "ChatGPT answers from the internet. Brain answers from your team. That's the product."

---

## What to say when things go sideways

| What happened | What to say | What to do |
|---|---|---|
| WOW 1 shows 0 incidents | "Let me refresh the Brain data — first run is a cold start." | Re-run `ingest_demo_data.py` in terminal |
| WOW 2 returns `allow` for lodash | "Let me confirm the package ecosystem." | Check `npm_package=lodash`, `npm_version=4.17.20`, ecosystem `npm` (not pip) |
| WOW 3 returns 0 citations | "Brain is assembling the context — the first call is slower." | Hit Send again — second call is faster |
| Any 5xx error | "Rebuilding the connection." | `docker compose -f docker-compose.yml -f /tmp/brain-demo-flags.yml up -d backend` |
| `degraded: true` in brain/ask | "Brain returns partial context when it's under load — still useful." | Acceptable in demo — highlight the `degraded` flag as a feature ("it tells you when to trust less") |

---

## The narrative in 3 sentences (use this as your closing)

> "Brain ingests your team's Slack threads, postmortems, ADRs, and GitHub history. Every Platform MCP tool — the ones that power your AI coding assistant in Cursor — is enriched with that context automatically. The developer just codes. Brain makes sure their AI acts like it's been on your team for years."
