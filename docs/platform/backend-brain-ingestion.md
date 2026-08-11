---
title: Backend to Brain Ingestion
tags: [platform, brain, ingestion, security, jwt, mtls, celery, webhooks, hmac]
---

# Backend to Brain Ingestion

## Ownership boundary

`backend/` remains the system of record for:

- user and organization facing integration setup
- OAuth, app-install, webhook verification, and provider credential lifecycle
- provider-specific connectivity, sync, and operational status
- product-facing actions that depend on those integrations

`brain/` owns:

- intake of backend-originated integration events through a versioned service contract
- extractor routing, normalization, and conversion into Brain-usable artifacts
- downstream knowledge-oriented use cases such as context assembly, graph updates, analysis, and future intelligence pipelines

This split keeps provider auth and tenant UX in `backend`, while keeping ingestion-to-knowledge concerns in `brain`.

## Preferred communication model

Preferred long term model: hybrid with async-first delivery.

- Async data plane: `backend` emits integration events durably and `brain` consumes them idempotently.
- Sync control/read plane: `brain` exposes authenticated APIs for health, replay, backfill control, and future read/query surfaces.

Why this fits the repo:

- `backend` already runs Celery, RabbitMQ, retries, and webhook normalization.
- `brain` does not yet run a public ingest surface or a bus consumer stack.
- The current implementation ships a transactional outbox plus authenticated HTTP delivery now, while preserving a clean upgrade path to an event bus later without changing the contract.

## Contract

Source of truth: `contracts/brain_ingest/ingest.v1.schema.json`

- envelope version: `ingest.v1`
- tenant key: `org_id`
- producer identity: `producer`
- event identity: `event_id`
- idempotency key: deterministic per normalized source event
- event body: provider-normalized metadata plus raw payload

`backend` and `brain` each validate the contract in their own service-local models so the services stay independently deployable.

## Implemented flow

1. `backend` receives and verifies provider webhooks in `backend/api/v1/routes/plugins.py`.
2. `backend` persists `WebhookEvent` as before.
3. In the same write transaction, `backend` creates a durable `brain_outbox_events` row when `BRAIN_INGEST_ENABLED=true`.
4. Celery beat scans due outbox rows and fans them out to delivery tasks on the `brain_bridge` queue.
5. Delivery tasks attach a short-lived service JWT, sign the request with HMAC, and POST the versioned envelope to `brain-api`.
6. `brain-api` validates the service JWT, enforces the required ingest role, verifies the producer allowlist and HMAC signature, validates the schema, applies idempotency, resolves an extractor route, and stores a normalized Brain artifact candidate in `brain_raw_events`.

**Change ID relay** (2026-05-23): GitHub and replayed SCM events receive a stable `change_id` in the envelope so duplicate deliveries and webhook retries correlate to the same change node. Enqueue failures from the ingest handler propagate as errors instead of being swallowed.

**Topic relay**: When `BRAIN_INGEST_TOPIC_RELAY_ENABLED=true` (brain-api default), accepted ingest events can be relayed to Redpanda topics for stream processing.

Current extractor routing is intentionally small and additive:

- GitHub PR and commit events -> `github_extractor`
- Azure DevOps PR and commit events -> `azure_devops_extractor`
- Slack message events -> `slack_extractor`
- IDE-originated activity -> `ide_extractor`
- everything else -> `generic_connector`

The stored `normalized_artifact` is the bridge artifact for future extractor, graph, and context pipelines.

## Reliability and auditability

- producer durability: transactional outbox in `backend`
- delivery semantics: at-least-once
- consumer safety: idempotent on `(org_id, idempotency_key)`
- retry handling: exponential retry with dead-letter terminal state in `brain_outbox_events`
- audit trail:
  - source `WebhookEvent` in `backend`
  - delivery ledger in `brain_outbox_events`
  - Brain intake ledger in `brain_raw_events`

## Security model

Backend-to-brain ingestion uses layered service-to-service controls:

- TLS encrypts traffic between services.
- mTLS authenticates the calling service at the transport layer when `BRAIN_INGEST_TLS_ENABLED=true`.
- JWT identifies the backend service principal and enables RBAC through the `brain:ingest:write` role.
- HMAC request signing binds `X-Brain-Timestamp`, `X-Brain-Content-SHA256`, `X-Brain-Producer`, and the body to protect integrity and replay resistance.
- Producer allowlisting via `BRAIN_INGEST_ALLOWED_PRODUCERS` still applies independently of JWT identity.
- HMAC shared secrets rotate with overlap support (`CURRENT` + `NEXT`).
- least-privilege network exposure: `brain-api` should not be public unless intentionally fronted by an authenticated ingress
- tenant isolation on every stored record through `org_id`

