## Business logic verification checklist

**Purpose:** Provide systematic verification points for business logic security. Use this checklist to ensure workflow constraints are properly enforced.

### Concurrency protection checklist

- [ ] State-modifying operations are wrapped in database transactions
- [ ] Transactions use appropriate isolation level for the operation
- [ ] Optimistic locking (version fields) or pessimistic locking is used where needed
- [ ] Check-and-modify operations use atomic database operations or locks
- [ ] Shared resources have explicit concurrency handling, not implicit assumptions
- [ ] Race condition scenarios are considered in code comments or documentation

### Sequence enforcement checklist

- [ ] Each workflow step queries current state from database before proceeding
- [ ] Missing or incomplete prerequisites cause request rejection
- [ ] State validation uses server-side data, not client-provided status values
- [ ] Direct endpoint access without completing prior steps is rejected
- [ ] Step completion is recorded server-side before allowing next step
- [ ] Timeout or expiration is enforced for incomplete workflows

### State transition checklist

- [ ] Valid state transitions are explicitly defined (whitelist approach)
- [ ] Current state is verified before transition is applied
- [ ] Invalid transition attempts return appropriate error responses
- [ ] Terminal states (completed, cancelled, deleted) block further transitions
- [ ] State cannot be directly overwritten to arbitrary values
- [ ] Audit trail captures state changes with timestamps and actor

### Replay prevention checklist

- [ ] Sensitive operations accept and track idempotency keys
- [ ] Duplicate requests with same key return cached result, not re-execute
- [ ] Time-sensitive tokens include expiration that is enforced
- [ ] Nonces or one-time codes are marked used immediately upon first use
- [ ] Request signatures or timestamps prevent replay of old requests
- [ ] Webhook or callback handlers verify delivery is not duplicated

### Numeric integrity checklist

- [ ] Quantities and counts are validated as positive integers
- [ ] Amounts and prices are validated for reasonable range
- [ ] Calculations are performed server-side from trusted values
- [ ] Integer overflow and underflow are prevented or handled
- [ ] Division operations handle zero divisor
- [ ] Floating point precision is appropriate for financial calculations

### Authority-field integrity checklist

- [ ] Privilege-bearing fields (role, approval, priority, limits) are not accepted directly from untrusted clients
- [ ] Sensitive state fields are validated against server-side policy and current actor authorization
- [ ] Registration/profile/update endpoints cannot self-assign elevated privileges
- [ ] Queue/order/business-priority decisions cannot be manipulated by unauthorized actors
- [ ] Server-side canonical state is used for authorization and workflow decisions
- [ ] Changes to authority fields are audited with actor and reason

### Application to analysis

Read the actual implementation to verify each checklist item. Do not assume protection exists based on naming, framework features, or similar code patterns. Each workflow must be individually verified.

Flag findings for any checklist item that fails verification.
