## Brain RBAC Parity Rollout

Brain is a backend-only service. User-facing callers must go through the
Platform backend, which authenticates the user, resolves org/repo/Slack channel
scopes and permissions, then sends Brain a signed service request with an
AccessContext.

### Phase A

Enable global Brain service-request verification and keep
`BRAIN_ACCEPT_USER_JWT=true` only if an older bridge still sends user JWTs.
New deployments should leave the production-safe default
`BRAIN_ACCEPT_USER_JWT=false`. `/health`, `/ready`, `/metrics`, and docs stay
public; all `/v1/*` Brain routes require backend HMAC + service JWT trust.

For HS256 local development, `BRAIN_INGEST_JWT_HS256_SECRET` on the Platform
backend must match `BRAIN_INGEST_JWT_HS256_SECRET_CURRENT` on Brain. In
production, prefer asymmetric JWT signing: backend uses
`BRAIN_INGEST_JWT_PRIVATE_KEY(_PATH)` and Brain verifies with
`BRAIN_INGEST_JWT_JWKS_JSON` or `BRAIN_INGEST_JWT_JWKS_PATH`.

### Phase B

Switch Platform bridge callers to signed AccessContext:

- `POST` requests carry `_access_context` in the signed JSON body.
- `GET` requests carry `X-Brain-Access-Context`, included in the HMAC payload.
- Brain authorizes from AccessContext, not user JWT claims.

Verify `BRAIN_ACCEPT_USER_JWT=false` in staging once bridge smoke tests pass.

### Phase C

Remove the legacy user-JWT path. Keep Brain-side defense-in-depth filters for
org, repo, Slack channel, and `governance:*` permission checks on user-facing
reads. System contexts are reserved for backend jobs and must not be used for
interactive user reads.
