## Inter-service authentication

**Purpose:** Verify that communication between services requires authentication. Internal network location does not imply trust — a compromised or malicious service should not gain unauthorized access to other services.

### Security requirements

**Service identity authentication:**
- Every service authenticates itself when calling other services
- Service identity is cryptographically verifiable (certificates, signed tokens)
- Service credentials are unique per service, not shared across services

**Mutual authentication:**
- Both caller and callee verify each other's identity
- Callee rejects requests from unknown or unauthorized services
- One-way authentication (callee trusts all internal callers) is insufficient

**Credential security:**
- Service credentials have limited validity and are rotated regularly
- Credentials are not hardcoded in source code or committed to repositories
- Credentials are injected at runtime from secure storage (secrets manager, vault)

**Network assumptions:**
- Internal endpoints require authentication regardless of network perimeter
- Network segmentation is defense-in-depth, not the primary security control
- Traffic between services is encrypted (TLS/mTLS)

### Detection approach

1. **Identify service boundaries:** Map all service-to-service communication paths from architecture and code
2. **Check caller authentication:** For each outbound call, verify authentication credentials are attached
3. **Check callee validation:** For each receiving endpoint, verify authentication is validated before processing
4. **Check bypass paths:** Verify authentication cannot be bypassed by omitting credentials or headers
5. **Check credential storage:** Search for hardcoded tokens, passwords, or keys in source and config

### Flag criteria

Flag findings when:
- Internal endpoints accept requests without authentication validation
- Service credentials are static, hardcoded, or long-lived without rotation
- Authentication can be bypassed by omitting expected headers or tokens
- Mutual authentication is expected but only one-way is implemented