Provider-specific webhook authentication remains owned by `backend`.

### Backend environment

!!! tip "Local and development"

    Defaults keep HTTP delivery simple while still sending a dev-only HS256 service JWT.

```powershell
BRAIN_INGEST_ENABLED=true
BRAIN_INGEST_URL=http://brain-api:8100
BRAIN_INGEST_SHARED_SECRET_CURRENT=dev-shared-secret
BRAIN_INGEST_JWT_ALGORITHM=HS256
BRAIN_INGEST_JWT_HS256_SECRET=dev_brain_ingest_jwt_secret_change_me
```

!!! warning "Staging and production"

    Fail closed: use HTTPS, certificate verification, mTLS, and asymmetric JWT signing (not HS256 unless you explicitly override with ops-approved settings).

```powershell
APP_ENV=production
BRAIN_INGEST_URL=https://brain-api.internal:8100
BRAIN_INGEST_TLS_ENABLED=true
BRAIN_INGEST_VERIFY_TLS=true
BRAIN_INGEST_CA_BUNDLE_PATH=C:\secrets\brain-ca.pem
BRAIN_INGEST_CLIENT_CERT_PATH=C:\secrets\backend-client.crt
BRAIN_INGEST_CLIENT_KEY_PATH=C:\secrets\backend-client.key
BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD=true
BRAIN_INGEST_JWT_ALGORITHM=RS256
BRAIN_INGEST_JWT_KEY_ID=backend-2026-05
BRAIN_INGEST_JWT_PRIVATE_KEY_PATH=C:\secrets\backend-jwt-signing.pem
BRAIN_INGEST_JWT_ISSUER=backend
BRAIN_INGEST_JWT_SUBJECT=service:backend
BRAIN_INGEST_JWT_AUDIENCE=brain-api
BRAIN_INGEST_JWT_ROLES=brain:ingest:write
BRAIN_INGEST_JWT_TTL_SECONDS=600
```

Backend TLS/mTLS variables:

- `BRAIN_INGEST_TLS_ENABLED`: enables client certificate authentication for outbound ingest calls.
- `BRAIN_INGEST_VERIFY_TLS`: controls server certificate verification; must remain `true` in staging/prod.
- `BRAIN_INGEST_CA_BUNDLE_PATH`: optional CA bundle path passed to `httpx.Client(verify=...)`.
- `BRAIN_INGEST_CLIENT_CERT_PATH`: client certificate path for mTLS.
- `BRAIN_INGEST_CLIENT_KEY_PATH`: client private key path for mTLS.
- `BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD`: rejects non-HTTPS ingest URLs in staging/prod.

Backend JWT variables:

- `BRAIN_INGEST_JWT_ALGORITHM`: signing algorithm. Use `RS256` or `ES256` outside local/dev.
- `BRAIN_INGEST_JWT_KEY_ID`: `kid` header for key rotation.
- `BRAIN_INGEST_JWT_PRIVATE_KEY` or `BRAIN_INGEST_JWT_PRIVATE_KEY_PATH`: asymmetric signing key for staging/prod.
- `BRAIN_INGEST_JWT_HS256_SECRET`: dev-only symmetric secret for local use (accepted by **both** backend and brain-api).
- `BRAIN_INGEST_JWT_HS256_SECRET_CURRENT` / `_NEXT`: rotation-aware names on brain-api; backend falls back to `_CURRENT` when the no-suffix name is unset.
- `BRAIN_INGEST_JWT_ISSUER`, `BRAIN_INGEST_JWT_SUBJECT`, `BRAIN_INGEST_JWT_AUDIENCE`: service principal claims.
- `BRAIN_INGEST_JWT_ROLES`: comma-separated service roles, including `brain:ingest:write`.
- `BRAIN_INGEST_JWT_TTL_SECONDS`: short service-token lifetime, typically 300-900 seconds.
- `BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD`: emergency escape hatch; keep `false`.

### Brain API environment

!!! tip "Local and development"

    Typical variables when running `brain-api` locally (for example via Docker Compose):

```powershell
BRAIN_INGEST_ALLOWED_PRODUCERS=backend
BRAIN_INGEST_SHARED_SECRET_CURRENT=dev-shared-secret
BRAIN_INGEST_JWT_ISSUER=backend
BRAIN_INGEST_JWT_AUDIENCE=brain-api
BRAIN_INGEST_JWT_REQUIRED_ROLE=brain:ingest:write
BRAIN_INGEST_JWT_HS256_SECRET_CURRENT=dev_brain_ingest_jwt_secret_change_me
```

!!! warning "Staging and production"

