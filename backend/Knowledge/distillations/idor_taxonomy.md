## Authorization gap classification

**Purpose:** Detect missing or inadequate authorization checks when endpoints accept resource identifiers. Authorization gaps occur when the system verifies identity but not permission to access specific resources.

### Three-tier authorization model

Every endpoint handling resources must implement these tiers:

**Tier 1 — Authentication (Who is the caller?):**
- Endpoint requires a valid, unexpired authentication credential
- Unauthenticated requests are rejected before any resource operation
- Session/token validation occurs on every request, not cached indefinitely

**Tier 2 — Role authorization (What type of actions can this caller perform?):**
- Endpoint verifies caller has the appropriate role for this action type
- Role checks occur after authentication, before resource access
- Sensitive operations require elevated roles (admin, manager, etc.)

**Tier 3 — Resource authorization (Can this caller access this specific resource?):**
- Endpoint verifies caller has permission to the specific resource instance
- Ownership validation: resource belongs to the authenticated caller
- Scope filtering: data queries include caller's tenant/user/org identifier
- Relationship validation: caller has explicit grant or membership for the resource

### Gap classification

**By direction:**
- Horizontal: Same privilege level, different identity — User A accesses User B's resources
- Vertical: Lower privilege accesses higher privilege — Regular user performs admin actions

**By vector:**
- Direct: Resource identifier in URL path or query parameter
- Indirect: Resource identifier in request body or derived from other inputs
- Batch: Multiple resource identifiers in single request without per-item authorization
- Nested: Parent resource authorized but child/related resources not checked
- Implicit: Resource determined by server logic that can be manipulated

### Detection approach

For each endpoint accepting resource identifiers:
1. Identify which tier(s) of authorization are implemented
2. Verify authorization checks use server-derived caller identity, not client-supplied values
3. Verify authorization occurs before resource data is returned or modified
4. Check for consistency — similar endpoints should have consistent authorization patterns

Flag findings specifying which tier(s) are missing or incorrectly implemented.
