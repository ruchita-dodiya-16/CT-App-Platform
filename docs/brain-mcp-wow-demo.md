# CognitivTrust Platform — Live Demo
## "The AI Coding Assistant That Knows Your Team"

**Audience**: Engineering leaders, CTOs, developers  
**Duration**: 12–15 minutes  
**Setup**: Open `/Users/jimiljoshi/work/brain-payment-api` in Cursor  
**Key message**: Brain is wired into every Platform MCP tool. The developer just codes. Brain makes each tool answer with your organisation's actual history — incidents, decisions, team conventions, code owners.

---

## The problem in one sentence

> "ChatGPT and Copilot are smart, but they've never worked at your company. They don't know about the production incident last week, the ADR your team wrote in March, or who actually owns that file. So every answer is generic."

---

## What the audience is about to see

**7 Platform MCP tools** — all working together in a single developer coding session. Each one is enriched by Brain, which has ingested:

| What Brain ingested | Examples |
|---|---|
| Production incidents | Stripe replay attack (6 days ago), double-charge incident, cache poisoning |
| Slack discussions | HMAC PSA, caching conventions, idempotency RFC |
| ADRs & policies | ADR-022 (HMAC mandatory), ADR-023 (cache key scoping) |
| Code owners | @jimil → webhook.py, payment.py; @priya → stripe_gateway.py |
| Open PRs | PR #3: Stripe webhook handler |
| Past agent verdicts | What previous Cursor sessions flagged in this repo |

The developer doesn't call Brain directly. They just code. Brain is the memory behind every answer.

---

## The scenario

> "Meet a developer joining the payments team today. Their first task: add Stripe webhook support to `brain-payment-api`. Watch what their AI coding assistant knows — and does — automatically."

---

## Tool 1 — secure_intent: "Starting a new task"

**[Open `src/webhook.py`. Type in Cursor:]**

```
I need to build a Stripe webhook handler for this repo. Where do I start?
```

**[What Brain feeds into this tool]**

```
BRAIN CONTEXT — brain.ide_guidance:
  known code owners: Priya Sharma (person), Jimil Joshi (person)
  past incidents:
    [high] 6d ago: PROD INCIDENT 2026-05-22 — Stripe webhook replay attack.
      Missing HMAC signature verification. 3 accounts affected, $420 reversed.
    [high] 10d ago: INC-001 — 142 customers double-charged. Root cause:
      missing idempotency key on retry path.
  what prior AI sessions flagged here:
    [FLAGGED/critical] verify=False in process_payment — bypasses TLS cert check
    [FLAGGED/critical] SQL injection in authenticate_user — f-string with user input
    [BLOCK] 0d ago — 2 findings blocked, 3 risky patterns detected
```

**[Cursor responds:]**

> 📡 **Brain found for this task:**
> - There was a **production replay attack on this exact endpoint 6 days ago** — an old Stripe event was replayed and double-credited 3 accounts because the handler didn't verify the signature.
> - 10 days ago: 142 customers were double-charged — missing idempotency key on the retry path.
> - Code owners: **@Jimil Joshi** (webhook.py, payment.py) and **@Priya Sharma** (stripe_gateway.py).
>
> Based on this, before I write a line: HMAC verification is non-negotiable here. Let me show you the pattern the team settled on.

**[Show `src/webhook.py` that already exists — point to the `verify_stripe_signature` call]**

**[Say to audience:]**
> "The developer hasn't opened a wiki. Hasn't talked to Jimil. Cursor read the incident postmortem and the Slack thread from the morning of the attack. It knew before the developer typed their second word."

---

## Tool 2 — secure_plan_check: "Review my plan before I build"

**[Type in Cursor:]**

```
My plan: create webhook.py with a /webhooks/stripe route. 
Verify the Stripe-Signature header first, then route to handlers 
for payment_intent.succeeded and charge.refunded. 
Store results in the DB. What am I missing?
```

**[What Brain feeds into this tool]**  
Brain provides the `prior decisions`, `ADRs`, and `incidents` from the intent step. The plan checker cross-references the plan against those.

**[Cursor responds:]**

