## Container and infrastructure threat detection

**Purpose:** When you encounter Dockerfiles, docker-compose files, or Kubernetes manifests, shift analysis to the specific misconfigurations that create exploitable exposure. Read these files the same way you read application code — every directive is a security decision.

---

### How to find these files
Glob for: `Dockerfile*`, `docker-compose*.yml`, `*.yaml` in `k8s/`, `helm/`, `deploy/`, `.github/workflows/`, `infra/`, `manifests/`. Also check repo roots for standalone `deployment.yaml`, `values.yaml`.

---

### Docker — what to detect

**Running as root**
If `Dockerfile` has no `USER` instruction, or has `USER root` / `USER 0`, the container runs as root — privilege escalation TP. In multi-stage builds, only the last `FROM` stage matters at runtime.

**Secrets baked into image layers**
`ENV SECRET=hardcoded_value` or `ARG DB_PASS=default` used in a `RUN` step commits the secret into the image layer history. TP. Safe pattern is `ENV SECRET=` (empty) with runtime injection — not a TP.

**Privileged mode**
`privileged: true` in `docker-compose.yml` or any K8s `securityContext` gives the container full host kernel access — critical misconfiguration TP for any application container.

**Debug or database ports exposed externally**
`ports: "5432:5432"`, `"6379:6379"`, `"27017:27017"` or Node.js debug port `"9229:9229"` published to `0.0.0.0` in a file that appears to be a production config — exposure TP.

**Base image on `latest` tag**
`FROM node:latest`, `FROM python:latest` — supply-chain risk; flag as medium. A pinned version (`node:20.12-alpine`) or digest is safe.

**No read-only filesystem**
Missing `read_only: true` (compose) or `readOnlyRootFilesystem: true` (K8s) on application containers — flag as medium. Attacker who gains code execution can write payloads without it.

---

### Kubernetes — what to detect

**Container runs as root**
`securityContext` missing or has `runAsNonRoot: false` / `runAsUser: 0` — TP. Check both pod-level and container-level `securityContext`.

**Privilege escalation allowed**
`allowPrivilegeEscalation` missing or `true` — TP. Should be `false` on every application container.

**No NetworkPolicy**
If a namespace containing databases, secret stores, or internal APIs has no `NetworkPolicy` resource, all pods can communicate freely — lateral movement TP. An empty `NetworkPolicy` (no ingress/egress) is a deny-all and is safe.

**Wildcard RBAC grants**
`verbs: ["*"]` on `resources: ["*"]`, or any `ClusterRoleBinding` that attaches a workload `ServiceAccount` to `cluster-admin` — critical privilege escalation TP.

**Secrets committed to git as plain YAML**
`kind: Secret` files in the repository contain base64-encoded values — TP. Base64 is not encryption. Safe patterns are `SealedSecret`, `ExternalSecret`, or Vault references — these do not expose the actual value.

**Actuator / admin endpoints exposed via Ingress**
K8s `Ingress` or `Service` of type `LoadBalancer` routing to management ports (Spring Actuator `/actuator`, Prometheus `/metrics`, pprof `/debug/pprof`) without auth middleware — info disclosure / RCE TP.

**`automountServiceAccountToken: true` on pods that don't need API access**
Default is `true` — every pod gets a token that can call the K8s API. For application pods that do not interact with the cluster API, this is an unnecessary credential. Flag as medium.

---

### Cross-cutting rules

1. **Dev vs prod configs:** `docker-compose.yml` with relaxed settings is only a TP if it is also referenced from CI/CD pipelines or deployment scripts for production. Read the pipeline files before classifying.
2. **Multi-stage Dockerfiles:** Build-stage security context does not carry to runtime. Always assess the last `FROM` stage.
3. **Helm charts:** Assess both `values.yaml` defaults and any environment-specific override files (`values-prod.yaml`). A secure default overridden in production is still a TP.
4. **Missing check ≠ TP when manifest not found:** If a Dockerfile exists but no K8s manifests were found, flag infra gaps as `needs_manual_review` rather than asserting TP for K8s-specific controls.
