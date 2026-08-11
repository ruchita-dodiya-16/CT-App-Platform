## Authorization verification checklist

**Purpose:** Provide a systematic checklist to verify authorization implementation at each endpoint. Use this to ensure no authorization requirements are overlooked.

### Authentication verification

- [ ] Request handler declares authenticated session as a required dependency
- [ ] Authentication middleware/decorator is applied to the route
- [ ] Unauthenticated requests receive 401 response before any processing
- [ ] Token validation includes expiration, signature, and issuer checks
- [ ] Session state cannot be manipulated by client-side values

### Resource authorization verification

- [ ] Resource is fetched from data store using the provided identifier
- [ ] Authorization check occurs after fetch, before any data is returned or modified
- [ ] Authorization compares resource ownership/scope against authenticated caller identity
- [ ] Caller identity is derived from server-side session, not from request parameters
- [ ] Failed authorization returns 403 without revealing resource existence (or 404 for privacy)

### Query scoping verification

- [ ] Data queries include caller's scope as a filter condition (user_id, tenant_id, org_id)
- [ ] Scope filter is part of the query itself, not applied as post-fetch filtering
- [ ] Scope filter values cannot be overridden by request parameters
- [ ] Aggregate or list endpoints return only resources within caller's scope

### Role-based access verification

- [ ] Role check occurs after authentication confirmation
- [ ] Required roles are explicitly declared, not assumed from absence of restriction
- [ ] Admin or elevated access is intentional and documented in code
- [ ] Role elevation paths are protected against horizontal movement

### Cross-cutting verification

- [ ] Authorization pattern is consistent across similar endpoints
- [ ] Copied or templated endpoints carry forward all authorization logic
- [ ] Internal or service endpoints enforce equivalent authorization requirements
- [ ] Error handling does not leak authorization logic or resource existence

### Application to analysis

Read the actual implementation for each endpoint. Do not assume authorization exists based on:
- Naming conventions (e.g., "protected" or "secure" in route names)
- Framework defaults (verify the framework actually enforces what is expected)
- Similar endpoints (each endpoint must be individually verified)

Flag findings for any checklist item that fails verification.
