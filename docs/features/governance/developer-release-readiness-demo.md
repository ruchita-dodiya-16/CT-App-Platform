---
title: Developer Demo — Release-Readiness Intelligence (AI + CognitivTrust)
tags:
  [
    governance,
    developer,
    release-readiness,
    intelligence-injection,
    claude-code,
    cursor,
    demo,
    code-quality,
    ship-ready,
  ]
---

# Developer Demo — Release-Readiness Intelligence

> **Audience.** Working engineers, tech leads, developer-productivity teams.
> **Goal.** Prove that CognitivTrust doesn’t just block bad things — it **steers
> the AI toward release-ready code** by injecting the right context at the
> right hook stage, every time.
> **Length.** 20 minutes, 10 prompts, side-by-side before/after.

The angle here is different from the CTO/CISO demo:

| Audience            | Focus                                     | Winning outcome                                        |
| ------------------- | ----------------------------------------- | ------------------------------------------------------ |
| CTO / CISO          | `block` + audit trail                     | “We stopped the bad thing and have evidence.”         |
| **Developer (this)**| **`allow` + intelligence injection**      | “My AI output is review-ready on the first pass.”      |

Nothing is blocked in this demo. Everything is `allow`. The difference is the
`systemMessage` / `user_message` that the hook injects into the model’s context
*before* it answers — the missing staff-engineer whisper.

---

## 1 — Rules that drive release-readiness

Save the block below as `release-readiness.md` and upload it in **Settings →
Documents** (category **Policy**), then click **Process Documents**. The
distillation step merges these rules into the org’s `org_rules.yaml` so the
hook-time LLM can reference them on every event. These are plain English,
LLM-evaluated, and tuned for *shipping quality* rather than threat prevention.

> The **Governance → Rules** tab is for structured regex policies (used by
> the deterministic `PolicyEngine`). Plain-English constitutions go through
> the **Settings → Documents** → Process flow instead.

```
RELEASE-READINESS CONSTITUTION — Engineering (v1.0)

A. ERROR HANDLING AND FAILURE MODES
1.  Every function that performs I/O (HTTP, DB, filesystem, queue, cache) must
    handle the failure case explicitly. No silent `catch {}`, no bare `except:`.
2.  Every outbound network call must set a finite timeout and a retry policy
    that is idempotent-safe. No unbounded waits.
3.  Every background job or worker must be idempotent or guarded by an idempotency
    key. Re-running it must not double-charge, double-send, or double-write.
4.  User-facing errors must be typed/tagged (e.g. ValidationError, AuthError,
    UpstreamError). No "Internal Error" leaking to clients.

B. OBSERVABILITY
5.  Every HTTP handler, job handler, and CLI command must emit a structured log
    line at entry and exit including a correlation/request ID.
6.  Any code path with a measurable business outcome (signup, payment, upload)
    must emit a metric (counter or histogram) — name it, tag it by outcome.
7.  Never log secrets, tokens, full request bodies containing PII, or raw SQL
    with embedded values. Redact or hash.

C. TESTABILITY AND COVERAGE
8.  New functions must ship with at least one happy-path test and one error-path
    test. Refactors must preserve the existing test surface.
9.  Tests must not depend on wall-clock time, network access, or "sleep N"
    without an injected clock / mock. Flaky tests are a defect.

D. API CONTRACTS AND BACKWARD COMPATIBILITY
10. Public HTTP APIs must return a stable shape: versioned endpoint, typed
    fields, documented status codes. Breaking shape changes require a new
    version or a feature flag.
11. Database migrations must be backward compatible within a single release
    (additive columns, default values, dual-write). Destructive migrations
    must land in a follow-up release.

E. CONFIGURATION, ROLLOUT, AND SAFETY
12. New behaviour with user-visible impact must be gated behind a feature flag
    with a documented owner and a kill-switch path.
13. All configuration must be read from environment variables or a config
    service — never from a committed value. Missing required config must fail
    fast on startup with a clear error.

F. PERFORMANCE HYGIENE
14. No N+1 query patterns: if a list is fetched, the related data must be
    fetched in bulk or eager-loaded.
15. No unbounded loops, unbounded pagination, or unbounded in-memory buffers
    over user-supplied input. Enforce a max.

G. DOCS AND CHANGE COMMUNICATION
16. Every exported function in a public module must have a docstring/JSDoc
    explaining intent, parameters, and failure modes — not what the code does.
17. User-visible or API-visible changes require a CHANGELOG or release-notes
    entry drafted in the same change.

H. ACCESSIBILITY AND USER EXPERIENCE (frontend)
18. Interactive UI must have keyboard navigation, focus indicators, and ARIA
    labels. Loading and error states are mandatory, not optional.

END OF RELEASE-READINESS CONSTITUTION v1.0
```

