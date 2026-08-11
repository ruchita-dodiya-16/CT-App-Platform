# **B.2 – Triage Decision Tree (TP / FP / AR)**

**Objective**
Create a visual decision tree to standardize triage of security findings into:

* True Positive (TP)
* False Positive (FP)
* Accepted Risk (AR)

This ensures:

* Consistency across teams
* Faster triage decisions
* Easy integration into automated triage pipelines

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
