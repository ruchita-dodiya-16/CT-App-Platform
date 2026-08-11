## **Overview**

A False Positive (FP) is a security finding reported by an automated tool or scanner that does not represent an actual exploitable vulnerability in the context of the target application. Misclassifying true vulnerabilities as FPs is dangerous; misclassifying FPs as real findings wastes engineering time and creates alert fatigue.

This playbook defines a repeatable 4-step process for validating every FP decision with documented evidence, so findings can be defended in audits, re-evaluated if the codebase changes, and used to tune future scans.

The 4-Step FP Validation Process

```

┌───────────────────────────────────────────────────────┐
│  STEP 1        STEP 2          STEP 3            STEP 4         │
│  Reproduce  →  Analyze     →   Assess        →   Document     │
│  Finding       Context         Exploitability    Decision       │
└───────────────────────────────────────────────────────┘
```

##

## **Step 1 — Reproduce the Finding**

Goal: Confirm exactly what the scanner detected, where it is in the code, and what the stated attack vector is.

| Action | Detail |
| :---- | :---- |
| Locate finding	 | Open the exact file \+ line number cited in the report |
| Read raw evidence	 | Read the scanner's quoted code snippet and attack path |
| Verify file exists	 | Confirm the file/path hasn't changed since the scan |
| Reproduce manually	 | Attempt to trigger the vulnerability exactly as described — use curl, a browser, or a proof-of-concept script |

**Key Questions:**

* Does the code at the cited location actually exist?
* Does the scanner's evidence quote match the real code?
* Can the described attack path be initiated from an external attacker's perspective?

**Red Flags (lean toward True Positive):**

* You can reproduce the attack with real HTTP requests
* The attack requires no special access beyond what an attacker would have
* Impact is directly achievable from the exploit path

**Green Flags (may be FP):**

* The code path is unreachable from any external input
* The finding depends on a prerequisite condition that cannot be met
* The scanner quoted incorrect or outdated code

## **Step 2 — Analyze Context**

Goal: Understand the full context of the flagged code — who calls it, what guards exist, and what the data flow looks like.

| Action | Detail |
| :---- | :---- |
| Trace the call chain	 | Who calls this function? What inputs does it accept? |
| Check existing controls	 | Are there upstream validations, middleware, or decorators that mitigate the risk? |
| Understand data origin	 | Is the flagged data user-controlled, or is it system-generated / trusted-source data? |
| Review authentication layer	 | Is there auth/authz enforcement before the flagged code is reached? |
| Check framework behaviour	 | Does the framework, library, or runtime provide built-in protection? |

Context Analysis Template:

```

Finding:       [Finding name]
Flagged code:  [file:line]
Data source:   [ ] User-controlled  [ ] System-generated  [ ] Trusted internal
Auth required: [ ] Yes  [ ] No
Guards found:  [List any middleware, decorators, or validations found upstream]
Framework:     [Note any automatic framework-level protections]
```

Key Questions:

* Is the flagged data actually attacker-controlled in this flow?
* Does the framework automatically sanitize/escape this data type?
* Is there an authentication or authorization check between the attacker and this code?

## **Step 3 — Assess Exploitability**

Goal: Apply a structured exploitability model to determine if a real-world attacker can extract meaningful value from this finding.

Use the **PERIL Score** (internal lightweight model):

| Dimension | Question | Score |
| :---- | :---- | :---- |
| P — Prerequisites	 | What does the attacker need first? (None=3, Auth=2, Admin=1, Internal=0) | 0–3 |
| E — Entry Point	 | Is the vulnerable code reachable from the internet? (Direct=3, Indirect=2, Internal=1, Unreachable=0) | 0–3 |
| R — Reliability	 | How consistently is the exploit reproducible? (Always=3, Mostly=2, Sometimes=1, Rarely=0)	 | 0–3 |
| I — Impact	 | What is the worst-case outcome? (Critical data/auth=3, Sensitive data=2, Info disclosure=1, No harm=0)	 | 0–3 |
| L — Likelihood	 | How likely is this to be exploited in the real world? (Known TTP=3, Documented attack=2, Theoretical=1, Implausible=0)	 | 0–3 |

