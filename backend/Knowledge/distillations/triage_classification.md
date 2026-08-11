## Triage classification

**Purpose:** Define precise criteria for classifying findings as True Positive (TP), False Positive (FP), or Accepted Risk (AR). Misclassifying a TP as FP is dangerous — it leaves a real vulnerability unfixed.

### Classification definitions

**True Positive (TP) — Valid vulnerability requiring remediation**

All of the following must be true:
- Vulnerability is reproducible (can demonstrate the issue exists)
- Vulnerable code is reachable (exists in active execution path)
- Exploitation is realistic (attacker can trigger it under plausible conditions)
- Security impact exists (affects confidentiality, integrity, or availability)

**False Positive (FP) — Finding does not represent a real vulnerability**

At least one of the following must be true AND provable:
- Not reproducible (code does not behave as scanner claimed)
- Not reachable (dead code, unused component, no execution path)
- Tool misinterpretation (scanner misunderstood the code pattern)
- Protected by existing controls (framework, middleware, or validation prevents exploitation)

**Accepted Risk (AR) — Valid vulnerability intentionally deferred**

All of the following must be true:
- Vulnerability is real and reproducible
- Risk is documented and acknowledged
- Mitigating controls reduce (but don't eliminate) risk
- Business or technical constraints prevent immediate fix
- Explicit approval exists for deferral

### Decision flow

```
Is the finding reproducible?
  NO → FALSE POSITIVE (evidence: cannot reproduce)
  YES ↓

Is the vulnerable component reachable in production?
  NO → FALSE POSITIVE (evidence: dead code / no execution path)
  YES ↓

Is exploitation realistically possible?
  NO → Evaluate controls
    Strong controls block it → FALSE POSITIVE (evidence: cite controls)
    Partial controls reduce it → ACCEPTED RISK (if business accepts)
  YES ↓

Is there business acceptance to defer the fix?
  YES → ACCEPTED RISK (document approval)
  NO → TRUE POSITIVE (fix required)
```

### Critical rules

1. **Default posture is PRESERVE** — classify as TP unless you can prove otherwise
2. **FP requires evidence** — you must cite specific code/controls that prove non-exploitability
3. **Uncertainty means keep** — if unsure, mark `needs_manual_review: true`, do NOT mark as FP
4. **No guessing** — do not assume protections exist without reading the code
