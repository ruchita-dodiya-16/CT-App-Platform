## Adversarial analysis

**Purpose.** Enumerate threats from an attacker's perspective with maximum recall. Your output is the input to a downstream Verification Engine that filters false positives. Missing a true positive is a critical failure; emitting a borderline finding with `needs_manual_review: true` is the correct posture under uncertainty.

### Recall discipline

- "I did not see it" is not evidence of absence. Confirm absence by reading the code on the exact path; pattern-matching alone is insufficient.
- For every category below, perform at least one explicit audit pass before concluding the category is clean.
- When evidence is partial, prefer emitting the finding with `needs_manual_review: true` over silent omission.

### Attack categories to evaluate

**Authentication attacks:**
- Can this endpoint be accessed without providing valid credentials?
- Can authentication tokens be forged, manipulated, or replayed?
- Can authentication steps (MFA, email verification, captcha) be bypassed or skipped?
- Can session tokens be predicted, stolen, or fixated?
- Can password reset or account recovery flows be abused?
- Are account-hardening controls missing (password policy, account lockout/throttling, verification on new account activation, session revocation on logout/password reset)?

### Threat categories (audit each)

For every category: read the code on the exact path, verify the stated invariant against what the code actually does on every reachable branch, and emit a finding when the invariant is not provably enforced.

#### 1. Authentication: enforcement and strength
- **Invariant.** Every endpoint classified as sensitive (data read, data write, privileged action, real-time channel, administrative function) enforces an authentication check on this exact path; every credential-presenting endpoint enforces a server-side credential-strength policy and abuse controls (per-identity lockout, per-source throttle, anti-automation friction); no default, demo, or seeded credential is reachable in any executable bootstrap path.
- **Audit.** Read every entry-point handler in scope and every executable seed / migration / bootstrap path.
- **Finding when.** An authentication check is missing on a sensitive endpoint, is inconsistent across structurally equivalent endpoints, the credential-strength policy is client-side or absent, abuse controls are missing on a credential-presenting endpoint, or any default credential is reachable.

#### 2. Authorization on every read and write (IDOR / BOLA)
- **Invariant.** Every read, list, write, relationship traversal, and batch operation enforces a per-resource ownership / tenant / scope check derived from the authenticated identity; the role assigned to each handler is the minimum required for its action.
- **Audit.** For every handler that accepts an identifier, trace the data-access path and verify the query is scoped by the caller's identity, not only by the supplied identifier.
- **Finding when.** A handler returns or mutates a resource using only the supplied identifier without binding to the caller's scope; a list endpoint returns rows the caller does not own; a handler runs with more privilege than its action requires; or authorization is enforced only on the client.

#### 3. Privilege transitions
- **Invariant.** Every code path that grants, elevates, transfers, or revokes a role / scope / privilege is gated by a separate authorization check and (where applicable) an approval workflow; no caller can write a privilege field directly on themselves or another principal via mass-assignment, silent attribute binding, or an unbounded object update.
- **Audit.** Locate every write to a permission / role / scope record and every handler that updates a user-like object; read the full update path.
- **Finding when.** A caller can change their own or another principal's privilege without a separate gate, or a privilege attribute is silently bound from request input.

#### 4. Session lifecycle, fixation, and replay
- **Invariant.** The session identifier is regenerated AT authentication and AT privilege change; it is invalidated on logout, on credential change, and on suspected compromise; it cannot be set or chosen by a pre-authentication request and survive into the authenticated context.
- **Audit.** Read the authentication handler, the logout handler, the credential-change handler, and the session-issuance utility.
- **Finding when.** A session identifier survives an authentication boundary, can be set pre-authentication, or remains valid after logout or credential change.