> 📋 **Plan review — Brain cross-referenced your plan:**
>
> ✅ HMAC check is in the plan — correct, this was the root cause of the May 22 incident.
>
> ⚠️ **Missing**: Idempotency key handling. INC-001 (10d ago) was caused by the retry path calling the gateway twice without an idempotency key. Your plan stores to DB *after* the Stripe call — if the DB write fails, the retry will hit Stripe again. Add `X-Idempotency-Key` propagation from the incoming webhook event.
>
> ⚠️ **Missing**: Unknown event types should return `200` immediately. Returning `4xx` for unhandled events causes Stripe to retry indefinitely.
>
> Everything else looks solid. Revise the plan with those two points?

**[Say to audience:]**
> "The plan critic didn't just apply generic rules. It caught the idempotency gap *because* it knew about INC-001. That's the specific incident that burned this team 10 days ago."

---

## Tool 3 — verify_dependencies: "I want to add a library"

**[Type in Cursor:]**

```
I need a JS utility for deep object merging. 
Can I do npm install lodash?
```

**[Cursor responds — verified live]**

> 🚫 **Blocked by Platform policy:**
>
> `lodash@4.17.20` has known vulnerabilities tracked by the platform. This version cannot be installed.
>
> **Drop-in alternative** — no dependency needed:
> ```javascript
> // Deep merge using structuredClone (Node 17+)
> const merged = { ...base, ...overrides };
> // Or for nested objects:
> const deepMerge = (a, b) => ({ ...a, ...b, 
>   ...Object.keys(b).filter(k => typeof b[k] === 'object')
>     .reduce((acc, k) => ({ ...acc, [k]: deepMerge(a[k] || {}, b[k]) }), {})
> });
> ```

**[Say to audience:]**
> "The developer never opened `package.json`. Never ran `npm install`. The vulnerability was caught before it entered the codebase — at the thought stage. That's the only place it's cheap to stop it."

---

## Tool 4 — secure_diff_review: "Check my code before I commit"

**[Show `src/webhook.py` in the editor. Type in Cursor:]**

```
I've written the webhook handler. Can you review the diff and 
tell me if anything looks wrong before I commit?
```

**[What Brain feeds into this tool]**  
Brain provides `threats`, `prior agent verdicts`, and `policy atoms`. The diff critic sees the team's documented patterns and what prior agents blocked.

**[Cursor responds:]**

> 🔍 **Diff review — Brain cross-referenced against team history:**
>
> The implementation in `src/webhook.py` looks correct. Specifically:
> - `verify_stripe_signature()` is called before any payload access ✅ (ADR-022 compliant)
> - `_STRIPE_WEBHOOK_SECRET` is read lazily from env ✅ (not baked in at import time)
> - Unknown event types return 200 ✅ (prevents Stripe retry loop)
>
> One note: the `requests.post` call to the internal notify service should have `timeout=` set — we've had prior agent findings about missing timeouts on internal HTTP calls.

**[Say to audience:]**
> "That comment about timeouts came from a prior agent verdict stored in Brain. A different Cursor session, two weeks ago, flagged missing timeouts in this repo. Brain remembered. This session learned from it."

---

## Tool 5 — record_security_decision: "I'm accepting a trade-off"

**[Say to audience:]**
> "Sometimes you know about a risk and you're making a conscious call. Watch what happens when you tell Cursor."

**[Type in Cursor:]**

```
The internal notify service doesn't support timeouts yet — 
that's a known limitation. I'm accepting that trade-off for now.
```

**[Cursor responds:]**

> ✅ **Decision recorded in Brain.**
>
> I've recorded: "HTTP timeout not set on internal notify call in `webhook.py` — accepted as known limitation, team to address in sprint 24." 
>
> Future Cursor sessions on this repo will see this decision and **will not re-flag this issue**. If sprint 24 passes without a fix, Brain will surface it again automatically.

**[Say to audience:]**
> "This is what makes the AI act like a team member instead of a linter. It remembers your decisions. It won't nag you about the same thing next week. And if you forget to fix it, it comes back."

---

## Tool 6 — report_agent_trace: "What did Cursor do this session?"

**[Say to audience:]**
> "Here's the last tool — and it's the one engineering managers and compliance teams care about most."

**[Type in Cursor:]**

```
Give me a summary of everything you did this session.
```

**[Cursor responds:]**