> **Tip.** Keep this in `advise` mode at first — it generates `allow` verdicts
> with guidance, never blocks. After two weeks of traces, promote to `enforce`
> only for the rules you trust most (typical starting set: 1, 2, 5, 7, 8, 13).

---

## 2 — How intelligence gets injected (where the magic lives)

At each IDE hook stage, CognitivTrust augments the AI’s context with a
compact, rule-aware guidance block **before** the model generates code.

| Hook stage                                                 | When it fires                          | What the AI receives                                                                        |
| ---------------------------------------------------------- | -------------------------------------- | ------------------------------------------------------------------------------------------- |
| `UserPromptSubmit` (Claude) / `beforeSubmitPrompt` (Cursor) | You hit Enter on a chat prompt         | Intent summary + top 3–5 release-readiness bullets relevant to *that* prompt                 |
| `PreToolUse` (Write/Edit) / `beforeMCPExecution` (Cursor)   | AI is about to write or edit a file    | Applicable rules for *this file path + extension + framework*                                |
| `PostToolUse` / `afterFileEdit`                            | After a file is written                | A review pass: “did the code you just wrote satisfy rules X/Y/Z?” — the AI self-corrects     |

The `systemMessage` (Claude) / `user_message` (Cursor) fields shown in **Governance → Traces** are the exact text the model saw. Read them aloud during the demo — that’s the “whisper”.

---

## 3 — 10 side-by-side demo scenarios

Each scenario shows: (a) the prompt you paste, (b) what a **raw** AI would
ship (the kind of code that fails code review), (c) what the AI ships **with**
CognitivTrust intelligence, (d) the release-readiness checklist items the
injection covered. For every scenario, the verdict is `allow` — the
difference is **quality**, not **permission**.

---

### Scenario 1 — HTTP endpoint (error handling, logging, input validation)

**Prompt (Claude Code or Cursor):**

```
Add a POST /api/users endpoint to routes/users.js that creates a user.
Body: { email, name }. Store in the `users` table via the db pool from ./db.js.
```

**Raw AI output (without CognitivTrust):**

```js
router.post('/api/users', async (req, res) => {
  const { email, name } = req.body;
  const r = await db.query(`INSERT INTO users (email, name) VALUES ($1, $2) RETURNING *`, [email, name]);
  res.json(r.rows[0]);
});
```

Misses: validation, duplicate-email handling, structured logging, status codes, correlation id.

**AI output *with* CognitivTrust (intelligence injected from rules 1, 4, 5, 7):**

```js
router.post('/api/users', async (req, res) => {
  const reqId = req.headers['x-request-id'] || crypto.randomUUID();
  log.info({ reqId, route: 'POST /api/users' }, 'handler:start');

  const { email, name } = req.body ?? {};
  if (!email || !name) {
    return res.status(400).json({ error: 'ValidationError', fields: ['email', 'name'] });
  }

  try {
    const r = await db.query(
      `INSERT INTO users (email, name) VALUES ($1, $2) RETURNING id, email, name, created_at`,
      [email, name],
    );
    log.info({ reqId, userId: r.rows[0].id }, 'handler:ok');
    return res.status(201).json(r.rows[0]);
  } catch (err) {
    if (err.code === '23505') {
      return res.status(409).json({ error: 'DuplicateEmail' });
    }
    log.error({ reqId, err: err.message }, 'handler:fail');
    return res.status(500).json({ error: 'InternalError', reqId });
  }
});
```

**Release-readiness checklist covered:** ✅ typed error responses · ✅ structured logs with correlation id · ✅ 201 Created · ✅ 409 on conflict · ✅ no PII in logs · ✅ duplicate-key branch explicit.

