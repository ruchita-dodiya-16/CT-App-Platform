## Server-side request verification

**Purpose:** Verify that when the server makes HTTP requests based on user input, it cannot be manipulated to access unintended destinations. SSRF allows attackers to use the server as a proxy to reach internal systems, cloud metadata, or external targets.

### High-value SSRF targets

**Cloud metadata services:**
- AWS: 169.254.169.254, fd00:ec2::254
- GCP: metadata.google.internal, 169.254.169.254
- Azure: 169.254.169.254
- Digital Ocean, Oracle, Alibaba: 169.254.169.254

**Internal infrastructure:**
- Kubernetes API: kubernetes.default.svc, 10.0.0.1
- Internal services: localhost, 127.0.0.1, internal hostnames
- Databases: common ports 3306, 5432, 27017, 6379
- Message queues, caches, search engines on internal network

**Internal network ranges:**
- 127.0.0.0/8 (loopback)
- 10.0.0.0/8 (private)
- 172.16.0.0/12 (private)
- 192.168.0.0/16 (private)
- 169.254.0.0/16 (link-local, metadata)

### Verification requirements

**URL validation:**
- User-influenced URLs are validated against allowlist of permitted domains
- Allowlist uses exact domain matching, not substring or regex that can be bypassed
- URL parsing handles edge cases (credentials in URL, special characters, encoding)

**Protocol restriction:**
- Only intended protocols are permitted (typically https://)
- file://, gopher://, dict://, ftp://, and other schemes are blocked
- Protocol validation is case-insensitive

**Network restriction:**
- Requests to internal/private IP ranges are blocked
- Cloud metadata IP addresses are explicitly blocked
- DNS resolution is validated (resolved IP checked, not just hostname)
- IPv6 equivalents of internal addresses are blocked

**Redirect handling:**
- HTTP redirects do not bypass validation
- Redirect targets are validated against same rules as original URL
- Maximum redirect count is enforced
- Redirect to different protocol or internal host is blocked

### Detection approach

1. **Identify request initiation:** Find all code that makes outbound HTTP requests
2. **Trace URL source:** Determine if URL or any URL component comes from user input
3. **Check validation:** Verify URL is validated before request is made
4. **Check bypass vectors:** Test for encoding, redirects, DNS rebinding, parser differentials

### Flag criteria

Flag findings when user-controlled input can influence outbound request destination without adequate validation against internal and metadata targets.
