## Authorization context propagation

**Purpose:** Verify that when a service acts on behalf of a user, the user's identity and authorization context flows through the entire service chain. Without context propagation, intermediate services may grant broader access than the user is authorized for.

### The confused deputy problem

When Service A receives a user request and calls Service B:
- Service A authenticates the user and knows their identity
- Service A calls Service B using Service A's own credentials
- Service B sees Service A as the caller, not the original user
- Service B grants access based on Service A's permissions, not the user's permissions
- Result: User may access resources they shouldn't through Service A acting as a proxy

### Security requirements

**Identity preservation:**
- Original user's identity is available to all services in the call chain
- User context is not dropped or replaced at service boundaries
- Each service can determine who the original requester is

**Per-hop authorization:**
- Each service independently verifies user authorization for the requested operation
- Services do not blindly trust upstream services' authorization decisions
- Authorization is enforced at the service closest to the data/resource

**Context integrity:**
- User context cannot be forged by intermediate services
- Context is cryptographically protected (signed tokens, secure headers)
- Services validate context authenticity before trusting it

**Scope limitation:**
- Downstream calls are scoped to what the original user can access
- Service-level credentials do not grant broader access than user should have
- Service permissions are additive to user permissions, not a bypass

### Detection approach

1. **Trace request flows:** Follow requests from external entry point through all service calls
2. **Check context forwarding:** At each service boundary, verify user identity is forwarded
3. **Check authorization points:** Verify each service uses user identity for authorization decisions
4. **Check credential scope:** Verify service credentials cannot bypass user-level restrictions

### Flag criteria

Flag findings when:
- User identity is dropped at service boundaries (only service identity remains)
- Downstream services authorize based on calling service, not original user
- Service credentials grant access to resources the user should not access
- User context can be forged or manipulated by intermediate services