Total PERIL Score → Classification:

| Score | Classification | Action |
| :---- | :---- | :---- |
| 11–15 | True Positive — Exploit is real and impactful	 | Must fix |
| 7–10 | True Positive — Real but limited by prerequisites or impact	 | Should fix |
| 4–6	 | Borderline — Perform deeper investigation; apply additional mitigating factors	 | Context-dependent |
| 0–3	 | False Positive — Exploit is implausible or has no real-world impact	 | Document as FP |

Additional FP Disqualifiers (any one is sufficient):

* \[ \] The attack requires exploiting a different unrelated vulnerability first (chained-only)
* \[ \] The finding duplicates an already-documented finding with higher severity
* \[ \] The flagged code is dead code (no callers, never executed in production)
* \[ \] The vulnerability class does not apply due to authentication mechanism (e.g., CSRF \+ Bearer auth)
* \[ \] The framework/language automatically prevents the stated attack (e.g., ORM prevents SQLi)

## **Step 4 — Document the Decision**

**Goal:** Record the FP decision with enough detail that it can be audited, challenged, or reversed if the codebase changes.

Every FP must have a written record with all of the following:

```

 FP Record: [Finding Title]
Tool Finding ID: [Scanner ID or finding number]
Date Reviewed: YYYY-MM-DD
Reviewer: [Name/Role]
File(s): [file:line]

Step 1 — Reproduction Result
[Describe what you found at the cited location. State explicitly:
"Attempted to reproduce by [method]. Result: [could not / why not]."]

Step 2 — Context Analysis
- Data source: [user-controlled / system / trusted]
- Auth guard: [present / absent / partial]
- Upstream controls: [list any]
- Framework protection: [if applicable]

Step 3 — PERIL Score
| P | E | R | I | L | Total |
|---|---|---|---|---|-------|
| x | x | x | x | x | xx    |

Additional disqualifiers applied: [list which, if any]

Step 4 — Decision
Classification: FALSE POSITIVE
Justification: [1–3 sentences stating why this is not exploitable in context]
Re-evaluation trigger: [Condition that would make this a TP again, e.g.,
"If token storage changes from Authorization header to cookies, reassess CSRF finding."]
Suppressed in future scans: [ ] Yes  [ ] No
```

## **Examples**

## **FP Example 1: Password Hash Exposure in Database**

File(s): backend/auth.py:16–21, backend/models.py:38

**Step 1 — Reproduction Result**
The scanner flagged password hashes being stored in the database (models.py:38 hashed\_password \= Column(String)). Attempted to reproduce harm:

* Opened auth.py — confirms CryptContext(schemes=\["bcrypt"\], deprecated="auto")
* bcrypt hashes are one-way; they cannot be reversed to plaintext
* The only exploitation path is offline brute force after database compromise — which is already captured under Finding \#4 (Default Credentials) and Finding \#9 (No DB Encryption)
* No independent attack path exists from this finding alone

**Step 2 — Context Analysis**

| Dimension | Assesment |
| :---- | :---- |
| Data Source | System-generated (bcrypt output, not user-controlled) |
| Auth guard	 | N/A — storage decision made server-side only |
| Upstream controls	 | bcrypt with passlib — industry-standard algorithm |
| Framework protection	 | passlib automatically applies salt \+ work factor |

Key observation: Storing bcrypt hashes in a database is the \*correct and expected\* implementation. The alternative (storing plaintext or reversible encryption) would itself be a critical vulnerability. The scanner treated the \*presence\* of hashed passwords in a database as a vulnerability, which it is not.

**Step 3 — PERIL Score**
P \- 0 (requires DB access first)
E \- 0 (database is internal only)
R \- 1 (brute force works sometimes)
I \- 1 (only with weak passwords)
L \- 1 (theoretical)
Total \- 3

