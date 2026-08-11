# ADR-014: Verify is advisory, not enforcing

Status: Accepted (V1 addendum)

## Context

`POST /changes/{id}/verify` (addendum §1) returns a verdict (`approve` /
`warn` / `block`) for a proposed agent action. It would be tempting to also
have the Brain refuse PR merges, block deploys, or override CI. That couples
the V1 ship to GitHub Checks API integration, ADO branch policies, and a
dozen other enforcement surfaces — and it makes the Brain a single point of
failure for customer deploy pipelines.

## Decision

- Brain is **advisory**. `POST /changes/{id}/verify` returns a verdict;
  Brain does not refuse merges or block deploys.
- Enforcement lives in the customer's CI / agent host (GitHub Checks API,
  ADO branch policies, custom agent gating).
- `VerificationAtom` is the only persisted artifact. Consumers may choose
  to enforce based on the verdict, but Brain itself never does.
- Rate limit per `(org_id, agent_id)` reusing the existing limiter.

## Consequences

- Brain stays a substrate, not a control plane.
- Customers pick their enforcement surface.
- V1 ships without a GitHub Checks API integration.

## Alternatives considered

- Refuse merges directly via Checks API: rejected — couples ship to a
  customer-specific deployment surface.
