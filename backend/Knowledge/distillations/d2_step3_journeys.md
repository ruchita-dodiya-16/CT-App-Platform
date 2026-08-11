## User journeys — coverage guidance

When you perform the Phase 3 coverage gap analysis, do not measure coverage only by files examined. Also measure coverage by user journeys exercised. A journey is an end-to-end flow that produces a business outcome (login, refund, invite acceptance, AI tool call, and so on).

Build the set of journeys for this codebase by tracing each external entry point you identified in the manifest to the business outcome it serves. Use the canonical journeys below as a starting palette. They are common; they are not exhaustive.

Starting palette (extend freely):

- `auth_login` — unauthenticated to credentials submitted to session issued.
- `auth_mfa` — session issued to second factor to MFA-verified.
- `resource_read` — authenticated user fetches a resource and reads it.
- `resource_mutate` — authenticated user fetches a resource, passes an authorization check, applies a mutation.
- `purchase` — cart built to price computed to payment authorized to order fulfilled.
- `refund` — fulfilled order to refund requested to refund authorized to money returned.
- `admin_action` — admin session to elevated check to privileged mutation.
- `invite` — user A creates an invite, user B accepts, B is granted scope.
- `ai_tool_call` — user prompt to agent plan to tool invocation to tool result to response.

If this codebase supports a journey not in the palette (for example, `kyc_verification`, `device_pairing`, `webhook_replay`, `bulk_import`, `data_export_request`, `consent_grant`), add it under a snake_case label that names the business outcome. Anchor each journey you add to the entry point that triggers it.

A journey is considered covered when at least one sub-agent has examined every entry point that participates in it. Treat any unmapped external entry point and any journey with zero examined entry points as a coverage gap, and dispatch a supplementary sub-agent pass against the missing entry points before aggregating.
