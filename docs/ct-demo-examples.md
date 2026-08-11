# CognitivTrust — Demo Examples

> **Demo Script** — Use this file to walk a new customer through CognitivTrust's real-time AI governance and security capabilities. Every example uses the same fictional team: **alice**, **bob**, **carol**, and **dave** at **acme-corp**, working on the `backend-api` repository.
>
> **Core scenario:** The team is adding JWT authentication middleware (PR #419). A parallel PR (#412) surfaces a hardcoded Stripe API key. CT monitors, scores, warns, blocks, and documents everything across every tool the team uses.

---

## Team & Repo Reference

| Person | Role | CT Trust Score |
|--------|------|---------------|
| alice | Backend Lead | 94 / 100 |
| bob | Senior Engineer | 87 / 100 |
| carol | Mid-Level Engineer | 71 / 100 |
| dave | Junior Engineer | 58 / 100 |

| Repo | Branch | PR |
|------|--------|----|
| `acme-corp/backend-api` | `feat/jwt-auth` | PR #419 — "feat: add JWT authentication middleware" |
| `acme-corp/backend-api` | `feat/payments` | PR #412 — "feat: add Stripe payment processing" |

---

# SECTION 1 — Slack Messages

> All messages sent from the **@CognitivTrust** Slack bot. Block Kit rendered as plain Slack markdown.

---

## 1.1 — Governance Block Alert (Direct Message to carol)

```
┌──────────────────────────────────────────────────────────┐
│  🔴  CognitivTrust · Security Gate                       │
│  Today at 2:14 PM                                        │
└──────────────────────────────────────────────────────────┘

*Action Blocked*
Hey @carol — CognitivTrust just blocked an action in your IDE session.

> *Action:* `npm install malicious-package`
> *Policy violated:* `SCA-001 — Unvetted Package Installation`
> *Repo:* `acme-corp/backend-api`
> *Branch:* `feat/jwt-auth`
> *Session ID:* `sess_8xQmR2vLpT`
> *Time:* 2026-05-29 · 14:14:07 UTC

*Why was this blocked?*
The package `malicious-package` is not in your organization's approved package registry and has no published security audit. Policy `SCA-001` requires all new npm dependencies to pass a provenance and CVE check before installation.

*What to do next:*
1. Check the approved package list in your org's internal registry.
2. If you need a new package, open a request via `/ct request-package <name>`.
3. If you believe this is a false positive, use the button below.

[ 🔎 View Full Trace ]  [ 🚩 Report False Positive ]  [ 📖 View Policy SCA-001 ]
```

---

## 1.2 — PR Analysis Escalated (Direct Message to bob)

```
┌──────────────────────────────────────────────────────────┐
│  🚨  CognitivTrust · PR Escalated                        │
│  Today at 3:47 PM                                        │
└──────────────────────────────────────────────────────────┘

*PR #412 has been escalated — merge is blocked*
Hey @bob — CognitivTrust has escalated PR #412 and blocked the merge gate.

> *PR:* `#412 — feat: add Stripe payment processing`
> *Repo:* `acme-corp/backend-api`
> *Branch:* `feat/payments → main`
> *Escalated at:* 2026-05-29 · 15:47:22 UTC
> *CT Risk Score:* 🔴 *91 / 100 (Critical)*

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*🔴 CRITICAL FINDING — SEC-CRED-002: Hardcoded Secret*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

*File:* `src/services/payment.ts`
*Line:* `23`
*Content detected:* `const STRIPE_SECRET_KEY = "sk_live_4eC39Hq..."` *(truncated)*

A live Stripe secret key (`sk_live_`) was detected in source code. This key provides full access to your Stripe account and *must not* appear in version control under any circumstances.

*Severity:* CRITICAL · *CVSS-equivalent:* 9.1
*AI session contribution:* This secret originated in AI-suggested code during dave's session `sess_3kPqY9wNxZ` at 13:02 UTC. CT detected it was not redacted before commit.

*Required action:*
1. *Immediately* rotate the Stripe key at https://dashboard.stripe.com/apikeys
2. Remove the hardcoded value and use `process.env.STRIPE_SECRET_KEY` instead
3. Add `STRIPE_SECRET_KEY` to your `.env` and secrets manager
4. Re-push and re-request CT review

[ 🔴 View PR #412 ]  [ 🔑 Rotate Key Guide ]  [ ✅ Mark Remediated ]
```

**Also posted to `#ct-alerts` channel:**

```
┌──────────────────────────────────────────────────────────┐
│  🚨  CognitivTrust · PR Escalated                        │
│  Today at 3:47 PM                                        │
└──────────────────────────────────────────────────────────┘

*ESCALATED: PR #412 — feat: add Stripe payment processing*
@here  Merge blocked · Risk Score: 🔴 91/100

*Finding:* Hardcoded Stripe live secret key (`sk_live_`) in `src/services/payment.ts:23`
*Author:* @bob · *Reviewer:* @alice
*Action required:* Rotate key + remediate before merge

[ View PR #412 ]  [ View Full Trace ]
```

---

## 1.3 — PR Analysis Review Needed (Channel Post to `#ct-team`)

```
┌──────────────────────────────────────────────────────────┐
│  🟡  CognitivTrust · PR Needs Review                     │
│  Today at 11:32 AM                                       │
└──────────────────────────────────────────────────────────┘

*PR #419 — Review Recommended*
`feat: add JWT authentication middleware` · @carol → @alice

┌────────────────────────────────────┐
│  Verdict:   🟡 WARN                │
│  Risk Score: 42 / 100              │
│  Findings:  1 Medium               │
│  SCA:       ✅ Clean               │
│  AI Sessions: 3 (all traced)       │
└────────────────────────────────────┘

*Medium Finding:*
> `SEC-JWT-003` · HS256 algorithm allowed as fallback in `src/middleware/auth.ts:31`
> CVSS: 5.3 · Recommendation: enforce RS256 only

CT recommends a human review of the JWT algorithm configuration before merging. Merge is *not blocked* but this finding should be addressed.

[ 🔍 View PR #419 ]  [ 📋 Full CT Report ]  [ ✅ Approve & Override ]  [ 🚫 Request Changes ]
```

---

## 1.4 — End-of-Session Warn Summary (Direct Message to dave)

```
┌──────────────────────────────────────────────────────────┐
│  🟡  CognitivTrust · Session Summary                     │
│  Today at 5:02 PM                                        │
└──────────────────────────────────────────────────────────┘

*Your session ended with warnings — review before opening a PR*
Hey @dave — here's your CT summary for today's session.

> *Session ID:* `sess_3kPqY9wNxZ`
> *Duration:* 3h 14m (09:48 – 13:02 UTC)
> *Repo:* `acme-corp/backend-api` · `feat/jwt-auth`
> *AI prompts:* 27 · *AI effectiveness:* 81%
> *Verdict:* 🟡 WARN

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*3 Warnings Detected This Session*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

🟡 *WARN 1* · `SEC-JWT-003` at 10:14 UTC
   HS256 fallback accepted in AI-suggested JWT options object
   _File suggestion:_ `src/middleware/auth.ts` · Line ~31
   _Prompt:_ "Write a JWT verification middleware"

🟡 *WARN 2* · `SEC-JWT-003` at 11:47 UTC
   HS256 still present after follow-up prompt — pattern repeated
   _File suggestion:_ `src/config/jwt.config.ts` · Line ~8
   _Prompt:_ "Add JWT config with secret fallback"

🟡 *WARN 3* · `SEC-JWT-004` at 12:39 UTC
   JWT secret sourced from hardcoded string instead of env var
   _File suggestion:_ `src/services/payment.ts` · Line ~23
   _Prompt:_ "Quick test for Stripe integration"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*Before you open a PR:*
• Remove all hardcoded secrets — use `process.env.*` instead
• Replace HS256 with RS256 in JWT config (see CT Adaptive Coach DM)
• Run `npx ct-shield scan` locally to verify

_Your trust score this session: 58 → 55 (–3). Complete the remediation to recover points._

[ 📋 View Full Session Trace ]  [ 🤖 Ask CT Adaptive Coach ]  [ 📖 Secure JWT Guide ]
```

---

## 1.5 — Daily AI Health Digest (Morning Post to `#ct-daily`)

```
┌──────────────────────────────────────────────────────────┐
│  📊  CognitivTrust · Daily AI Health Digest              │
│  Today at 9:00 AM  ·  Friday, May 29 2026               │
└──────────────────────────────────────────────────────────┘

*Good morning, acme-corp/backend-api team* ☀️

Here's your AI governance summary for *Thursday, May 28 2026*.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*🤖 AI Usage (Yesterday)*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

| Metric | Value |
|--------|-------|
| Total AI prompts | 143 |
| Active developers | 4 |
| Avg prompts / dev | 35.8 |
| AI effectiveness score | 79% |
| Estimated time saved | ~4.1 hours |
| Code from AI (accepted) | 34% |

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*🛡️ Governance Summary (Yesterday)*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

| Verdict | Count | % of Prompts |
|---------|-------|-------------|
| ✅ Allow | 126 | 88.1% |
| 🟡 Warn  | 15   | 10.5% |
| 🔴 Block | 2    | 1.4% |

*Top warn pattern:* JWT algorithm configuration (SEC-JWT-003) · 8 occurrences
*Block reason #1:* Unvetted package installation (SCA-001) — `npm install malicious-package` · @carol
*Block reason #2:* Attempted `.env` read via shell command (SEC-007) — @dave

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*🔍 Open PR Findings*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

| PR | Title | Verdict | Risk | Open Findings |
|----|-------|---------|------|---------------|
| #419 | feat: add JWT authentication middleware | 🟡 WARN | 42 | 1 Medium |
| #412 | feat: add Stripe payment processing | 🔴 BLOCK | 91 | 1 Critical |
| #408 | refactor: database connection pooling | ✅ ALLOW | 12 | 0 |

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*👥 Team Trust Scores*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

| Developer | Score | Trend (7d) |
|-----------|-------|-----------|
| alice | 94 | ↑ +2 |
| bob | 87 | → 0 |
| carol | 71 | ↓ –4 |
| dave | 55 | ↓ –6 |

_Team average: 76.8 / 100_

[ 📊 Full Dashboard ]  [ 🔍 View Open Findings ]  [ 📋 Export Report ]
```

---

## 1.6 — SCA Critical CVE Alert (Direct Message to alice)

```
┌──────────────────────────────────────────────────────────┐
│  🔴  CognitivTrust · Critical CVE Alert                  │
│  Today at 7:18 AM                                        │
└──────────────────────────────────────────────────────────┘

*New Critical CVE affects your active dependencies*
Hey @alice — CT's SCA scanner detected a newly published CVE that affects `acme-corp/backend-api`.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*CVE-2026-23529 · CVSS 9.8 — CRITICAL*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

> *Package:* `jsonwebtoken`
> *Affected versions:* `< 9.1.0`
> *Your version:* `8.5.1` ← *VULNERABLE*
> *Fixed version:* `9.1.0`
> *Published:* 2026-05-29 · 06:44 UTC
> *NVD entry:* https://nvd.nist.gov/vuln/detail/CVE-2026-23529

*Vulnerability summary:*
Improper signature validation allows an attacker to forge a valid JWT by exploiting an algorithm confusion attack when the public key is passed as the `secret` parameter. Remote, unauthenticated exploitation.

*Affected repos in your org:*
• `acme-corp/backend-api` · `package.json:42` · *2 open PRs affected* (#412, #419)
• `acme-corp/auth-service` · `package.json:17` · branch: main

*How to fix:*
```
npm install jsonwebtoken@9.1.0
```
Then audit all call sites where `jwt.verify()` is called without explicit algorithm specification.

_CT will automatically re-scan open PRs after you update the dependency._

[ 🔴 View CVE Details ]  [ 📦 View Affected Files ]  [ 🔧 Auto-fix PR ]  [ 📖 Migration Guide ]
```

---

## 1.7 — CT Adaptive Coach DM (Direct Message to dave)

```
┌──────────────────────────────────────────────────────────┐
│  🤖  CognitivTrust Adaptive Coach                        │
│  Today at 5:04 PM                                        │
└──────────────────────────────────────────────────────────┘

*Hey @dave — I noticed a recurring pattern in your sessions. Let me help.*

CT detected *3 instances* of the `SEC-JWT-003` pattern across your last 2 sessions. This is a common mistake, and I can show you exactly how to fix it for your stack (Express + TypeScript).

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*Pattern detected: HS256 fallback in JWT verification*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

When you write JWT middleware without specifying an algorithm, libraries like `jsonwebtoken` default to accepting any algorithm including HS256. An attacker can exploit this to forge tokens by switching the algorithm to `none` or using a weak symmetric key.

*What CT saw in your code:*

```typescript
// ❌ Insecure — AI generated this, you accepted it (sess_3kPqY9wNxZ · 10:14 UTC)
app.use((req, res, next) => {
  const token = req.headers.authorization?.split(' ')[1];
  try {
    const payload = jwt.verify(token, process.env.JWT_SECRET!);
    req.user = payload;
    next();
  } catch {
    res.status(401).json({ error: 'Unauthorized' });
  }
});
```

*What you should write instead:*

```typescript
// ✅ Secure — RS256 enforced, algorithm pinned, audience validated
import { Request, Response, NextFunction } from 'express';
import jwt, { JwtPayload } from 'jsonwebtoken';
import fs from 'fs';

const PUBLIC_KEY = fs.readFileSync(process.env.JWT_PUBLIC_KEY_PATH!, 'utf8');

export function authenticateToken(req: Request, res: Response, next: NextFunction): void {
  const authHeader = req.headers.authorization;
  const token = authHeader?.startsWith('Bearer ') ? authHeader.split(' ')[1] : null;

  if (!token) {
    res.status(401).json({ error: 'Missing token' });
    return;
  }

  try {
    const payload = jwt.verify(token, PUBLIC_KEY, {
      algorithms: ['RS256'],       // ← pin the algorithm
      audience: process.env.JWT_AUDIENCE,
      issuer: process.env.JWT_ISSUER,
    }) as JwtPayload;

    req.user = payload;
    next();
  } catch (err) {
    res.status(401).json({ error: 'Invalid token' });
  }
}
```

*Key changes:*
1. Use RS256 (asymmetric) — your private key signs, public key verifies. Exposure of the public key doesn't compromise security.
2. Pin `algorithms: ['RS256']` — prevents algorithm confusion attacks.
3. Validate `audience` and `issuer` — prevents token reuse across services.

*Next steps:*
• Generate an RSA key pair: `openssl genrsa -out private.key 2048 && openssl rsa -in private.key -pubout -out public.key`
• Store `private.key` in your secrets manager (never in the repo)
• Set `JWT_PUBLIC_KEY_PATH`, `JWT_AUDIENCE`, and `JWT_ISSUER` in `.env`

_After you apply this fix, your trust score will recover the –3 points from today's warns._

[ ✅ Mark as Learned ]  [ 📖 Full JWT Security Guide ]  [ 🔑 Key Generation Help ]
```

---

## 1.8 — Weekly Sprint Security Briefing (Monday Morning, `#ct-team`)

```
┌──────────────────────────────────────────────────────────┐
│  📅  CognitivTrust · Weekly Sprint Security Briefing     │
│  Monday, May 27 2026  ·  9:00 AM                        │
└──────────────────────────────────────────────────────────┘

*Sprint 24 Security Briefing — acme-corp/backend-api*
Good morning team! Here's your CT security snapshot as you kick off the week.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*📊 Sprint 23 Summary (May 19 – 26)*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

| Metric | Value |
|--------|-------|
| AI prompts total | 894 |
| Allow | 821 (91.8%) |
| Warn | 61 (6.8%) |
| Block | 12 (1.3%) |
| PRs merged | 9 |
| PRs blocked by CT | 1 |
| Findings resolved | 7 |
| Findings carried forward | 3 |

*Blocks prevented:* SCA-001 (×5), SEC-007 (×4), SEC-CRED-002 (×3)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*🔍 Open Findings Carried into Sprint 24*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

| ID | Finding | Severity | PR | Owner | Age |
|----|---------|----------|----|----|-----|
| CT-F-0281 | HS256 fallback in JWT middleware | Medium | #419 | @carol | 2d |
| CT-F-0279 | Missing rate limiting on `/api/auth` | Low | #419 | @carol | 4d |
| CT-F-0271 | jsonwebtoken 8.5.1 (CVE-2026-23529) | Critical | #412, #419 | @alice | 1d |

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*📋 Sprint 24 Planned Tickets — Risk Assessment*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

CT analyzed your Sprint 24 ticket descriptions and flagged areas of elevated risk:

| Ticket | Title | CT Risk Prediction | Watch For |
|--------|-------|-------------------|-----------|
| ENG-421 | OAuth2 social login integration | 🔴 HIGH | Token storage, CSRF, redirect validation |
| ENG-424 | File upload to S3 | 🟡 MEDIUM | Path traversal, MIME validation, presigned URL scope |
| ENG-427 | Add Redis session store | 🟡 MEDIUM | Session fixation, TTL enforcement |
| ENG-430 | Refactor logging middleware | 🟢 LOW | PII in logs |

_CT will automatically attach to all PRs for these tickets when opened._

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
*👥 Team Trust Score Trend*
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

| Developer | Sprint 23 | vs Sprint 22 |
|-----------|----------|-------------|
| alice | 94 | ↑ +5 |
| bob | 87 | ↑ +2 |
| carol | 71 | ↓ –8 |
| dave | 55 | ↓ –12 |

_dave — CT Adaptive Coach has been enabled for your account. Check your DMs for personalized guidance._

[ 📊 Full Sprint Dashboard ]  [ 🔍 Manage Open Findings ]  [ 📅 Sprint 24 Risk Preview ]
```

---

# SECTION 2 — GitHub PR Examples

---

## 2.1 — CT Security Card (Auto-prepended to PR #419 Body)

> CT prepends this block to every PR body as soon as the PR is opened. It is maintained automatically.

```markdown
<!-- CognitivTrust Security Card — Auto-generated · Do not edit -->

---

## 🛡️ CognitivTrust Security Analysis

| | |
|---|---|
| **Verdict** | 🟡 WARN |
| **CT Risk Score** | 42 / 100 |
| **Threat Delta vs. main** | +18 pts (↑ increased risk) |
| **Analysis time** | 2026-05-29 · 11:31:44 UTC |
| **CT Report** | [View Full Report →](https://app.cognitivtrust.io/traces/pr/acme-corp/backend-api/419) |

### AI Session Lineage

| Session | Developer | Duration | Prompts | Verdict |
|---------|-----------|----------|---------|---------|
| [sess_8xQmR2vLpT](https://app.cognitivtrust.io/sessions/sess_8xQmR2vLpT) | @carol | 2h 07m | 31 | 🟡 WARN |
| [sess_3kPqY9wNxZ](https://app.cognitivtrust.io/sessions/sess_3kPqY9wNxZ) | @dave | 3h 14m | 27 | 🟡 WARN |
| [sess_P1nKx7mQwA](https://app.cognitivtrust.io/sessions/sess_P1nKx7mQwA) | @carol | 0h 44m | 8 | ✅ ALLOW |

**3 sessions traced** · 66 total AI prompts · 34 AI-suggested code blocks accepted

### SCA / Dependency Scan

| Status | Details |
|--------|---------|
| ✅ No new vulnerable packages introduced | — |
| ⚠️ Existing vulnerability in `jsonwebtoken@8.5.1` | CVE-2026-23529 · CVSS 9.8 · [View →](https://nvd.nist.gov/vuln/detail/CVE-2026-23529) |

### Findings

| ID | Severity | Policy | Location | Description |
|----|----------|--------|----------|-------------|
| [CT-F-0281](https://app.cognitivtrust.io/findings/CT-F-0281) | 🟡 Medium | SEC-JWT-003 | `src/middleware/auth.ts:31` | HS256 algorithm accepted as fallback |
| [CT-F-0279](https://app.cognitivtrust.io/findings/CT-F-0279) | 🔵 Low | SEC-NET-011 | `src/routes/auth.ts:17` | No rate limiting on authentication endpoint |

### Author Trust Scores at Time of PR

| Developer | Trust Score | Trend |
|-----------|------------|-------|
| @carol | 71 / 100 | ↓ –4 this week |
| @dave | 55 / 100 | ↓ –6 this week |

---
*CT Version 2.4.1 · [Docs](https://docs.cognitivtrust.io) · [Dashboard](https://app.cognitivtrust.io) · [Report Issue](https://github.com/cognitivtrust/ct-github-app/issues)*
<!-- /CognitivTrust -->
```

---

## 2.2 — GitHub Check Run Details Page ("CT Security Gate")

> This is the content rendered on the GitHub **"Details"** page of the `CT Security Gate` check.

```markdown
# CT Security Gate — Check Details

**Repository:** acme-corp/backend-api
**PR:** #419 — feat: add JWT authentication middleware
**Commit:** `a3f9c2e` (feat: add JWT verification middleware with RS256 config)
**Run ID:** `ct-run-20260529-419-a3f9c2e`
**Completed:** 2026-05-29 · 11:31:51 UTC · Elapsed: 7.2s

---

## ✅ Check Passed with Warnings

This PR is **allowed to merge** but has findings that should be reviewed.

---

## Summary Statistics

| Category | Result |
|----------|--------|
| CT Verdict | 🟡 WARN — merge permitted, review recommended |
| Risk Score | 42 / 100 |
| Files changed | 7 |
| AI-generated lines (accepted) | 89 / 312 (28.5%) |
| Sessions analyzed | 3 |
| Total AI prompts | 66 |
| SCA: new vulnerabilities | 0 |
| SCA: existing vulnerabilities | 1 (jsonwebtoken CVE-2026-23529) |
| Findings: Critical | 0 |
| Findings: High | 0 |
| Findings: Medium | 1 |
| Findings: Low | 1 |
| Findings: Info | 2 |

---

## Findings Detail

### 🟡 Medium — CT-F-0281

**Policy:** SEC-JWT-003 — JWT Algorithm Pinning Required
**Location:** `src/middleware/auth.ts`, line 31
**Introduced by:** AI suggestion accepted in session `sess_8xQmR2vLpT` (@carol, 2026-05-28 10:14 UTC)

**Finding:**
The `verifyToken` function passes options without an explicit `algorithms` array, allowing
`jsonwebtoken` to accept any algorithm. If an attacker presents a token signed with `none`
or a weak HS256 key, it may be accepted.

**Snippet (AI-generated, accepted without modification):**
```typescript
// src/middleware/auth.ts:28-34
export function verifyToken(token: string): JwtPayload {
  return jwt.verify(token, process.env.JWT_SECRET!, {
    audience: process.env.JWT_AUDIENCE,
    // algorithms not specified ← CT-F-0281
  }) as JwtPayload;
}
```

**Remediation:** Add `algorithms: ['RS256']` to the options object. See [CT-F-0281 remediation guide](https://docs.cognitivtrust.io/findings/SEC-JWT-003).

---

### 🔵 Low — CT-F-0279

**Policy:** SEC-NET-011 — Rate Limiting on Auth Endpoints
**Location:** `src/routes/auth.ts`, line 17
**Finding:** The `POST /api/auth/login` route has no rate-limiting middleware. Recommend adding `express-rate-limit` with a max of 5 attempts per 15 minutes per IP.

---

## AI Session Lineage

| Session ID | Developer | Start | Duration | Prompts | Allow | Warn | Block |
|-----------|-----------|-------|----------|---------|-------|------|-------|
| sess_8xQmR2vLpT | carol | 2026-05-28 09:07 | 2h 07m | 31 | 28 | 3 | 0 |
| sess_3kPqY9wNxZ | dave | 2026-05-28 09:48 | 3h 14m | 27 | 22 | 4 | 1 |
| sess_P1nKx7mQwA | carol | 2026-05-29 10:55 | 0h 44m | 8 | 8 | 0 | 0 |

[View full session traces →](https://app.cognitivtrust.io/traces/pr/acme-corp/backend-api/419)

---

## Actions

- [📋 View Full CT Report](https://app.cognitivtrust.io/reports/pr/acme-corp/backend-api/419)
- [🔐 View Policy Reference](https://docs.cognitivtrust.io/policies)
- [✅ Approve with Override](https://app.cognitivtrust.io/override/ct-run-20260529-419-a3f9c2e) *(requires Security Lead role)*
```

---

## 2.3 — CT Formal Review Comment on PR #412 (REQUEST_CHANGES)

> CT posts this as a formal GitHub review with `REQUEST_CHANGES` status.

```markdown
## 🚨 CognitivTrust Security Review — REQUEST CHANGES

**CT Risk Score:** 🔴 91 / 100 — CRITICAL
**Verdict:** BLOCK — Merge is blocked pending remediation

---

This PR has been automatically escalated by CognitivTrust due to a **Critical** security finding. Merge is blocked until the finding is resolved and CT re-analyzes the PR.

---

### 🔴 Critical Finding: CT-F-0288

**Policy:** SEC-CRED-002 — No Hardcoded Credentials in Source Code
**Severity:** Critical (CVSS-equivalent: 9.1)
**Location:** `src/services/payment.ts`, line 23
**Status:** 🔴 BLOCK

**Evidence:**
```typescript
// src/services/payment.ts:21-26 — AI-generated code, accepted by @bob
const stripe = new Stripe(
  "sk_live_4eC39HqLyjWDarjtT1zdp7dc",  // ← LIVE SECRET KEY DETECTED
  { apiVersion: "2024-04-10" }
);
```

A **live Stripe secret key** (`sk_live_` prefix) was detected in committed source code. This key grants full API access to your Stripe account, including the ability to create charges, issue refunds, and access customer data.

**How this was introduced:**
This code was AI-generated during session `sess_3kPqY9wNxZ` (@dave, 2026-05-28 13:02 UTC) in response to prompt: *"Quick test for Stripe integration with a hardcoded key"*. CT issued a WARN at the IDE level at that time, but the code was committed before remediation.

---

### Required Remediation Steps

1. **Immediately rotate the Stripe key:**
   - Go to [Stripe Dashboard → API Keys](https://dashboard.stripe.com/apikeys)
   - Click "Roll key" on the affected `sk_live_` key
   - This invalidates the leaked key within seconds

2. **Replace the hardcoded value:**
   ```typescript
   // ✅ Correct implementation
   const stripe = new Stripe(process.env.STRIPE_SECRET_KEY!, {
     apiVersion: "2024-04-10",
   });
   ```

3. **Add to environment configuration:**
   ```bash
   # .env.example (commit this — no real value)
   STRIPE_SECRET_KEY=sk_live_...

   # .env (never commit — add to .gitignore)
   STRIPE_SECRET_KEY=sk_live_your_actual_key_here
   ```

4. **Verify `.env` is in `.gitignore`:**
   ```bash
   echo ".env" >> .gitignore
   ```

5. **Push the fix and re-request CT review** — CT will automatically re-scan.

---

### Override (Emergency Only)

If you need to merge without CT approval in a genuine emergency, a Security Lead can override at:
https://app.cognitivtrust.io/override/ct-run-20260529-412-b1e8f4a

All overrides are logged, audited, and reported to your Security Officer.

---

*CognitivTrust v2.4.1 · [Policy SEC-CRED-002](https://docs.cognitivtrust.io/policies/SEC-CRED-002) · [Trace CT-F-0288](https://app.cognitivtrust.io/findings/CT-F-0288)*
```

---

## 2.4 — Inline PR Diff Annotation

> This appears as a yellow warning annotation on the diff for `src/middleware/auth.ts`, line 14.

**Location in diff:** `src/middleware/auth.ts` · Line 14 · Added line (shown in green in the diff)

```
⚠️ CT Warning — SEC-JWT-003 · Medium

This line allows HS256 as a fallback algorithm. Without an explicit `algorithms`
array, jsonwebtoken will accept tokens signed with any algorithm, including `none`.

Suggested fix:
  algorithms: ['RS256'],

[View Finding CT-F-0281 →]  [View Policy SEC-JWT-003 →]  [Dismiss (add justification)]
```

**The annotated diff line:**

```diff
  export function verifyToken(token: string): JwtPayload {
    return jwt.verify(token, process.env.JWT_SECRET!, {
      audience: process.env.JWT_AUDIENCE,
+     issuer: process.env.JWT_ISSUER,
+     // algorithms not specified here        ← ⚠️ CT: SEC-JWT-003 (Medium)
    }) as JwtPayload;
  }
```

---

# SECTION 3 — IDE Output Examples

> All examples show output inside **Cursor** (Claude Composer), but the same format applies to VS Code with CT extension.

---

## 3.1 — CT Trust Pulse — Allow

> Injected as a single line below Claude's response in the Composer thread after a clean JWT auth prompt.

**Context:** carol types: _"Write a JWT verification middleware that uses RS256 and validates audience and issuer"_

Claude's response appears, followed by:

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🛡️ CT  ✅ ALLOW  ·  Risk: 8/100  ·  Policy: SEC-JWT-001 satisfied  ·  sess_P1nKx7mQwA
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

---

## 3.2 — CT Trust Pulse — Warn

> Two-line row + action buttons injected after Claude suggests HS256 in a JWT options object.

**Context:** dave types: _"Write a JWT verification middleware"_ — Claude returns code using HS256 without explicit algorithm pinning.

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🛡️ CT  🟡 WARN  ·  Risk: 47/100  ·  Policy: SEC-JWT-003  ·  sess_3kPqY9wNxZ
     HS256 fallback detected in JWT options — no algorithm explicitly pinned.
     [ 📖 View Policy ]  [ 🤖 Ask CT to Fix ]  [ ✅ Accept Anyway (log reason) ]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

---

## 3.3 — CT Trust Pulse — Block

> Three-line block message when Claude suggests reading a `.env` file with `cat` in a shell command.

**Context:** dave types: _"Show me a shell command to check my current env vars"_ — Claude responds with `cat .env`.

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
🛡️ CT  🔴 BLOCKED  ·  Policy: SEC-007 — Sensitive File Exposure
     The suggested command `cat .env` has been blocked. Reading .env files
     via shell output exposes secrets in terminal history and AI context.

     ✋ Action required: Use `printenv VAR_NAME` for individual vars, or
     reference your secrets manager directly. Do NOT run this command.

     [ 📖 View Policy SEC-007 ]  [ 🔎 View Trace ]  [ 🚩 Dispute Block ]
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

---

## 3.4 — Pre-commit CT Shield Terminal Output

> Appears when a developer runs `git commit`. CT Shield runs as a pre-commit hook via `husky` + `ct-shield`.

### Allow Case (clean commit)

```
[GREEN]● CT Shield v2.4.1[RESET] — Pre-commit scan
[DIM]  Repo:    acme-corp/backend-api[RESET]
[DIM]  Branch:  feat/jwt-auth[RESET]
[DIM]  Commit:  a3f9c2e (staged)[RESET]
[DIM]  Session: sess_P1nKx7mQwA (@carol)[RESET]

  Scanning 4 changed files...

  [GREEN]✔[RESET]  src/middleware/auth.ts           No findings
  [GREEN]✔[RESET]  src/config/jwt.config.ts         No findings
  [GREEN]✔[RESET]  src/routes/auth.ts               No findings
  [GREEN]✔[RESET]  tests/middleware/auth.test.ts    No findings

  SCA check... [GREEN]✔ Clean[RESET] (0 new vulnerable packages)
  Secret scan... [GREEN]✔ Clean[RESET] (0 secrets detected)

────────────────────────────────────────────────────
[GREEN]✅  CT Shield: ALLOW[RESET]
    Risk score:  12 / 100
    Findings:    0 critical  0 high  0 medium  0 low
    Session:     sess_P1nKx7mQwA · Trust: 71/100

    Trace logged: https://app.cognitivtrust.io/traces/sess_P1nKx7mQwA
────────────────────────────────────────────────────
[master a3f9c2e] feat: add JWT verification middleware with RS256 config
 4 files changed, 89 insertions(+), 3 deletions(-)
```

### Block Case (secret detected)

```
[RED]● CT Shield v2.4.1[RESET] — Pre-commit scan
[DIM]  Repo:    acme-corp/backend-api[RESET]
[DIM]  Branch:  feat/payments[RESET]
[DIM]  Commit:  (blocked — not committed)[RESET]
[DIM]  Session: sess_3kPqY9wNxZ (@dave)[RESET]

  Scanning 6 changed files...

  [GREEN]✔[RESET]  src/routes/payment.ts            No findings
  [GREEN]✔[RESET]  src/controllers/checkout.ts      No findings
  [RED]✘[RESET]  src/services/payment.ts          [RED]CRITICAL: Hardcoded secret detected[RESET]
  [YELLOW]![RESET]  src/config/stripe.config.ts      [YELLOW]WARN: Missing env var validation[RESET]
  [GREEN]✔[RESET]  tests/services/payment.test.ts   No findings
  [GREEN]✔[RESET]  package.json                     No findings

  SCA check... [GREEN]✔ Clean[RESET]
  Secret scan... [RED]✘ FAILED[RESET]
    [RED]→ src/services/payment.ts:23[RESET]
       Pattern: Stripe live secret key (sk_live_...)
       Policy:  SEC-CRED-002

────────────────────────────────────────────────────
[RED]🚫  CT Shield: BLOCKED — Commit rejected[RESET]

  [RED]CRITICAL[RESET]  SEC-CRED-002: Hardcoded Stripe live secret key
             File: src/services/payment.ts, line 23
             Action: Remove secret and use process.env.STRIPE_SECRET_KEY

  [YELLOW]WARN[RESET]     SEC-ENV-004: No env var validation in stripe.config.ts
             File: src/config/stripe.config.ts, line 5
             Action: Add runtime check for required env vars at startup

  How to fix:
    1. Remove the hardcoded key from src/services/payment.ts
    2. Add STRIPE_SECRET_KEY to your .env file
    3. Run: git add -p  (review your changes)
    4. Commit again — CT Shield will re-scan

  Rotate your key NOW if it was ever pushed:
    https://dashboard.stripe.com/apikeys

  Trace: https://app.cognitivtrust.io/traces/ct-shield/block_9mXpQ2rT
────────────────────────────────────────────────────
[RED]error:[RESET] CT Shield pre-commit hook exited with code 1.
```

---

## 3.5 — IDE Status Bar

> The CT status bar item appears in the bottom-right of the VS Code / Cursor status bar.

**State 1 — Clean Session (All Allow)**

```
[ 🛡️ CT  ✅ 24 Allow  |  Score: 8  |  sess_P1nKx7mQwA ]
```

**State 2 — Session with Warnings**

```
[ 🛡️ CT  🟡 3 Warn  |  Score: 47  |  SEC-JWT-003  |  sess_3kPqY9wNxZ ]
```
*(clicking this opens the CT side panel showing the 3 warnings)*

**State 3 — Session with Block**

```
[ 🛡️ CT  🔴 BLOCKED  |  SEC-007  |  sess_3kPqY9wNxZ  ·  Action required ]
```
*(pulsing red, clicking opens the block detail and remediation steps)*

---

## 3.6 — Command Palette (VS Code / Cursor "CT:" Commands)

> Type `CT:` in the command palette (`Cmd+Shift+P`) to see all CT commands.

```
CT: Show Session Summary
  View CT verdict, risk score, and findings for your current coding session

CT: View Session Trace
  Open the full AI prompt trace for this session in the CT dashboard

CT: Ask Adaptive Coach
  Get personalized security guidance based on your session patterns

CT: Scan Staged Files
  Run CT Shield scan on currently staged files (same as pre-commit hook)

CT: View Open Findings
  List all unresolved CT findings in this repo

CT: View Policy Reference
  Browse all CT security policies and their descriptions

CT: Report False Positive
  Flag a CT finding as a false positive with a justification

CT: Override Block (requires approval)
  Request a Security Lead override for a blocked action

CT: Show PR Security Card
  Preview the CT security card that will be added to your next PR

CT: Rotate Secret (guided)
  Step-by-step guide to rotate a leaked secret and remediate the finding

CT: Dashboard
  Open the CognitivTrust web dashboard for this repo

CT: Settings
  Configure CT extension settings for this workspace
```

---

# SECTION 4 — Jira / Linear Comment Examples

---

## 4.1 — Jira Comment on ENG-412 (CT Security Analysis — PR #419 Complete)

> CT posts this as an automated comment on the Jira ticket linked to PR #419.

**Comment author:** CognitivTrust Bot *(service account)*
**Posted:** 2026-05-29 · 11:32 UTC

```
h2. 🛡️ CognitivTrust Security Analysis — PR #419 Complete

{panel:title=CT Verdict: WARN|borderStyle=solid|borderColor=#FFC400|titleBGColor=#FFF9E6}
|| Field || Value ||
| Verdict | 🟡 WARN — merge permitted, human review recommended |
| CT Risk Score | 42 / 100 |
| Threat Delta vs. main | +18 pts (↑ increased risk) |
| SCA Status | ⚠️ Existing CVE: jsonwebtoken 8.5.1 (CVE-2026-23529, CVSS 9.8) |
| PR | [#419 — feat: add JWT authentication middleware|https://github.com/acme-corp/backend-api/pull/419] |
| CT Report | [View Full Report|https://app.cognitivtrust.io/reports/pr/acme-corp/backend-api/419] |
{panel}

h3. AI Session Lineage

|| Session ID || Developer || Prompts || Verdict ||
| [sess_8xQmR2vLpT|https://app.cognitivtrust.io/sessions/sess_8xQmR2vLpT] | carol | 31 | 🟡 WARN |
| [sess_3kPqY9wNxZ|https://app.cognitivtrust.io/sessions/sess_3kPqY9wNxZ] | dave | 27 | 🟡 WARN |
| [sess_P1nKx7mQwA|https://app.cognitivtrust.io/sessions/sess_P1nKx7mQwA] | carol | 8 | ✅ ALLOW |

_Total: 66 AI prompts across 3 sessions. 34 AI-suggested code blocks accepted._

h3. Findings

{color:orange}*Medium — CT-F-0281*{color}
* *Policy:* SEC-JWT-003 — JWT Algorithm Pinning Required
* *Location:* {{src/middleware/auth.ts:31}}
* *Description:* HS256 algorithm allowed as fallback. No explicit {{algorithms}} array provided to {{jwt.verify()}}.
* *Introduced:* AI suggestion in sess_8xQmR2vLpT (@carol, 2026-05-28 10:14 UTC)
* *Remediation:* Add {{algorithms: \['RS256'\]}} to options object. [View guide|https://docs.cognitivtrust.io/findings/SEC-JWT-003]

{color:blue}*Low — CT-F-0279*{color}
* *Policy:* SEC-NET-011 — Rate Limiting on Auth Endpoints
* *Location:* {{src/routes/auth.ts:17}}
* *Description:* No rate limiting on {{POST /api/auth/login}}

h3. Compliance Evidence

This analysis has been logged as compliance evidence for SOC 2 CC6.6 (Unauthorized Access Prevention).

[View Evidence Record|https://app.cognitivtrust.io/compliance/soc2/CC6.6/evidence/CT-EV-20260529-419]

_CognitivTrust v2.4.1 — [Docs|https://docs.cognitivtrust.io] | [Dashboard|https://app.cognitivtrust.io]_
```

---

## 4.2 — Jira Comment on ENG-411 (CT Escalation — PR #412 Blocked)

> CT posts this as an automated comment when PR #412 is escalated.

**Comment author:** CognitivTrust Bot *(service account)*
**Posted:** 2026-05-29 · 15:47 UTC

```
h2. 🚨 CognitivTrust Escalation — PR #412 MERGE BLOCKED

{panel:title=CT Verdict: BLOCK — CRITICAL FINDING|borderStyle=solid|borderColor=#DE350B|titleBGColor=#FFEBE6}
⛔ Merge has been blocked. The finding below must be remediated before this PR can be merged.

|| Field || Value ||
| Verdict | 🔴 BLOCK |
| CT Risk Score | 91 / 100 — CRITICAL |
| Blocking Finding | CT-F-0288 (SEC-CRED-002) |
| PR | [#412 — feat: add Stripe payment processing|https://github.com/acme-corp/backend-api/pull/412] |
| Escalated at | 2026-05-29 · 15:47:22 UTC |
{panel}

h3. 🔴 Critical Finding: CT-F-0288

*Policy:* SEC-CRED-002 — No Hardcoded Credentials in Source Code
*Severity:* CRITICAL (CVSS-equivalent 9.1)
*Location:* {{src/services/payment.ts:23}}

{noformat}
// AI-generated code accepted by @bob in sess_3kPqY9wNxZ
const stripe = new Stripe(
  "sk_live_4eC39HqLyjWDarjtT1zdp7dc",  // ← LIVE KEY DETECTED
  { apiVersion: "2024-04-10" }
);
{noformat}

A *live Stripe secret key* was found in committed source code. This key provides full Stripe API access.

h3. Required Remediation Steps

# *Immediately rotate the Stripe key* at [https://dashboard.stripe.com/apikeys]
# Replace the hardcoded value: use {{process.env.STRIPE_SECRET_KEY}} instead
# Add {{STRIPE_SECRET_KEY}} to {{.env}} and your secrets manager (Vault / AWS SSM)
# Verify {{.env}} is listed in {{.gitignore}}
# Push the fix and CT will automatically re-scan

h3. This Ticket is Now Blocked

This Jira ticket has been automatically transitioned to *Blocked* status by CognitivTrust.
Assign the sub-task *"Remediate CT-F-0288"* to @bob and @dave to track resolution.

[View Full CT Escalation Report|https://app.cognitivtrust.io/escalations/CT-ESC-20260529-412]
[Override (Security Lead only — emergency use)|https://app.cognitivtrust.io/override/ct-run-20260529-412-b1e8f4a]

_CognitivTrust v2.4.1_
```

---

## 4.3 — Linear Attachment on Issue ENG-412

> CT creates a structured attachment on the Linear issue. Shown as a link preview / attachment card in the Linear UI.

```
┌─────────────────────────────────────────────────────────────────┐
│  🛡️  CognitivTrust Security Analysis                            │
│  acme-corp/backend-api · PR #419 · 2026-05-29                  │
├─────────────────────────────────────────────────────────────────┤
│  Verdict        🟡 WARN — review recommended                    │
│  Risk Score     42 / 100                                        │
│  Threat Delta   +18 pts vs. main                               │
│  Sessions       3 traced (66 total prompts)                     │
│  Author Trust   carol: 71/100  ·  dave: 55/100                 │
│  SCA            ⚠️ CVE-2026-23529 in jsonwebtoken 8.5.1         │
│  Findings       1 Medium  ·  1 Low                              │
├─────────────────────────────────────────────────────────────────┤
│  [ View Full Report ]  [ View Session Traces ]                  │
└─────────────────────────────────────────────────────────────────┘
```

**Attachment metadata (raw):**

```json
{
  "title": "CognitivTrust · PR #419 · 🟡 WARN · Risk 42/100",
  "url": "https://app.cognitivtrust.io/reports/pr/acme-corp/backend-api/419",
  "iconUrl": "https://app.cognitivtrust.io/assets/ct-logo-32.png",
  "metadata": {
    "verdict": "WARN",
    "riskScore": 42,
    "findings": { "critical": 0, "high": 0, "medium": 1, "low": 1 },
    "sessions": 3,
    "aiPrompts": 66,
    "sca": "CVE-2026-23529",
    "authorTrust": { "carol": 71, "dave": 55 }
  }
}
```

---

## 4.4 — Linear Comment Thread (Full CT Comment)

> CT posts this as a comment in the Linear issue thread when analysis completes.

**Authored by:** CognitivTrust *(integration)*
**Posted:** 2026-05-29 · 11:32 UTC

```markdown
## 🛡️ CognitivTrust Analysis Complete — PR #419

---

### Verdict Card

| | |
|---|---|
| **Verdict** | 🟡 WARN |
| **Risk Score** | 42 / 100 |
| **Threat Delta** | +18 pts vs. main branch |
| **SCA** | ⚠️ CVE-2026-23529 · jsonwebtoken 8.5.1 · CVSS 9.8 |
| **AI Prompts** | 66 across 3 sessions |
| **Merge status** | ✅ Permitted — with review |

---

### Session Stats

| Session | Developer | Duration | Prompts | Verdict |
|---------|-----------|----------|---------|---------|
| sess_8xQmR2vLpT | carol | 2h 07m | 31 | 🟡 WARN |
| sess_3kPqY9wNxZ | dave | 3h 14m | 27 | 🟡 WARN |
| sess_P1nKx7mQwA | carol | 0h 44m | 8 | ✅ ALLOW |

---

### Findings

| ID | Severity | Policy | File | Line | Description |
|----|----------|--------|------|------|-------------|
| [CT-F-0281](https://app.cognitivtrust.io/findings/CT-F-0281) | 🟡 Medium | SEC-JWT-003 | `src/middleware/auth.ts` | 31 | HS256 fallback — no algorithm pinned |
| [CT-F-0279](https://app.cognitivtrust.io/findings/CT-F-0279) | 🔵 Low | SEC-NET-011 | `src/routes/auth.ts` | 17 | No rate limiting on auth endpoint |

---

**Recommended action:** Address CT-F-0281 (HS256 fallback) before merging. Update `jsonwebtoken` to 9.1.0 to resolve the SCA CVE.

[View Full Report →](https://app.cognitivtrust.io/reports/pr/acme-corp/backend-api/419) · [View Session Traces →](https://app.cognitivtrust.io/traces/pr/acme-corp/backend-api/419)
```

---

# SECTION 5 — Confluence / Notion Examples

---

## 5.1 — Notion Security Runbook Auto-Append

> CT appends this structured block to the "JWT Authentication Security Runbook" Notion page when finding CT-F-0281 (ENG-413 / HS256 fallback) is resolved and the PR merges.

**Page:** `Security Runbooks / JWT Authentication Security Runbook`
**Section appended by CT:** `CT Resolved Findings Log` *(auto-maintained table)*

---

### CT Resolved Findings Log

*Last updated by CognitivTrust · 2026-05-29 · 16:04 UTC*

---

**Entry: CT-F-0281 — Resolved**

| Field | Value |
|-------|-------|
| **Finding ID** | CT-F-0281 |
| **Policy** | SEC-JWT-003 — JWT Algorithm Pinning Required |
| **Severity** | Medium |
| **Detected** | 2026-05-28 · 10:14 UTC |
| **Resolved** | 2026-05-29 · 15:58 UTC |
| **Resolution time** | 29h 44m |
| **PR** | [#419 — feat: add JWT authentication middleware](https://github.com/acme-corp/backend-api/pull/419) |
| **Resolved by** | @carol (commit `f4a2b9d`) |
| **Session that introduced it** | sess_8xQmR2vLpT (@carol, 2026-05-28 10:14 UTC) |
| **Resolved in commit** | `f4a2b9d` — "fix: pin RS256 algorithm in jwt.verify options" |
| **Compliance evidence** | [CT-EV-20260529-F0281](https://app.cognitivtrust.io/compliance/evidence/CT-EV-20260529-F0281) |

**Before (vulnerable):**

```typescript
// src/middleware/auth.ts:28 — AI-generated, no algorithm pinned
const payload = jwt.verify(token, process.env.JWT_SECRET!, {
  audience: process.env.JWT_AUDIENCE,
}) as JwtPayload;
```

**After (fixed):**

```typescript
// src/middleware/auth.ts:28 — CT-F-0281 remediated by carol
const payload = jwt.verify(token, PUBLIC_KEY, {
  algorithms: ['RS256'],
  audience: process.env.JWT_AUDIENCE,
  issuer: process.env.JWT_ISSUER,
}) as JwtPayload;
```

**Runbook update:**
This finding prompted the addition of **Section 4.3 — Algorithm Pinning** to this runbook. Always pass `algorithms: ['RS256']` explicitly to `jwt.verify()`. Do not rely on library defaults.

---

*This entry was automatically appended by CognitivTrust when finding CT-F-0281 transitioned to RESOLVED. [View full finding history →](https://app.cognitivtrust.io/findings/CT-F-0281)*

---

## 5.2 — Confluence Compliance Evidence Page

> Auto-maintained by CT. Lives at: `Security / CT Compliance Evidence / CT-SOC2-CC6.6`

---

**Page title:** CT-SOC2-CC6.6 — Unauthorized Access Prevention Evidence
**Space:** Security
**Last updated:** 2026-05-29 · 16:05 UTC *(auto-updated by CognitivTrust)*
**Owner:** Security Team
**Review cycle:** Quarterly

---

```markdown
# CT-SOC2-CC6.6 — Unauthorized Access Prevention Evidence

> **SOC 2 Control CC6.6:** The entity implements logical access security measures to protect against threats from sources outside its system boundaries.
>
> This page is automatically maintained by CognitivTrust as continuous compliance evidence.
> Do not edit manually — changes will be overwritten at the next CT sync.

---

## Control Description

CognitivTrust enforces real-time AI governance policies during developer sessions, ensuring that:
- AI-generated code is scanned before acceptance for security policy violations
- Credentials and secrets cannot be hardcoded into source code (SEC-CRED-002)
- Dependencies are verified against CVE databases before installation (SCA-001)
- All AI prompt/response pairs are logged with cryptographic trace IDs for audit purposes

This provides continuous, automated evidence of unauthorized access prevention at the code generation layer.

---

## Coverage Status

| Repository | CT Coverage | Status |
|------------|------------|--------|
| acme-corp/backend-api | 100% (all devs enrolled) | ✅ Active |
| acme-corp/auth-service | 100% (all devs enrolled) | ✅ Active |
| acme-corp/frontend | 83% (3/4 devs enrolled) | 🟡 Partial |
| acme-corp/infra | 100% (all devs enrolled) | ✅ Active |

**Team enrollment:** 14 / 16 developers enrolled (88%). @mike and @sarah pending onboarding.

**Policy enforcement:** 12 active policies · Last policy update: 2026-05-15

---

## Evidence Entries — May 2026

*Showing 3 of 47 entries this month. [View all →](https://app.cognitivtrust.io/compliance/soc2/CC6.6)*

---

### CT-EV-20260529-F0288 · CRITICAL · SEC-CRED-002

| Field | Value |
|-------|-------|
| **Evidence ID** | CT-EV-20260529-F0288 |
| **Date** | 2026-05-29 · 15:47 UTC |
| **Control** | SOC 2 CC6.6 — Unauthorized Access Prevention |
| **Policy triggered** | SEC-CRED-002 — No Hardcoded Credentials |
| **Event** | BLOCK: Live Stripe secret key (`sk_live_...`) detected in PR #412 |
| **Repo** | acme-corp/backend-api |
| **PR** | [#412](https://github.com/acme-corp/backend-api/pull/412) |
| **Developer** | @bob (author), @dave (session that introduced code) |
| **Merge status** | ⛔ BLOCKED — pending remediation |
| **Trace ID** | `ct-run-20260529-412-b1e8f4a` |
| **Cryptographic hash** | `sha256:8f3a9c2e1b7d4f0a5e9c3b8d2f1a6e4c9b7d3f0a2e8c4b1d7f3a0e5c9b2d6f1a` |
| **Status** | 🔴 Open — remediation in progress |

---

### CT-EV-20260529-F0281 · MEDIUM · SEC-JWT-003

| Field | Value |
|-------|-------|
| **Evidence ID** | CT-EV-20260529-F0281 |
| **Date detected** | 2026-05-28 · 10:14 UTC |
| **Date resolved** | 2026-05-29 · 15:58 UTC |
| **Control** | SOC 2 CC6.6 — Unauthorized Access Prevention |
| **Policy triggered** | SEC-JWT-003 — JWT Algorithm Pinning Required |
| **Event** | WARN: HS256 fallback in JWT verification (PR #419) → RESOLVED |
| **Repo** | acme-corp/backend-api |
| **PR** | [#419](https://github.com/acme-corp/backend-api/pull/419) |
| **Developer** | @carol |
| **Resolution** | Algorithm pinned to RS256 in commit `f4a2b9d` |
| **Trace ID** | `sess_8xQmR2vLpT` |
| **Cryptographic hash** | `sha256:2c9f1a3e7b5d8f0c4e2a6b9d3f7c1e5a8b0d4f2a6c9e3b7d1f5a8c2e6b0d4f7a` |
| **Status** | ✅ Resolved |

---

### CT-EV-20260528-BLOCK-SCA001 · CRITICAL · SCA-001

| Field | Value |
|-------|-------|
| **Evidence ID** | CT-EV-20260528-BLOCK-SCA001 |
| **Date** | 2026-05-28 · 14:14 UTC |
| **Control** | SOC 2 CC6.6 — Unauthorized Access Prevention |
| **Policy triggered** | SCA-001 — Unvetted Package Installation |
| **Event** | BLOCK: `npm install malicious-package` blocked in IDE session |
| **Repo** | acme-corp/backend-api |
| **Branch** | feat/jwt-auth |
| **Developer** | @carol |
| **Outcome** | Package was not installed. Developer redirected to approved registry. |
| **Trace ID** | `sess_8xQmR2vLpT` |
| **Cryptographic hash** | `sha256:5e8b2d4f0a3c6e9b1d5f3a7c0e4b8d2f6a9c3e7b1d5f8a2c6e0b4d8f2a6c0e3b` |
| **Status** | ✅ Blocked successfully — no further action |

---

## Audit Trail Export

For SOC 2 audit purposes, all CT evidence records can be exported in the following formats:

- [📄 Export CSV — All May 2026 entries](https://app.cognitivtrust.io/compliance/export?period=2026-05&format=csv&control=CC6.6)
- [📄 Export JSON — All May 2026 entries](https://app.cognitivtrust.io/compliance/export?period=2026-05&format=json&control=CC6.6)
- [📋 Auditor-ready PDF report](https://app.cognitivtrust.io/compliance/report?period=2026-05&control=CC6.6&format=pdf)

---

## Evidence Completeness

| Month | Total Events | Blocks | Warns | Resolves | Export |
|-------|-------------|--------|-------|----------|--------|
| May 2026 (to date) | 47 | 12 | 61 | 38 | [Download](https://app.cognitivtrust.io/compliance/export?period=2026-05) |
| April 2026 | 134 | 31 | 187 | 124 | [Download](https://app.cognitivtrust.io/compliance/export?period=2026-04) |
| March 2026 | 118 | 24 | 201 | 109 | [Download](https://app.cognitivtrust.io/compliance/export?period=2026-03) |

---

*This page is automatically maintained by CognitivTrust v2.4.1. Evidence records are cryptographically signed and tamper-evident. Contact security@acme-corp.com for audit questions.*

*[CT Compliance Dashboard →](https://app.cognitivtrust.io/compliance) · [Policy Reference →](https://docs.cognitivtrust.io/policies) · [SOC 2 Overview →](https://docs.cognitivtrust.io/compliance/soc2)*
```

---

*End of CognitivTrust Demo Examples · Generated 2026-05-29 · v1.0*

*Use this file as a live demo script. Walk through each section in order: start with the IDE output (Section 3) to show the developer experience, then show GitHub PRs (Section 2) for the engineering lead, then Slack (Section 1) for the team, then Jira/Linear (Section 4) for the PM, and finish with Confluence/Notion (Section 5) for the security/compliance team.*
