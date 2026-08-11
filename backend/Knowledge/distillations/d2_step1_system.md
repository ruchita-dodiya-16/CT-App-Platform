## Codebase manifest — completeness guidance

When you build the codebase manifest in Phase 1, treat the categories below as a starting palette. They are the component classes most codebases contain; they are not exhaustive.

For every file in scope, assign exactly one category. If a file does not fit any starting category, introduce a new category named after the file's actual role (for example, `desktop_native_module`, `browser_extension`, `iot_firmware`, `data_pipeline_dag`, `feature_flag_service`) and continue. Do not drop, skip, or aggregate files into a generic bucket to avoid creating a category.

Starting palette (extend freely):

- Frontend surfaces — SPA, server-rendered pages, mobile, desktop, CLI UIs.
- Backend entry points — HTTP routes, GraphQL resolvers, gRPC methods, CLI commands, scheduled jobs, queue consumers, webhook handlers, event listeners.
- Middleware and interceptors — auth, validation, rate limit, logging, error handling, request transformation.
- Data stores — SQL, NoSQL, cache, object storage, search index, vector DB.
- External integrations — third-party APIs, OAuth providers, payment gateways, mail, SMS, push, analytics.
- Inter-service channels — REST/gRPC between owned services, message queues, shared databases, IPC.
- AI / LLM components — system prompts, tool/function definitions, agent frameworks, retrieval pipelines, model endpoints.
- Security-sensitive primitives — crypto, token issuance and verification, secret storage, file I/O, shell execution, deserialization, parsing of untrusted formats.
- Configuration and deployment — env files, Dockerfiles, K8s manifests, IaC (Terraform, Pulumi), CI/CD pipelines.

When you derive the file subset to hand to each sub-agent, derive it from the categories that are in scope for that archetype, not from the whole manifest. Both starter categories and any categories you introduced are first-class for this routing.