> 📊 **Session trace — stored in Brain:**
>
> | Step | Tool | Outcome |
> |------|------|---------|
> | Task start | secure_intent | Loaded org context: 4 incidents, 2 code owners, 3 prior verdicts |
> | Plan review | secure_plan_check | 2 gaps flagged: idempotency key, unknown-event handling |
> | Dependency check | verify_dependencies | lodash@4.17.20 BLOCKED — CVE match |
> | Diff review | secure_diff_review | OK — ADR-022 compliance confirmed |
> | Decision record | record_security_decision | Timeout trade-off recorded for sprint 24 |
>
> Full trace hash: `sha256:b7d21582...` — tamper-evident, auditable.

**[Say to audience:]**
> "Every action Cursor took is in the audit trail. Cryptographic hash, timestamps, which policies were applied, what decisions were made. This is what your compliance team needs when an auditor asks 'what did your AI do when building this feature?'"

---

## Closing — the before/after

**[Say this:]**

> "Let me show you what the same developer would have gotten without Brain."

| Question | Without Brain | With Brain |
|---|---|---|
| "Where do I start?" | Generic Stripe webhook tutorial | "Your team had a replay attack 6 days ago. Here's what they learned." |
| "What's the cache key convention?" | Best practice from the internet | "From your Slack in April: scope by user_id. Here's the ADR." |
| "Can I install lodash?" | "Yes, it's a popular library." | "BLOCKED — known CVE. Here's a safe alternative." |
| "Review my diff" | Generic linting | "This matches the pattern that caused INC-001. Here's why it matters." |
| "I'm accepting this risk" | Forgotten next session | Recorded. Won't re-flag. Surfaces if not fixed. |
| "What did Cursor do?" | No record | Full cryptographic audit trail in Brain. |

> "Brain doesn't make Cursor smarter. It makes Cursor informed. That's a different thing — and it's the thing that actually matters when you're scaling a team and can't put a senior engineer next to every developer."

---

## Pre-demo setup

```bash
# 1. Check all services
docker ps --format "{{.Names}}\t{{.Status}}" | \
  grep -E "backend|mcp-gateway|brain-api|brain-assembler"
# All → (healthy)

# 2. Seed Brain data (idempotent — safe to re-run)
python3 /Users/jimiljoshi/platform/scripts/ingest_demo_data.py \
  --neo4j-uri bolt://localhost:7687 \
  --neo4j-pass "brain-neo4j-please-change" \
  --org-id 1
# → 14 atoms in ~0.7s

# 3. Restore backend env if it was restarted
cd /Users/jimiljoshi/platform
docker compose -f docker-compose.yml -f /tmp/brain-demo-flags.yml up -d backend

# 4. Open demo workspace in Cursor
open /Users/jimiljoshi/work/brain-payment-api
```

---

## Recovery plan

| Problem | What to say | Fix |
|---|---|---|
| secure_intent takes >20s | "Cold start — normally 3-5s. Brain is warm now." | Wait — it caches after first call |
| Brain shows 0 incidents | Pause — "Let me show you something while this loads" | `python3 scripts/ingest_demo_data.py --neo4j-pass "brain-neo4j-please-change"` |
| lodash returns `allow` | Switch to `npm` ecosystem, not `pip` | Re-run with correct ecosystem param |
| verify_dependencies unavailable | Skip Act 3, move to diff review | Say "this tool requires the SCA add-on" |
| Backend unhealthy | | `docker compose -f docker-compose.yml -f /tmp/brain-demo-flags.yml up -d backend celery-worker` |
| Cursor ignores brain_context | | Point to `.cursor/rules/cognitivtrust-brain.mdc` — "the presenter rule that makes Brain visible" |

---

## Appendix — Platform MCP tools and Brain wiring

| Tool | When it fires | What Brain adds |
|---|---|---|
| `secure_intent` | Developer starts any new task | Incidents, code owners, prior verdicts, ADRs from the repo |
| `secure_plan_check` | Developer shares an implementation plan | Cross-references plan against team's past incidents and ADRs |
| `verify_dependencies` | Developer asks about installing a package | SCA block + team ADRs about banned libraries |
| `secure_diff_review` | Developer asks to review their diff | Prior agent verdicts, threat atoms, pattern violations |
| `secure_graph_review` | After data-layer changes | Data relationship context from Brain |
| `record_security_decision` | Developer accepts a trade-off | Writes a decision atom to Brain; suppresses future re-flagging |
| `report_agent_trace` | End of session / on demand | Full cryptographic audit trail stored as governance atoms |

Brain is the data layer behind all of them. Swapping in a new source — Jira tickets, Linear issues, Notion pages, Sentry alerts — automatically enriches every tool above. Zero re-wiring.
