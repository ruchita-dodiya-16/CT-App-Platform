## Trust boundaries

**Purpose:** Identify where data crosses between different privilege or trust levels. Every trust boundary is a potential attack surface where security controls must be enforced.

### Boundary types to identify

**Network boundaries:**
- External internet to API gateway or load balancer
- API gateway to backend application services
- Backend services to databases, caches, and message queues
- Backend services to external third-party APIs
- Service-to-service communication within the architecture

**Process boundaries:**
- User browser to web server (HTTP requests/responses)
- Mobile application to backend API
- CLI tools to backend services
- Server process to child processes (shell execution, workers)
- Application to AI/LLM services or model endpoints

**Identity and privilege boundaries:**
- Unauthenticated to authenticated user
- Regular user to administrative user
- User A to User B (same privilege, different identity)
- Service identity to end-user identity
- Lower-privilege role to higher-privilege role

**Data state boundaries:**
- Untrusted input to validated/sanitized input
- Unsigned data to cryptographically signed data
- Plaintext to encrypted data
- External/third-party data to internally trusted data

### Verification at each boundary

For every boundary crossing identified, verify:

1. **Input validation:** Is data validated, sanitized, or normalized before crossing the boundary?
2. **Identity verification:** Is the caller's identity authenticated before the boundary crossing is permitted?
3. **Authorization check:** Is the caller authorized to perform this specific operation on this specific resource?
4. **Data integrity:** Is data integrity preserved across the boundary (signatures, checksums, encryption)?

Flag findings where any of these verifications are missing, incomplete, or bypassable at a trust boundary.

### Trust boundary map requirement

Build and maintain an explicit trust-boundary map in artifact metadata:
- Assign stable `boundary_id` and `boundary_type` for each boundary
- Record notable crossings and evidence for each boundary
- Reuse boundary identifiers in finding-level `trust_boundaries_crossed` for consistent traceability
