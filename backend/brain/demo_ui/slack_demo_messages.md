# Context Brain Demo Slack Messages

Paste these messages into the connected Slack channel after the GitHub PRs are open.
They reference real PR URLs naturally, without any explicit `change-id` markers.

## Message 1: Architecture Decision

```text
For the eNote encryption work in https://github.com/jimil-ct/brain-demo-platform/pull/2, I want us to use envelope encryption with AES-256-GCM and keep key rotation metadata visible in the service layer. The main decision is that decrypt should verify the plaintext SHA-256 after AES-GCM succeeds, so Context Brain can later explain both confidentiality and integrity evidence for the same change.
```

## Message 2: Security Review

```text
While reviewing the encryption PR https://github.com/jimil-ct/brain-demo-platform/pull/2, I noticed our signing helper story needs to be explicit about SHA-256 and replay windows. The follow-up fix is https://github.com/jimil-ct/brain-demo-platform/pull/3. This gives us a clean demo path: Brain should connect the feature PR, the security fix PR, and the discussion that explains why the decision changed.
```

## Message 3: Compliance Controls

```text
For audit readiness, the encryption endpoint needs both request throttling and append-only audit records. That is the purpose of https://github.com/jimil-ct/brain-demo-platform/pull/4. In the demo, this should answer "how did past data help future decisions?" because the first encryption PR created the need for follow-up controls around auditability and abuse prevention.
```

## Message 4: Human Review Prompt

```text
Before merging the encryption-related PRs, can someone confirm that security-sensitive files under src/enote/ have human review and policy evidence? I want the Context Brain graph to show GitHub PRs, Slack rationale, governance policies, and compliance coverage together.
```

## Message 5: Stakeholder Q&A Setup

```text
Demo question to ask Context Brain: "Which security-related PRs touched eNote encryption or signing code, what policies applied, and where is the human review evidence?" The answer should cite https://github.com/jimil-ct/brain-demo-platform/pull/2, https://github.com/jimil-ct/brain-demo-platform/pull/3, and https://github.com/jimil-ct/brain-demo-platform/pull/4.
```
