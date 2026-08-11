## Business logic verification

**Purpose:** Verify that business workflows enforce their intended constraints and cannot be manipulated to achieve unintended outcomes. Business logic flaws are often missed by automated scanners because they require understanding the application's intended behavior.

### Race condition verification

**What to check:**
- Operations that read, modify, and write shared state (balances, inventory, quotas, counters)
- Concurrent requests to the same resource or operation
- Time-of-check to time-of-use (TOCTOU) gaps

**Verification points:**
- State modifications use database transactions, locks, or atomic operations
- Check-and-modify sequences are atomic, not separate read and write queries
- Concurrent request handling is explicitly addressed (not assumed safe)
- Critical sections are protected against parallel execution

**Flag when:** Read-then-write patterns exist without synchronization mechanisms

### Workflow sequence verification

**What to check:**
- Multi-step processes (checkout, registration, approval, onboarding)
- Step dependencies and prerequisites
- Server-side vs client-side enforcement

**Verification points:**
- Each step validates that all prerequisite steps are complete
- Step validation queries server-side state, not client assertions
- Steps cannot be skipped by directly calling later endpoints
- Steps cannot be executed out of required order

**Flag when:** Endpoints can be called without completing prerequisite steps

### State transition verification

**What to check:**
- Entities with defined lifecycle states (orders, tickets, subscriptions, accounts)
- Allowed transitions between states
- Terminal states that should not transition further

**Verification points:**
- State changes validate current state before applying transition
- Invalid transitions are rejected (e.g., cannot cancel after delivery)
- Terminal states cannot transition to operational states
- State values cannot be directly set to arbitrary values

**Flag when:** Endpoints allow invalid state transitions

### Authority-field trust verification

**What to check:**
- Business-critical authority fields passed from clients (role, priority, approval status, discount level, limits, flags controlling privileged behavior)
- Registration/update flows that can set privilege-bearing attributes
- Workflow decisions made from client-provided state values

**Verification points:**
- Server derives or validates authority fields from trusted policy/state, not raw client input
- Sensitive fields are allowlisted and immutable where appropriate
- Privilege-bearing attributes cannot be elevated by self-service API calls
- Business priority/queue/limit fields require server-side authorization

**Flag when:** Client-controlled fields can alter privilege, ordering, or policy outcomes without server-side authorization checks

### Idempotency and replay verification

**What to check:**
- Operations that should execute exactly once (payments, credits, notifications)
- Token or nonce handling
- Request deduplication mechanisms

**Verification points:**
- Sensitive operations track request identifiers or idempotency keys
- Duplicate requests are detected and handled appropriately
- Time-based tokens expire and cannot be reused
- Replay of captured requests does not cause duplicate effects

**Flag when:** Operations can be replayed for unintended duplicate effects
