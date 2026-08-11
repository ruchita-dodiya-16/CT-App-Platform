# **Microservices Security Guide**

## **1\. Overview**

Transitioning from a monolithic architecture to microservices expands the attack surface. In a monolithic application, internal components communicate via in-memory function calls. In a microservices environment, these communications happen over a network, introducing risks such as packet sniffing, unauthorized service access, and complex access control challenges.

This guide documents critical microservices vulnerability domains:

1. Inter-Service Authentication
2. Authorization Context Loss
3. Server-Side Request Forgery (SSRF)
4. Service Mesh Security

## **2\. Inter-Service Authentication**

### **The Vulnerability: Implicit Trust Networks**

In early microservice transitions, a common anti-pattern is securing the external API Gateway but treating the internal network as implicitly trusted. If an attacker breaches a single low-privileged service, they can call high-privileged internal services (e.g., an internal billing API or user database) without supplying credentials.

### **Secure Architecture & Mitigations**

* **Zero Trust Network:** Assume the internal network is routinely compromised. Every service must authenticate every request, regardless of whether it originates internally or externally.
* **Mutual TLS (mTLS):** Require mTLS for all service-to-service communication. This ensures that:
  1. Traffic is encrypted in transit preventing internal sniffing.
  2. Both the client service and server service cryptographically verify each other's identities.
* **SPIFFE/SPIRE:** Utilize the Secure Production Identity Framework for Everyone (SPIFFE) to dynamically issue short-lived cryptographic identities (x509 certificates) to workloads, avoiding easily-stolen, long-lived API keys.

## **3\. Authorization Context Loss (The Confused Deputy)**

### **The Vulnerability**

When a user makes a request, "Service A" authenticates them. However, when "Service A" needs to call "Service B" to fulfill the request, it often makes the call using its own *service identity* and drops the original user's identity. If "Service A" acts purely on behalf of the user but "Service B" grants it blanket backend access, "Service B" cannot enforce user-level authorization. This can lead to IDOR or privilege escalation if the attacker manipulates Service A into fetching data belonging to another user.

### **Secure Architecture & Mitigations**

* **Identity Propagation:** Ensure the original user's identity (context) flows through the entire microservice chain, not just the edge proxy.
* **Token Forwarding:** Forward the user's JSON Web Token (JWT) from the API gateway down to the downstream services, allowing each service to validate the user's role and permissions independently.
* **OAuth 2.0 Token Exchange (RFC 8693):** If services shouldn't see the original frontend JWT, use a Token Exchange flow where Service A exchanges the user's token for a tightly-scoped, downstream token specifically meant for Service B.

##

## **4\. Server-Side Request Forgery (SSRF) in Microservices**

### **The Vulnerability**

SSRF occurs when an attacker can control a URL that a server-side application fetches. In a microservices architecture, the impact of SSRF is magnified because internal networks often contain sensitive APIs without strong authentication (relying on the implicit trust discussed in section 2). A classic vector is forcing an external-facing PDF-generator microservice to fetch data from cloud metadata endpoints (e.g., http://169.254.169.254/latest/meta-data/) to steal IAM credentials, or using it to scan Kubernetes internal APIs.

### **Secure Architecture & Mitigations**

* **Strict Input Validation:** Validate URLs against a strict allowlist. Do not allow user input to directly construct URLs for outbound HTTP requests.
* **Egress Filtering:** Implement strict network egress rules. A microservice should only be allowed to communicate with explicitly approved external domains and internal IP ranges.
* **Disable Unused Protocols:** Ensure backend HTTP parsing libraries cannot resolve file://, gopher://, or dict:// schemas.

## **5\. Service Mesh Security**

### **Overview**

A Service Mesh (e.g., Istio, Linkerd, Consul) abstracts internal network complexity by deploying a "sidecar" proxy alongside every microservice container. The sidecar manages and intercepts all inbound and outbound traffic for the microservice.

### **How it Solves Microservice Vulnerabilities**

* **Transparent mTLS:** The service mesh can automatically upgrade plain-text internal traffic to mTLS without changing a single line of application code.
* **Service-to-Service RBAC:** You can define policies directly in the mesh orchestrator (e.g., "The User-Service can only perform GET requests to the Database-Proxy").
* **Egress Control / Zero Trust:** The mesh can block all outbound internet traffic by default and require explicit allowlists, mitigating SSRF data exfiltration.

### **Vulnerabilities to Avoid**

* **Misconfigured Egress Policies:** A service mesh is only as secure as its policies. Running an ALLOW\_ANY egress policy negates SSRF protections entirely.
* **Sidecar Bypass:** Ensure iptables or Container Network Interfaces (CNI) strictly enforce that *all* traffic must route through the sidecar proxy. If a container process can bypass the proxy to reach the network directly, the mesh's security is void.