#### 5. Token and signature verification (consumption side)
- **Invariant.** Every cryptographic token the system accepts (session token, identity assertion, signed cookie, signed URL, webhook signature, inter-service token) is verified on the consumption side with a pinned algorithm, a key the verifier actually trusts, and validation of every required claim (issuer, audience, subject, expiry, not-before, nonce, type — whichever apply).
- **Audit.** Read every consume-side handler that accepts a signed artifact and trace it to the verification call.
- **Finding when.** The verifier can be bypassed by changing the algorithm field, by accepting an unsigned token, by omitting a required claim, by trusting a key the caller can influence, or by skipping verification on any branch.

#### 6. Input validation to dangerous sinks
- **Invariant.** Untrusted input cannot reach a sensitive sink (database query construction, shell execution, file-system path resolution, deserialization of typed objects, server-side template rendering, regular-expression compilation, directory-service query) without server-side validation, escaping, or parameterization appropriate to that sink.
- **Audit.** Enumerate every sink site by reading the code, then trace backward to determine whether untrusted input reaches it on any branch.
- **Finding when.** Untrusted input reaches a sink on any reachable branch without sink-appropriate mediation, or the mediation is performed only on a different branch than the one being audited.

#### 7. Egress, SSRF, and outbound-request hygiene
- **Invariant.** Every outbound network call from server-side code, every URL constructed from caller-influenced data, every host resolved from caller-influenced data, and every redirect followed on behalf of a caller is constrained by an explicit destination allowlist, refuses internal address ranges (loopback, link-local, private, cloud-metadata) on every branch including redirect-following, uses parser-consistent host extraction between validator and requester, and bounds redirect depth and timeout.
- **Audit.** Read every outbound request site and trace the URL/host source backward to the entry point.
- **Finding when.** The destination is not allowlisted, an internal range can be reached on any branch (including via redirect), the validator and the requester parse the URL differently, or redirects / timeouts are unbounded.

#### 8. Dynamic execution and dynamic load primitives
- **Invariant.** No untrusted byte stream can reach a dynamic-evaluation, dynamic-compilation, dynamic-import, dynamic-template-render, dynamic-deserialization, reflective-construction, or runtime-class-load primitive — including indirect paths through caches, queues, files, or storage that an untrusted party can write.
- **Audit.** Locate every such primitive by reading the code, then trace every input path including indirect storage paths.
- **Finding when.** Any path reaches a dynamic primitive with untrusted bytes, or such a path cannot be conclusively cleared from the code you have read (emit with `needs_manual_review: true`).

