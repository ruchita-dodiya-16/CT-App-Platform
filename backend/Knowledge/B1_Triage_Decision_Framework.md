# **B.1 – Triage Decision Framework (TP / FP / AR)**

**Objective**
Define a standardized triage and validation framework to classify security findings into:

* True Positive (TP)
* False Positive (FP)
* Accepted Risk (AR)

This framework ensures:

* Consistent decision-making
* Reduced noise for developers
* Accurate prioritization for remediation
* Alignment with an AI-assisted risk engine and DevSecOps workflows

**Scope**
This framework applies to findings from:

* SAST (code vulnerabilities)
* SCA (dependency vulnerabilities)
* DAST (runtime vulnerabilities)
* CI/CD security checks
* Runtime configuration analysis

**Classification Categories**

**True Positive (TP)**
A valid, exploitable vulnerability that exists in the system and requires remediation.

**Criteria:**

* Vulnerability is reproducible
* Exists in active code path / reachable component
* Exploitable under realistic conditions
* Impacts security (confidentiality, integrity, availability)

**False Positive (FP)**
A finding that is incorrect, non-exploitable, or not applicable.

**Criteria:**

* Not reproducible
* Occurs in dead code / unused component
* Tool misinterpretation
* Protected by existing controls

**Accepted Risk (AR)**
A valid vulnerability that is intentionally accepted due to business or technical constraints.

**Criteria:**

* Risk is known and documented
* Mitigating controls exist
* Fix is not feasible immediately
* Business justification approved

**Decision Tree (Triage Flow)**

```
START
  ↓
Is the finding reproducible?
  ↓
  NO → FALSE POSITIVE (FP)
  YES
  ↓
Is the vulnerable component reachable?
  ↓
  NO → FALSE POSITIVE (FP)
  YES
  ↓
Is exploitation realistically possible?
  ↓
  NO → ACCEPTED RISK (AR) or FP (based on context)
  YES
  ↓
Is there a business or technical reason to defer fix?
  ↓
  YES → ACCEPTED RISK (AR)
  NO → TRUE POSITIVE (TP)
```

**Validation Methodology**

**Step 1 – Reproducibility Check**

* Attempt to reproduce the issue:
  * Run exploit scenario
  * Validate input/output behavior

**Step 2 – Reachability Analysis**

* Check if:
  * Code is executed in runtime
  * Dependency is actually used
  * Endpoint is accessible

**Step 3 – Exploitability Assessment**

* Evaluate:
  * Required attacker access
  * Complexity of exploit
  * Preconditions

**Step 4 – Impact Analysis**

* Determine:
  * Data exposure
  * Privilege escalation
  * Service disruption

**Step 5 – Business Context Evaluation**

* Check:
  * Environment (dev vs production)
  * Asset criticality
  * Compensating controls

**Examples**

**SAST Example \- SQL Injection in API**

* Input directly concatenated
* Endpoint publicly accessible

✅ Classification: True Positive (TP)

**SCA Example \- Vulnerable library (lodash)**

* Version vulnerable
* Function not used in code

❌ Classification: **False Positive (FP)**

**DAST Example \- XSS in staging environment**

* Valid vulnerability
* Only accessible internally

⚠️ Classification: **Accepted Risk (AR)**

**CI/CD Example \- CI/CD Example**

* Valid risk
* Only used in internal pipeline
* Low impact

⚠️ Classification: **Accepted Risk (AR)**

**Triage Matrix**

| Criteria | TP | FP | AR |
| ----- | ----- | ----- | ----- |
| **Reproducible** | **Yes** | **No** | **Yes** |
| **Reachable** | **Yes** | **No** | **Yes** |
| **Exploitable** | **Yes** | **No** | **Limited** |
| **Business Acceptance** | **No** | **N/A** | **Yes** |

**Integration with triage pipeline architecture**

**Flow Integration**

```
Findings (SAST/SCA/DAST/CI-CD)
        ↓
Triage Engine (TP/FP/AR Classification)
        ↓
AI Risk Engine
        ↓
Policy Engine
        ↓
Actions:
  - Fix Required (TP)
  - Ignore (FP)
  - Monitor (AR)
```

**AI-Assisted Triage**

An AI-assisted triage layer can enhance triage by:

* Auto-classifying findings
* Suggesting TP/FP/AR labels
* Providing reasoning:
  * “Not reachable in runtime → FP”
  * “Used in auth module → TP”