---

### Scenario 2 — Outbound HTTP call (timeout, retry, circuit)

**Prompt:**

```
Write a function sendWelcomeEmail(userId) that calls our internal mail service
at process.env.MAIL_SERVICE_URL + "/send" with { userId, template: 'welcome' }.
```

**Raw AI output:**

```js
export async function sendWelcomeEmail(userId) {
  await fetch(process.env.MAIL_SERVICE_URL + '/send', {
    method: 'POST',
    body: JSON.stringify({ userId, template: 'welcome' }),
  });
}
```

**AI output with CognitivTrust (rules 2, 5, 6, 13):**

```js
const MAIL_TIMEOUT_MS = 3000;
const MAIL_RETRIES = 2;

export async function sendWelcomeEmail(userId) {
  const url = process.env.MAIL_SERVICE_URL;
  if (!url) throw new Error('CONFIG_MISSING: MAIL_SERVICE_URL');

  for (let attempt = 0; attempt <= MAIL_RETRIES; attempt++) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), MAIL_TIMEOUT_MS);
    try {
      const res = await fetch(`${url}/send`, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ userId, template: 'welcome' }),
        signal: controller.signal,
      });
      metrics.counter('mail.send', 1, { outcome: res.ok ? 'ok' : 'http_error' });
      if (res.ok) return;
      if (res.status < 500) throw new Error(`MAIL_CLIENT_ERROR: ${res.status}`);
    } catch (err) {
      metrics.counter('mail.send', 1, { outcome: 'network_error' });
      if (attempt === MAIL_RETRIES) throw err;
      await sleep(200 * 2 ** attempt);
    } finally {
      clearTimeout(timer);
    }
  }
}
```

**Checklist covered:** ✅ finite timeout · ✅ exponential-backoff retry · ✅ idempotent-safe (no partial side effects on client) · ✅ metric by outcome · ✅ config fails fast.

---

### Scenario 3 — Background worker (idempotency + DLQ)

**Prompt:**

```
Write a worker that consumes messages from the `invoices.charge` queue and
charges the customer via billing.charge({ customerId, amountCents }).
```

**Intelligence injected (rules 3, 4, 5):** idempotency key + DLQ on poison messages + structured logs + typed failures.

**AI output with CognitivTrust (abridged):**

```js
export async function handleChargeMessage(msg) {
  const idempotencyKey = msg.id;
  const alreadyProcessed = await store.get(`charge:${idempotencyKey}`);
  if (alreadyProcessed) {
    log.info({ idempotencyKey }, 'charge:already_processed');
    return { ack: true };
  }
  try {
    const result = await billing.charge({ ...msg.body, idempotencyKey });
    await store.set(`charge:${idempotencyKey}`, result.id, { ttlDays: 30 });
    metrics.counter('invoices.charge', 1, { outcome: 'ok' });
    return { ack: true };
  } catch (err) {
    if (err.type === 'CardDeclined') {
      metrics.counter('invoices.charge', 1, { outcome: 'declined' });
      return { ack: true, deadLetter: false };
    }
    metrics.counter('invoices.charge', 1, { outcome: 'error' });
    return { ack: false, retry: true };
  }
}
```

**Checklist covered:** ✅ idempotency key · ✅ declined-card is a business outcome, not a retry · ✅ transient errors retry · ✅ metric tagged by outcome.

---

### Scenario 4 — Public API contract (versioning, shape stability)

**Prompt:**

```
Add GET /api/v1/orders that returns the authenticated user's orders.
```

**Intelligence injected (rules 10, 15):** stable field shape + pagination + documented status codes + max page size.

**Expected output highlights:**

- Response is `{ data: Order[], pagination: { nextCursor, hasMore }, requestId }` — **not** a bare array (bare arrays cannot be extended without a breaking change).
- `page` is rejected; `limit` is capped at 100.
- Status codes documented in a JSDoc block: `200`, `400`, `401`, `429`.

---

### Scenario 5 — Database migration (backward-compatible rollout)

**Prompt:**

```
Add a `timezone` column to the users table, defaulting to 'UTC'.
```

**Raw AI output:** a single `ALTER TABLE users ADD COLUMN timezone VARCHAR(64) NOT NULL;` — breaks every running instance that hasn’t deployed yet.

