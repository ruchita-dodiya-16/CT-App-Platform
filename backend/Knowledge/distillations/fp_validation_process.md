## False positive validation process

**Purpose:** Define a rigorous process for validating FP decisions. Every FP classification must pass all steps with documented evidence. **Default posture is PRESERVE — dropping a true positive is worse than retaining a weak one.** Skipping steps or relying on intuition leads to wrongly dismissing valid vulnerabilities.

### Step 1 — Reproduce the finding

**Goal:** Confirm exactly what was detected and whether the code actually exists as described.

**Actions:**
- Locate the exact file and line number cited in the finding
- Read the evidence snippet and compare to actual code
- Verify the file/path exists and hasn't changed
- Attempt to trigger the vulnerability as described

**Key questions:**
- Does the code at the cited location actually exist?
- Does the evidence match the real code?
- Can the attack path be initiated?

**Red flags (lean toward TP):**
- Attack is reproducible with real requests
- Attack requires no special access beyond attacker capability
- Impact is directly achievable

**Green flags (may be FP):**
- Code path is unreachable from external input
- Finding depends on prerequisite that cannot be met
- Evidence quotes incorrect or outdated code

### Step 2 — Analyze context

**Goal:** Understand the full context — who calls the code, what guards exist, what the data flow looks like.

**Actions:**
- Trace the call chain to the flagged code
- Identify upstream validations, middleware, decorators
- Determine data origin (user-controlled vs system-generated vs trusted)
- Review authentication and authorization enforcement
- Check framework-level automatic protections

**Key questions:**
- Is the flagged data actually attacker-controlled in this flow?
- Does the framework automatically prevent this attack type?
- Is there auth/authz between attacker and vulnerable code?

### Step 3 — Assess exploitability

**Goal:** Determine if a real-world attacker can extract meaningful value.

**Evaluate these dimensions:**
- **Prerequisites:** What does attacker need first? (None / Auth / Admin / Internal access)
- **Entry point:** Is vulnerable code reachable externally? (Direct / Indirect / Internal / Unreachable)
- **Reliability:** How consistently reproducible? (Always / Sometimes / Rarely / Never)
- **Impact:** What is worst-case outcome? (Critical / Sensitive data / Info disclosure / None)
- **Likelihood:** Real-world exploitation probability? (Known attacks / Documented / Theoretical / Implausible)

**FP disqualifiers — exhaustive list (any one is sufficient IF evidence is cited):**
1. Attack requires exploiting a different unrelated vulnerability first.
2. Finding duplicates an already-documented higher-severity finding at the same location.
3. Flagged code is proven dead code (no callers found after grep across all repos, not exported, not registered as route/handler/job).
4. Vulnerability class does not apply to this architecture because required class preconditions are absent.
5. Framework, platform, or runtime automatically prevents the attack (must name the specific prevention mechanism and where it is enforced — NOT a generic assumption).
6. Evidence is provably incorrect (cited line does not exist or contains unrelated code).

### Step 4 — Design-intent check (NOT a free pass)

**Goal:** Distinguish a vulnerability from intentional product behavior. **Design-intent is NOT a disqualifier by itself — it only blocks FP if ALL criteria below are met.**

**Admin endpoints doing admin work:**
- ❌ NOT automatically FP. "This is an admin endpoint that does admin things" is not evidence.
- Only FP if ALL are true: (a) an authentication check is present AND verified by reading the middleware/decorator code, (b) a role / permission check restricts to admin, (c) the finding is specifically about the *existence* of the admin capability rather than a flaw in it (missing audit log, missing MFA, weak role check ARE still TPs).

**Public-by-design endpoints (health, docs, public listings):**
- ❌ NOT automatically FP. "It's supposed to be public" is not evidence.
- Only FP if ALL are true: (a) the endpoint is documented as public (README, API spec, comment), (b) it exposes ONLY non-sensitive data (no version strings useful for CVE lookup, no internal hostnames, no user PII, no internal IDs), (c) it has rate limiting, (d) it does not allow enumeration (e.g., `/users/public` returning all users is still a TP even if "public").
- A minimal status endpoint returning only `{"status":"ok"}` → FP acceptable.
- An operational status endpoint that returns internal versions, topology, dependency metadata, or build/debug info → TP (information disclosure).
- A public listing endpoint exposing domain records may be design-intent IF documented as public, but remains TP when it leaks internal identifiers, enables bulk enumeration, exposes non-public fields, or lacks abuse controls.

**Seed / migration / fixture files:**
- ❌ NEVER automatically FP. Default credentials in seed files are TPs because (a) seeds often run in staging/prod, (b) defaults are rarely changed, (c) attackers read public repos for default creds.
- Only FP if: the file is proven never executed in any deployed environment AND the credentials do not appear in any environment configuration.

**Test / mock code:**
- Usually FP, but verify: (a) file is under `tests/`, `__tests__/`, `spec/`, `*_test.go`, etc., (b) not imported by production code, (c) not part of the deployment artifact.

### Step 5 — Document the decision

**Goal:** Record the FP decision with enough detail for audit and re-evaluation.

**Required documentation for every FP:**
- Reproduction result (what you tried, what happened)
- Context analysis (data source, auth guards, framework protections — cite specific file:line for each protection claimed)
- Exploitability assessment (which dimensions scored low)
- Which disqualifier(s) apply (numbered, from Step 3)
- Design-intent criteria met (from Step 4, if applicable — list which criteria and evidence for each)
- Justification (2-3 sentences explaining why not exploitable)
- Re-evaluation trigger (what change would make this a TP)

### Recall-first rules (override conflicts)

1. **When uncertain, KEEP the finding** with `needs_manual_review: true`. Do NOT force FP.
2. **Default credentials are high-risk by default** unless non-deployment is proven.
3. **Missing security headers are vulnerabilities only when exposure context makes them exploitable**; internal-only paths may be informational.
4. **Missing data-at-rest encryption for sensitive data is high-risk unless exact compensating control evidence exists.**
5. **Known-advisory dependency versions are high-risk by default**; do not dismiss without evidence.
6. **TOCTOU / race conditions are likely TP unless atomicity is explicitly proven.**
7. **Unauthenticated sensitive read/list/realtime endpoints are likely TP** unless access controls are explicitly proven.
8. **SQLi requires raw/dynamic query proof** — parameterized ORM/query-builder paths alone are not SQLi.

### Validation checklist

Before marking any finding as FP, confirm:
- [ ] File and line exist in current codebase
- [ ] Attempted to reproduce and documented result
- [ ] Identified data source (user-controlled vs system)
- [ ] Checked all upstream auth/authz guards (cited file:line for each)
- [ ] Verified framework-level protections (cited specific mechanism, not generic claim)
- [ ] At least one numbered disqualifier from Step 3 applies OR exploitation is clearly impossible
- [ ] Design-intent criteria (Step 4) all met, if relying on that basis
- [ ] Documented re-evaluation trigger
- [ ] This is NOT a duplicate of a real finding at lower severity
- [ ] This does NOT fall under any recall-first rule above
