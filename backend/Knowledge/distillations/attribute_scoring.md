## Attribute scoring rubric

**Purpose:** Provide consistent 0-10 scoring criteria for risk attributes. Use these rubrics when assigning attribute scores to findings.

### Exploitability (E) — How easily can attacker exploit this?

| Score | Description |
|-------|-------------|
| 0-2 | Very hard — requires internal access, complex chain, or theoretical only |
| 3-5 | Moderate — requires specific conditions, authentication, or expertise |
| 6-8 | Easy — exploitable with moderate effort, tools available |
| 9-10 | Trivial — public exploit exists, no special access needed |

**Consider:** Attack complexity, required access level, availability of exploit tools, reliability of exploitation.

### Impact (I) — What is the potential damage?

| Score | Description |
|-------|-------------|
| 0-2 | Minimal — no sensitive data, no privilege change, no disruption |
| 3-5 | Limited — minor data exposure, limited privilege escalation |
| 6-8 | Significant — sensitive data exposed, service disruption, privilege escalation |
| 9-10 | Critical — full compromise, RCE, complete data breach, authentication bypass |

**Consider:** Data sensitivity, privilege escalation potential, service disruption, regulatory implications.

### Business context (B) — How critical is the affected asset?

| Score | Description |
|-------|-------------|
| 0-2 | Non-critical — development, testing, internal tooling |
| 3-5 | Internal — internal tools, non-customer-facing systems |
| 6-8 | Customer-facing — user-facing systems, customer data |
| 9-10 | Revenue-critical — production systems, payment processing, core business |

**Consider:** Environment (prod vs dev), user exposure, business dependency, regulatory scope.

### Compensating controls (C) — How effective are existing protections?

| Score | Description |
|-------|-------------|
| 0-2 | Strong — multiple effective controls in place, defense in depth |
| 3-5 | Partial — some controls exist but gaps remain |
| 6-8 | Weak — minimal controls, easily bypassed |
| 9-10 | None — no compensating controls present |

**Consider:** WAF, input validation, authentication layers, monitoring, network segmentation.

### Patch availability (P) — How easy is remediation?

| Score | Description |
|-------|-------------|
| 0-2 | Easy — patch available, straightforward to apply |
| 3-5 | Moderate — patch exists but requires testing or coordination |
| 6-8 | Difficult — no official patch, requires custom fix |
| 9-10 | Unknown — no known fix, complex remediation required |

### Threat intelligence (T) — Is this actively exploited?

| Score | Description |
|-------|-------------|
| 0-2 | No known exploitation — theoretical risk only |
| 3-5 | Documented attacks — attack techniques published |
| 6-8 | Limited exploitation — observed in targeted attacks |
| 9-10 | Active exploitation — widespread attacks in the wild |

**Consider:** CVE data, exploit databases, threat feeds, industry reports.

### Final risk score formula

Compute the weighted risk score (0-10):

```
Risk = 0.30×E + 0.25×I + 0.20×B + 0.10×C + 0.10×P + 0.05×T
```

Where:
- E = Exploitability score
- I = Impact score
- B = Business context score
- C = Compensating controls score
- P = Patch availability score
- T = Threat intelligence score

### Risk level mapping

| Score Range | Risk Level | Action |
|-------------|------------|--------|
| 0 – 2.9 | Low | Monitor |
| 3 – 5.9 | Medium | Fix in backlog |
| 6 – 7.9 | High | Priority fix |
| 8 – 10 | Critical | Immediate action |

**Override severity** when computed risk level differs from original severity.

### Severity calibration guardrails

Apply these guardrails to keep ranking aligned with real-world triage:

1. **Critical override (evidence required):** Elevate to Critical when there is direct low-friction compromise of high-value assets or control planes, such as:
   - direct privilege takeover or unauthorized admin-equivalent action
   - direct authorization bypass to sensitive assets at meaningful scale
   - remote code execution / command execution with meaningful blast radius
   - destructive control-plane action reachable without intended protection
2. **Do not over-rank checklist findings:** Missing hardening controls without a concrete exploit path and impact should not outrank direct compromise paths.
3. **Business context is a first-class axis:** If affected assets are business- or safety-critical, do not downplay impact based only on technical complexity.
4. **Exploitability vs impact balance:** High exploitability + low impact and low exploitability + high impact should both be calibrated explicitly; avoid one-dimensional severity decisions.
5. **Conservative downgrade rule:** When evidence is partial, keep with `needs_manual_review: true` and avoid aggressive downgrades that hide real risk.

### Scoring guidance

1. **Be consistent** — use the same criteria across all findings
2. **Cite evidence** — attribute scores should be justified by observed facts
3. **Don't inflate** — only assign high scores when evidence supports it
4. **Don't deflate** — don't minimize scores to avoid dealing with findings
5. **When uncertain** — use middle-range scores (4-6) and note uncertainty
