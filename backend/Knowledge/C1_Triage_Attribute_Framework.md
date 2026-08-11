# **C.1 – Triage Attribute Framework (Weighted Risk Scoring Model)**

**Objective**
Define a standardized triage attribute framework to evaluate and prioritize security findings using a weighted scoring model.

This framework enables:

- Consistent risk prioritization
- AI-driven decision making within the automated triage pipeline
- Context-aware triage beyond simple severity
- Integration with TP/FP/AR classification and CI/CD enforcement

**Overview**
Each finding is evaluated across 6 core attributes, with assigned weights contributing to a final risk score (0–10).

**Final Risk Score Formula**
Document: Exploitability (30%), Impact (25%), Business Context (20%), Compensating Controls (10%), Patch Availability (10%), Threat Intel (5%)

Risk=0.30E+0.25I+0.20B+0.10C+0.10P+0.05T

E  Exploitability
I  Impact
B  Business Context
C  Compensating Controls
P  Patch Availability
T  Threat Intelligence

**Attribute Definitions**

**Exploitability (Weight: 30%)**
Measures how easily an attacker can exploit the vulnerability.


| Score | Description                                   |
| ----- | --------------------------------------------- |
| 0–2   | Very hard to exploit                          |
| 3–5   | Requires specific conditions                  |
| 6–8   | Exploitable with moderate effort              |
| 9–10  | Easily exploitable (public exploit available) |


Key Factors:

- Attack complexity
- Required access level
- Availability of exploit tools

**Impact (Weight: 25%)**
Measures the potential damage if exploited.


| Score | Impact                          |
| ----- | ------------------------------- |
| 0–2   | Minimal impact                  |
| 3–5   | Limited data exposure           |
| 6–8   | Significant data/system impact  |
| 9–10  | Critical (full compromise, RCE) |


Key Factors:

- Data sensitivity
- Privilege escalation
- Service disruption

**Business Context (Weight: 20%)**
Evaluates importance of affected asset in business operations.


| Score | Context                       |
| ----- | ----------------------------- |
| 0–2   | Non-critical system           |
| 3–5   | Internal tool                 |
| 6–8   | Customer-facing system        |
| 9–10  | Revenue-critical / production |


Key Factors:

- Environment (prod vs dev)
- User exposure
- Business dependency

**Compensating Controls (Weight: 10%)**
Measures effectiveness of existing security controls.


| Score | Control Strength         |
| ----- | ------------------------ |
| 0–2   | Strong controls in place |
| 3–5   | Partial mitigation       |
| 6–8   | Weak controls            |
| 9–10  | No controls              |


Examples:

- WAF
- Input validation
- Authentication layers

**Patch Availability (Weight: 10%)**
Evaluates ease of remediation.


| Score | Patch Status             |
| ----- | ------------------------ |
| 0–2   | Patch readily available  |
| 3–5   | Patch exists but complex |
| 6–8   | No official patch        |
| 9–10  | Unknown or difficult fix |


**Threat Intelligence (Weight: 5%)**
Incorporates real-world threat data.


| Score | Threat Context              |
| ----- | --------------------------- |
| 0–2   | No known exploitation       |
| 3–5   | Theoretical risk            |
| 6–8   | Observed in limited attacks |
| 9–10  | Actively exploited in wild  |


Sources:

- CVE feeds
- Exploit DB

**Scoring Example  SQL Injection in production API**


| Attribute        | Score | Weight | Contribution |
| ---------------- | ----- | ------ | ------------ |
| Exploitability   | 9     | 30%    | 2.7          |
| Impact           | 9     | 25%    | 2.25         |
| Business Context | 8     | 20%    | 1.6          |
| Controls         | 7     | 10%    | 0.7          |
| Patch            | 2     | 10%    | 0.2          |
| Threat Intel     | 8     | 5%     | 0.4          |


Decision

- Classification: True Positive
- Action: Immediate Fix Required

**Risk Level Mapping**


| Score Range | Risk Level | Action                   |
| ----------- | ---------- | ------------------------ |
| 0 – 2.9     | Low        | Monitor                  |
| 3 – 5.9     | Medium     | Fix in backlog           |
| 6 – 7.9     | High       | Priority fix             |
| 8 – 10      | Critical   | Immediate action / block |
