## Service mesh configuration

**Purpose:** When a service mesh is deployed, verify that security policies are correctly configured. A misconfigured mesh provides false confidence while leaving services vulnerable.

### Security capabilities of service mesh

- Transparent mutual TLS (mTLS) between services
- Service-to-service authorization policies
- Traffic encryption without application changes
- Egress traffic control and monitoring

### Configuration requirements

**Encryption enforcement:**
- mTLS mode is set to STRICT, not PERMISSIVE
- PERMISSIVE mode allows plaintext alongside encrypted traffic, enabling downgrade attacks
- All services within the mesh communicate over encrypted channels

**Egress policy:**
- Outbound traffic is restricted to explicitly allowed destinations
- Wildcard or ALLOW_ANY egress policies are not used in production
- Unrestricted egress enables SSRF exploitation and data exfiltration

**Traffic enforcement:**
- All application traffic routes through the mesh sidecar proxy
- Containers cannot bypass the sidecar to reach the network directly
- iptables or CNI rules enforce traffic interception

**Service authorization:**
- Policies define which services can communicate with which endpoints
- Policies specify allowed HTTP methods and paths where applicable
- Default-deny policies are preferred over default-allow
- Policies follow principle of least privilege

### Detection approach

1. **Locate mesh configuration:** Find Istio, Linkerd, or Consul policy files
2. **Check mTLS settings:** Verify mode is STRICT across all namespaces and services
3. **Check egress policies:** Look for wildcards, ALLOW_ANY, or missing restrictions
4. **Check authorization policies:** Verify service-to-service access is explicitly defined
5. **Check injection settings:** Verify sidecar injection is mandatory, not optional

### Flag criteria

Flag findings when:
- mTLS is set to PERMISSIVE instead of STRICT
- Egress policies allow unrestricted outbound traffic
- Sidecar injection can be bypassed or is optional
- Service authorization policies are missing or overly permissive
- Default-allow policies are used instead of default-deny