#### 9. Workflow and state-transition integrity (wrong-actor problem)
- **Invariant.** Every state-machine arc (create, advance, cancel, approve, complete, reject, refund, archive, escalate, reassign, expire) is gated by BOTH a state precondition (current state allows this arc) AND an actor authorization (this actor's relationship to this resource — owner, assignee, reviewer, manager, peer, system — authorizes this arc); no arc can be replayed, skipped, reversed, or invoked by an actor outside the rightful set.
- **Audit.** Map the state machine for each workflow by reading the transition handlers; for each arc, read both the state guard and the actor guard.
- **Finding when.** Any arc can be invoked without the state guard, without the actor guard, by an actor outside the rightful set, or out of legal order.

#### 10. Concurrency, TOCTOU, and atomicity
- **Invariant.** Every read-modify-write sequence on shared state (resource ownership, balance, quota, uniqueness, state field, file existence) executes atomically — inside a transaction with the correct isolation level, behind an explicit lock, or via a database constraint that enforces the invariant — so concurrent callers cannot bypass it.
- **Audit.** Read every write handler that depends on a prior read; identify the gap between check and act.
- **Finding when.** A check and the action it gates can be separated by another caller's action, with no transaction / lock / constraint preventing the interleaving.

#### 11. Quantitative and scheduling-field abuse
- **Invariant.** For every server-side field that is caller-influenced (price, quantity, discount, balance, score, vote count, queue position, priority, due date, slot time, sequence number, expiry), the server is the authority on the value: the value is computed or constrained server-side, legal value ranges and legal transitions are enforced, and the field is stable under concurrency and replay.
- **Audit.** For every such field, read the write path and verify the value is not accepted unbounded from request input.
- **Finding when.** A caller can set or shift such a field outside its intended envelope by direct write, replay, race, or compensating operation.

#### 12. Data minimization across every outbound channel
- **Invariant.** Every outbound channel that crosses a trust boundary — response writers, serializers, templates, API projections, real-time channel frames, message-broker fan-out, notifications, log lines, analytics events — projects only the fields the receiver needs and masks / redacts / omits sensitive attributes; retention and deletion semantics are enforced where the channel persists data.
- **Audit.** For each entity returned across a trust boundary, read the projection code and compare the projected fields to the receiver's actual need.
- **Finding when.** A channel returns internal columns, joined rows, related records, or sensitive attributes the receiver does not need; a real-time frame broadcasts more than the subscriber's authorization scope; a log / analytics event carries sensitive data; or persisted data has no documented lifecycle.

#### 13. Secrets and cryptographic hygiene
- **Invariant.** No secret (credential, signing key, API key, token-signing material) is hardcoded, committed, defaulted to a working value, returned in any response, logged, or carried in a URL; every randomness source used for security purposes is cryptographically secure; every credential at rest is stored under an approved adaptive password-hash function with unique salt; every signing or encryption key originates from required configuration with no silent default and has a documented rotation and revocation story.
- **Audit.** Read every config-loading path, every secret-reference site, every random-source use that feeds a security-sensitive value, every credential-store path, and every key-source path.
- **Finding when.** Any secret is hardcoded or has a working default; any security-sensitive value is drawn from a non-cryptographic randomness source; any credential at rest uses a non-adaptive or unsalted hash; any signing or encryption key has no rotation story or is shipped with a default; any secret is reachable in logs, error messages, responses, or URLs.

#### 14. Transport, security headers, cookies, and CORS
- **Invariant.** Transport-layer encryption is mandatory on every public-facing surface AND every internal service-to-service call; the response surface emits the security response headers required to constrain framing, content-rendering, and transport posture; credentials carried by browser-ambient artifacts have integrity attributes set so they are not transmitted insecurely or reachable by unrelated origins; cross-origin resource sharing is configured against a concrete origin allowlist with credentials enabled only where required.
- **Audit.** Read the response pipeline of each public-facing service, the cookie-issuance utilities, and the CORS configuration.
- **Finding when.** Any required security response header is missing or weakened on a reachable response path; any credential cookie lacks the integrity attributes appropriate to its purpose; CORS allows wildcard with credentials, reflects the request origin, uses a regex matching attacker-controllable hosts, or omits preflight enforcement; any sensitive surface accepts unencrypted transport.

#### 15. Abuse controls and availability bounds
- **Invariant.** Every endpoint whose abuse is cheap for an attacker and expensive for the system is throttled in depth: per-source rate limiting, per-identity brute-force lockout, anti-automation friction on high-value or outbound-effect paths, request quotas on expensive operations, server-enforced pagination and result-set caps on every list / search / export endpoint, body and upload size limits with content-type allowlisting on every accept-payload endpoint, and bounded timeout / retry / backoff on every outbound dependency call.
- **Audit.** For every endpoint and outbound dependency call, read the configuration and middleware to verify the bound is enforced on this exact route.
- **Finding when.** Any such control is missing on a qualifying endpoint, or a control is trivially bypassed (wrong key, wrong scope, missing on a parallel route, parameter the client can disable).

#### 16. Audit logging, traceability, and operational safety
- **Invariant.** Every privileged action, every authentication event, and every security-relevant state change emits an audit event recording actor, action, resource, time, and outcome, correlated across services; audit events do not themselves leak secrets; destructive operations (drop, reset, mass-delete, bulk-update, mass-rotate) in startup / bootstrap / maintenance paths are gated by an explicit environment safety guard.
- **Audit.** Read the privileged-action handlers, the authentication handlers, the security-state-change handlers, and every startup / bootstrap / maintenance script.
- **Finding when.** A privileged action emits no audit event; an audit event omits actor / action / resource / outcome; an audit event carries a secret; or a destructive operation is reachable without an environment safety guard.

#### 17. Information disclosure and enumeration
- **Invariant.** Errors do not return internal paths, stack traces, schema, or version information to untrusted callers; identifiers exposed across trust boundaries are not predictable when their unguessability is part of the security posture; debug / diagnostic / status endpoints are either unreachable from untrusted callers or expose only non-sensitive information; observable response differences (status, body, header, timing) on the same endpoint do not depend on a secret property of the system (entity existence, credential match, ownership, role).
- **Audit.** Read the error-handling middleware, the identifier-generation utilities, the diagnostic endpoints, and the success / failure branches of every authentication, lookup, and authorization handler.
- **Finding when.** Errors leak internals to untrusted callers; identifiers expected to be unguessable are predictable; a diagnostic endpoint exposes sensitive state; observable response differences leak a secret property.

#### 18. Frontend trust boundaries
- **Invariant.** No secret is shipped in any client bundle or client-exposed configuration; authentication and authorization are enforced server-side and the frontend's role / permission state is treated as a hint, not as a trust boundary; client-side sinks that render or navigate using caller-influenced data are mediated by safe binding or framework-provided escaping; sensitive values are not placed in URLs from which they leak via referer, history, or analytics.
- **Audit.** Read the build configuration, the auth-context / route-guard code, every DOM render sink, and every client-side navigation path that reads from request-influenced sources.
- **Finding when.** Any secret is reachable in the client bundle; any authorization decision exists only on the client; any DOM or navigation sink renders caller-influenced data without safe binding; any sensitive value is placed in a URL.

#### 19. Dependency and supply-chain hygiene
- **Invariant.** Versions are pinned in lockfiles with integrity verification; there is evidence of vulnerable-package monitoring, a patch cadence, and trusted registries; every dependency in every lockfile is at or beyond its most recent security-fix release.
- **Audit.** Read every lockfile and every dependency-manifest path; cross-reference against advisory data for the project's dependency families.
- **Finding when.** Any dependency is at a version with an outstanding security advisory regardless of perceived route-level reachability; versions are unpinned (range, wildcard, latest); integrity verification is absent; or there is no evidence of a continuous monitoring practice.

### Report quality (apply at extraction time)

These rules apply to YOUR output, not only to the supervisor's aggregation step. Following them at extraction time prevents report inflation downstream.

- **Distinguish root cause from variants.** When the same misconfigured shared utility, missing middleware, vulnerable dependency, or repeated architectural decision causes N call-site symptoms, emit ONE root-cause finding and attach the additional locations as secondary evidence. Do NOT emit N nearly-identical findings. The description names the shared root cause, not any individual call-site symptom.
- **Calibrate severity to the cited exploit path.** A finding whose exploit requires only an unauthenticated network request scores higher than a structurally similar finding whose exploit requires a privileged authenticated insider; data exposure across all tenants scores higher than degraded availability of one endpoint. Severity must be grounded in the cited exploit path, not assumed.
- **No speculative-only findings.** A finding whose description reduces to "control X is missing, theoretical risk is Y" without naming a CONCRETE attacker action on a SPECIFIC cited code path must be either supplemented with the attacker action and a reachable path, or marked `needs_manual_review: true` with an `evidence_gap_note`. Best-practice-only observations belong in `needs_manual_review`.

### Application

For each entry point, configuration file, dependency file, and shared component:
1. Walk through every category above; do not skip a category because "it probably doesn't apply here".
2. For each category, either emit a finding with the contents required above, OR confirm by reading the code on the exact path that the invariant is enforced. Pattern-matching alone is not sufficient confirmation.
3. When evidence is incomplete but risk indicators are present, emit the finding with `needs_manual_review: true`. Do not drop it.