## **Step 4 — Decision**

Classification ❌ FALSE POSITIVE
Justification: Storing bcrypt hashes in a database column is correct, expected cryptographic practice. bcrypt is purpose-built for this use case (one-way, salted, work-factor adjustable). The scan confuses the existence of hashed credentials with a vulnerability. The actual risk (weak passwords crackable after DB breach) is already captured by Findings \#4 and \#9 at higher severity — this finding adds no independent attack surface.

Re-evaluation trigger: Would become a partial TP if algorithm is downgraded from bcrypt to MD5/SHA1, or if bcrypt cost factor drops below 10\.

Suppressed in future scans: Yes — suppress rule: finding.title contains "password hash" AND algorithm \== "bcrypt"

## **FP Example 2: Admin Dashboard Statistics Accessible to Any Admin (scanner report finding \#20)**

File(s): backend/routes/admin\_routes.py:14–43

**Step 1 — Reproduction Result**
The scanner flagged GET /api/admin/stats as providing "operational intelligence." Attempted to access without auth:

```

curl http://localhost:8000/api/admin/stats
# → HTTP 401 Unauthorized

Accessed with a doctor token:
curl -H "Authorization: Bearer <doctor_token>" http://localhost:8000/api/admin/stats
# → HTTP 403 Forbidden

Accessed with an admin token:
curl -H "Authorization: Bearer <admin_token>" http://localhost:8000/api/admin/stats
# → HTTP 200 OK — returns operational stats
```

Endpoint correctly enforces admin-only access. The scanner's finding is that stats are accessible to "any admin" — which is the intended behavior.

**Step 2 — Context Analysis**

| Dimension | Assessment |
| :---- | :---- |
| Data source	 | Database queries, system-generated |
| Auth guard	 | require\_role("admin") — correctly applied on line 17 |
| Data returned	 | Aggregate counts (total patients, wait times, no-shows) — no PII |
| Attacker prerequisite	 | Full admin account compromise required first |

**Key observation:** The scanner's threat model assumes admin access has already been compromised. At that point, the attacker has access to GET /admin/users (all PII), POST /admin/doctors (privilege manipulation), appointment data, etc. Statistics about daily patient counts are the least sensitive data an attacker can access once holding admin credentials. Restricting stats to "specific admin sub-roles" would require adding a second admin tier — significant complexity for near-zero security gain.

**Step 3 — PERIL Score**
P \- 0 (requires admin account)
E \- 1 (indirect — needs admin token)
R \- 3 (reliable if admin access held)
I \- 0 (aggregate counts, no PII, no auth impact)
L \- 1 (theoretical timing attack)
Total \- 5

Additional disqualifiers applied:

* ✅ Impact is zero without a prior full admin compromise — at which point far more severe access is available
* ✅ Intended behavior — admin dashboards returning operational stats is the design intent

**Step 4 — Decision**
Classification: ❌ FALSE POSITIVE
Justification: The /api/admin/stats endpoint is correctly restricted to the admin role. An admin, by definition, has operational oversight responsibility — access to aggregate patient stats is both expected and appropriate. The claimed attack (timing system attacks using peak-hour data) requires admin account compromise first, at which point the attacker already has unrestricted read access to the full user database, all appointments, and all medical notes — all orders of magnitude more impactful. This finding represents a design preference, not a security vulnerability.

Re-evaluation trigger: Would become a TP if stats endpoint is opened to non-admin roles, or if it begins returning individual patient PII rather than aggregate counts.

Suppressed in future scans: Yes — suppress rule: finding.title contains "admin" AND endpoint.auth \== "admin\_required" AND data\_type \== "aggregate\_stats"

## **FP Example 3: Missing CSRF Protection on State-Changing Operations (scanner report finding \#22)**

File(s): backend/main.py:15–21, backend/routes/auth\_routes.py