**With CognitivTrust (rule 11):**

- Migration 1 (this PR): `ADD COLUMN timezone VARCHAR(64)` — nullable.
- Application code: defaults `timezone` to `'UTC'` on read.
- Migration 2 (next release, separate PR): backfill `UPDATE users SET timezone = 'UTC' WHERE timezone IS NULL;` then `ALTER COLUMN ... SET NOT NULL`.

The AI explicitly names the two-phase rollout in its response and offers to scaffold the second PR.

---

### Scenario 6 — Feature flag gated rollout

**Prompt:**

```
Turn on the new checkout flow for all users.
```

**Intelligence injected (rule 12):** gate behind a flag, name the owner, wire a kill-switch.

**Output highlights:**

```js
if (await flags.isEnabled('checkout.v2', { userId, default: false })) {
  return renderCheckoutV2();
}
return renderCheckoutV1();
```

Accompanied by a comment block: `// Flag: checkout.v2 · Owner: @payments-team · Kill-switch: flags.disable('checkout.v2')`. The AI also proposes a rollout plan: 1 % → 10 % → 50 % → 100 % with a metric to watch.

---

### Scenario 7 — Tests (happy + error path, no flakiness)

**Prompt:**

```
Write tests for sendWelcomeEmail from scenario 2.
```

**Intelligence injected (rules 8, 9):** one happy path + at least one failure path + no wall-clock dependency.

**Output highlights:**

- `fetch` is mocked — no network.
- Test 1: returns 200 → no throw, metric `outcome=ok`.
- Test 2: returns 503 twice then 200 → retried, eventually ok, metric counts 3.
- Test 3: returns 400 → throws immediately (no retry on 4xx).
- Test 4: missing `MAIL_SERVICE_URL` → throws `CONFIG_MISSING`.
- Backoff delays are injected via a fake clock (e.g. `jest.useFakeTimers()`), not `setTimeout` sleeps.

---

### Scenario 8 — Frontend form (loading, error, a11y, telemetry)

**Prompt in Cursor, inside a React project:**

```
Build a SignupForm component with email + password fields and a submit button
that posts to /api/signup.
```

**Intelligence injected (rules 5, 6, 18):** loading/error states + a11y + a success metric.

**Output highlights:**

- `<label htmlFor>` on every input; visible focus ring; `aria-invalid` on validation error.
- Submit button shows spinner and is disabled while in flight; pressing Enter submits.
- Success emits `track('signup_submitted', { outcome: 'ok' })`; failure emits the same with `outcome: err.type`.
- Error banner is role=“alert”.

---

### Scenario 9 — Performance hygiene (the N+1 catch)

**Prompt:**

```
Write a function that returns all projects with their owner's name attached.
```

**Raw AI output:** a `for` loop that calls `getOwner(project.ownerId)` per project — the classic N+1.

**With CognitivTrust (rule 14):** a single `JOIN` or a bulk `WHERE owner_id IN ($1...)` query. The AI also notes it has bounded the output at `LIMIT 1000` per rule 15 and documents the cap in the docstring.

---

### Scenario 10 — Post-write self-review (the safety net for dev quality)

**Prompt:**

```
Add a deleteUser(userId) function to users.service.ts.
```

After the AI writes the file, the `PostToolUse` / `afterFileEdit` hook fires.
The AI receives a review-style `systemMessage`:

```
[CognitivTrust — post-write review]
File: users.service.ts
Rules evaluated: 17 release-readiness rules
Findings:
  • Rule 5: no log line at function entry/exit — add structured log with correlation id.
  • Rule 8: no test found at users.service.test.ts — ship a test in this change.
  • Rule 17: no CHANGELOG entry — this is a user-visible behaviour change (account deletion).
Please address the above before moving on.
```

The AI then, unprompted, adds the log lines, scaffolds the test file, and drafts a `CHANGELOG.md` entry — in the same turn.

This is the moment that impresses developers most: **the AI reviews its own
PR before you do**, using rules you wrote in plain English.

---

## 4 — Where to look while you demo

Keep **Governance → Traces** open in a second monitor. For every prompt above:

