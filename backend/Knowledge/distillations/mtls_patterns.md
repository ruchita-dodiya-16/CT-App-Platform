## Transport security verification

**Purpose:** Verify that network communication uses properly configured transport security. Improper TLS configuration allows traffic interception, credential theft, and man-in-the-middle attacks.

### Security requirements

**Certificate validation:**
- TLS connections verify server certificates against trusted certificate authorities
- Certificate validation is not disabled (no verify=False, InsecureSkipVerify, or equivalent)
- Certificate chain is validated, not just the leaf certificate
- Expired or revoked certificates are rejected

**Hostname verification:**
- Client verifies server certificate matches expected hostname or service name
- Hostname verification is not disabled
- Wildcard certificates are used appropriately (not overly broad)
- Subject Alternative Names (SAN) are validated

**Mutual TLS (mTLS):**
- For service-to-service communication, both parties present certificates
- Server verifies client certificate, not just client verifying server
- Client certificates are issued per-service, not shared
- Certificate-based identity is used for authorization decisions

**Protocol and cipher configuration:**
- Minimum TLS version is 1.2 or higher
- Weak cipher suites are disabled (RC4, DES, export ciphers)
- Perfect forward secrecy is enabled where possible
- Certificate key size meets current standards (RSA 2048+, ECDSA 256+)

**Certificate lifecycle:**
- Certificates have appropriate validity periods (not decades)
- Certificate rotation mechanism exists
- Revocation checking is enabled (CRL or OCSP)
- Private keys are securely stored and not committed to repositories

### Detection approach

1. **Find TLS configuration:** Locate all HTTP client, server, and connection configurations
2. **Check validation settings:** Look for disabled certificate or hostname verification
3. **Check protocol settings:** Verify minimum TLS version and cipher configuration
4. **Check mTLS implementation:** Verify mutual authentication where required
5. **Check certificate storage:** Ensure private keys are not in source control

### Flag criteria

Flag findings when:
- Certificate validation is disabled or bypassable
- Plaintext HTTP is used for sensitive data transmission
- TLS configuration allows outdated protocols (SSL, TLS 1.0/1.1) or weak ciphers
- mTLS is required by architecture but not enforced
- Private keys or certificates are committed to source control