**Step 1 — Reproduction Result**
Attempted to perform a CSRF attack against POST /api/appointments/{id}/cancel:

```

<!-- Attacker's page: evil.com -->
<form method="POST" action="https://api.example.com/api/appointments/1/cancel">
  <input type="submit" value="Click me">
</form>
```

Result: The server returns HTTP 422 Unprocessable Entity (FastAPI can't find the Authorization header) — the request fails. The browser does not attach the Authorization: Bearer \<token\> header automatically in cross-origin form posts.

Attempted via fetch() with credentials:

```

fetch('https://api.example.com/api/appointments/1/cancel', {
  method: 'POST',
  credentials: 'include'  // sends cookies, not Authorization headers
})
// → HTTP 401 — no Authorization header present
```

The attack cannot succeed. The CSRF attack mechanism requires auto-attached credentials (cookies or Basic auth). This app uses Authorization: Bearer header, which browsers never send automatically.

**Step 2 — Context Analysis**

| Dimension | Assessment |
| :---- | :---- |
| Auth mechanism	 | OAuth2PasswordBearer — reads Authorization: Bearer header |
| Header auto-attachment	 | | Header auto-attachment | Browsers NEVER automatically add custom headers cross-origin | |
| Token storage	 | localStorage — inaccessible cross-origin (same-origin policy) |
| Cookie usage	 | None — no Set-Cookie headers in any API response |
| Framework protection	 | FastAPI's OAuth2PasswordBearer inherently CSRF-safe for this reason |

**Key observation**: CSRF is a class of attack that exploits automatic credential attachment by browsers. The mechanisms are: cookies (auto-sent), HTTP Basic Auth (auto-sent), and Windows NTLM (auto-sent). Authorization: Bearer tokens stored in localStorage are neither automatically sent nor cross-origin accessible. The attack vector described in the finding simply does not apply to this authentication architecture.

**Step 3 — PERIL Score**
P \- 2 (needs victim to be logged in)
E \- 0 (cannot deliver credentials cross-origin with Bearer auth)
R \- 0 (cannot be reproduced — browsers block it)
I \- 0 (zero impact — request rejected)
L \- 0 (implausible given auth mechanism)
Total \- 2

Additional disqualifiers applied:

* ✅ Vulnerability class does not apply — CSRF requires auto-attached credentials; Bearer header auth is inherently immune
* ✅ Self-acknowledged in scanner report — The report notes this is low risk due to the token storage mechanism

**Step 4 — Decision**
Classification: ❌ FALSE POSITIVE
Justification: CSRF attacks require that the browser automatically attaches credentials to cross-origin requests. This application uses token-based authentication via Authorization: Bearer HTTP headers retrieved from localStorage. Browsers never automatically attach custom headers cross-origin, and localStorage is inaccessible from other origins via the same-origin policy. The CSRF attack path is technically impossible with the current authentication architecture. The scanner report itself notes the low risk, making this a self-acknowledged FP within the scanner output.

Re-evaluation trigger: Must reassess immediately if authentication is ever changed from Authorization: Bearer header storage to cookie-based storage (Set-Cookie: HttpOnly). In that case, this becomes a genuinely high-severity vulnerability requiring CSRF token implementation.

Suppressed in future scans: Conditional — suppress only when auth.type \== "bearer\_header". Re-enable if auth.type \== "cookie".

**FP Validation Checklist**

```

[ ] I confirmed the file and line number exist in the current codebase
[ ] I attempted to reproduce the attack and documented the result
[ ] I identified the data source (user-controlled vs. system-generated)
[ ] I checked for all upstream auth/authz guards
[ ] I verified framework-level protections for this vulnerability class
[ ] I calculated the PERIL score
[ ] I applied at least one named disqualifier OR PERIL score ≤ 3
[ ] I documented the re-evaluation trigger
[ ] I logged the FP record with date, reviewer, and file references
[ ] I confirmed this is NOT a duplicate of a real finding at lower severity
```