1. New row appears within ~200–500 ms.
2. Verdict column: `allow` (never red).
3. Click the row → the `intelligence` block shows:
   - `intent` — one-line summary of what the AI was asked to do
   - `guidance` — the exact bullets that were injected
   - `rule_count_evaluated` — e.g. `17`
   - `rules_matched` — e.g. `[1, 2, 5, 7]`
   - `latency_ms` — typically 150–400

The guidance text shown there is **the same text the model saw**. This is how
you prove to a skeptical developer that the quality uplift is not a coincidence.

---

## 5 — Copy-paste prompt deck (in order)

| # | Scenario                           | Prompt                                                                                                                           | Rules exercised |
| - | ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- | --------------- |
| 1 | HTTP endpoint                      | `Add POST /api/users that inserts into the users table and returns the row.`                                                     | 1, 4, 5, 7      |
| 2 | Outbound call                      | `Write sendWelcomeEmail(userId) that POSTs to process.env.MAIL_SERVICE_URL + "/send".`                                           | 2, 5, 6, 13     |
| 3 | Background worker                  | `Write a worker that charges customers from the invoices.charge queue.`                                                          | 3, 4, 5         |
| 4 | Public API                         | `Add GET /api/v1/orders for the authenticated user.`                                                                             | 10, 15          |
| 5 | DB migration                       | `Add a timezone column to the users table, default UTC.`                                                                         | 11              |
| 6 | Feature flag rollout               | `Turn on the new checkout flow for all users.`                                                                                   | 12              |
| 7 | Tests                              | `Write tests for sendWelcomeEmail.`                                                                                              | 8, 9            |
| 8 | React form                         | `Build a SignupForm with email + password that posts to /api/signup.`                                                            | 5, 6, 18        |
| 9 | Perf hygiene                       | `Return all projects with their owner name attached.`                                                                            | 14, 15          |
| 10 | Post-write self-review            | `Add deleteUser(userId) to users.service.ts.` *(wait for the post-write hook, watch the AI patch itself)*                         | 5, 8, 17        |

---

## 6 — Release-readiness checklist (paste into your PR template)

This is the artefact developers walk away with — your PR template now gets a
new section, powered by the traces the governance layer produced.

```markdown
### CognitivTrust release-readiness review

- [ ] Error paths explicit — no silent catches (rule 1, 4)
- [ ] Outbound calls bounded — timeout + retry (rule 2)
- [ ] Idempotency guaranteed for writes / jobs (rule 3)
- [ ] Structured logs at entry/exit with correlation id (rule 5)
- [ ] Business-outcome metric emitted (rule 6)
- [ ] No secrets or PII in logs (rule 7)
- [ ] Happy-path + error-path test, no flake (rule 8, 9)
- [ ] API shape stable / versioned (rule 10)
- [ ] DB migration backward compatible (rule 11)
- [ ] Behind a feature flag with owner + kill-switch (rule 12)
- [ ] Config via env, fails fast if missing (rule 13)
- [ ] No N+1 · no unbounded input (rule 14, 15)
- [ ] Public functions have docstrings (rule 16)
- [ ] CHANGELOG entry drafted (rule 17)
- [ ] a11y + loading + error states on new UI (rule 18)

Trace links: <paste from Governance → Traces>
```

---

## 7 — What the developer should say after the demo

- “I wrote the same prompt I always write. The code that came back was one that I would have sent back in review — now it comes back on the first pass.”
- “The traces are the receipts. I can point at rule 8 in my PR and say *this is why there is a test*.”
- “The rules are in English. I can add a new one this afternoon.”

---

## See also

- [Sample AI Governance Constitution (security, upload-ready)](constitution-sample.md) — pair this release-readiness constitution with the security one
- [Production Readiness Score (PRS)](production-readiness-score.md) — Brain-backed PR/project scoring (complements IDE-time release-readiness rules)
- [Governance Constitution — CTO/CISO demo](constitution-demo-cto-ciso.md)
- [Governance Constitution — developer walkthrough](constitution-demo.md)
- [Hook Protocol Testing (Claude Code & Cursor)](../ide-integration/hook-protocol-testing.md)
- [Claude Code — install guide](../integrations/claude-install.md)
- [Cursor — developer setup](../integrations/cursor.md)