```powershell
APP_ENV=production
BRAIN_INGEST_ALLOWED_PRODUCERS=backend
BRAIN_INGEST_SHARED_SECRET_CURRENT=REPLACE_WITH_CURRENT_HMAC_FROM_SECRET_MANAGER
BRAIN_INGEST_SHARED_SECRET_NEXT=REPLACE_WITH_NEXT_HMAC_DURING_ROTATION
BRAIN_INGEST_JWT_ISSUER=backend
BRAIN_INGEST_JWT_AUDIENCE=brain-api
BRAIN_INGEST_JWT_REQUIRED_ROLE=brain:ingest:write
BRAIN_INGEST_JWT_ALLOWED_ALGORITHMS=RS256,ES256
BRAIN_INGEST_JWT_JWKS_PATH=C:\secrets\backend-jwks.json
BRAIN_INGEST_JWT_CLOCK_SKEW_SECONDS=60
BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD=false
```

Brain JWT validation rejects missing tokens, unsigned tokens, unapproved algorithms, invalid signatures, wrong issuer/audience, expired tokens, future `iat` outside skew, and tokens missing the required role. JWKS can contain multiple keys so old and new signing keys overlap during rotation.

### Operational rotation

Certificate rotation:

1. Add the new issuing CA to `BRAIN_INGEST_CA_BUNDLE_PATH` and deploy brain/gateway trust first.
2. Deploy the new backend client certificate/key paths.
3. Remove the old CA and old client cert after all calls use the new certificate.

JWT key rotation:

1. Publish the new public key in brain JWKS with a new `kid`.
2. Switch backend `BRAIN_INGEST_JWT_KEY_ID` and private key to the new signing key.
3. Keep the old JWKS key until all old short-lived tokens expire, then remove it.

HMAC secret rotation:

1. Set brain `BRAIN_INGEST_SHARED_SECRET_NEXT` to the next secret.
2. Switch backend `BRAIN_INGEST_SHARED_SECRET_CURRENT` to that next secret.
3. Promote the next secret to brain `CURRENT` and clear `NEXT` after the retry window has elapsed.

!!! danger "Secrets and logs"

    Never log or commit certificates, private keys, JWT signing keys, HMAC secrets, raw JWTs, or generated secret material.

## Deployment notes

- Base platform stack remains in `docker-compose.yml`
- Brain overlay is added in `docker-compose.brain.yml`
- Brain service env template is `brain/.env.brain.example`
- Brain DB bootstrap SQL lives in `brain/infra/postgres/migrations/0001_brain_ingest.sql`

Recommended local stack:

```powershell
docker compose -f docker-compose.yml -f docker-compose.dev.yml -f docker-compose.brain.yml up -d --build
```

## Migration plan

1. Merge the contract, outbox table, and Brain ingest API with `BRAIN_INGEST_ENABLED=false`.
2. Stand up `brain-api` and `postgres-brain` in dev using `docker-compose.brain.yml`.
3. Configure shared secret and turn on `BRAIN_INGEST_ENABLED` in dev.
4. Validate happy path, duplicate handling, and dead-letter behavior.
5. Enable in staging with secret rotation overlap configured.
6. Move the HTTP dispatcher behind a transport adapter when Redpanda or another event bus becomes the primary async plane.

## Read path (PRS / Brain UI)

User-facing readiness and graph reads use a **separate** authenticated path from ingest:

- Browser → platform `GET/POST /api/v2/{path}` → `services.brain_bridge.read_proxy`
- Backend mints a short-lived **Brain user JWT** (`BRAIN_API_USER_JWT_*`, signed with `BRAIN_JWT_SECRET` unless overridden).
- brain-api validates that token and serves `/v2/changes/...`, `/v2/projects/...`, etc.

Do not forward the platform login JWT directly to brain-api — secrets and claim shapes differ.

See [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md).

## See also

- [Platform Architecture](architecture.md) — service topology, ports, and how `backend`, workers, and data stores fit together.
- [Database](database.md) — platform and Brain database layout (including outbox and intake tables where documented).
- [Security & Compliance](security.md) — platform-wide security posture and compliance notes.
- [Background Tasks](../features/background-tasks/developer-guide.md) — Celery workers, queues, and task patterns used for outbox delivery.
- [Integrations overview](../features/integrations/overview.md) — webhook and integration surface that feeds normalized events into the bridge.
- [Environment Variables](../development/environment-variables.md) — consolidated env reference for local and deployed stacks.
- [SSL Setup](../operations/ssl-setup.md) — TLS certificates and HTTPS at the edge or reverse proxy.
- [MkDocs Site](../development/mkdocs-site.md) — how to build and serve this documentation locally.
