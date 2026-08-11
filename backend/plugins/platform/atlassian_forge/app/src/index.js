/**
 * CognitivTrust Atlassian Forge App — Remote-only handler.
 *
 * All event processing is handled by the CognitivTrust backend via Forge Remote.
 * This file exists for Forge CLI compatibility; no logic runs here.
 *
 * Event flow:
 *   Atlassian Cloud → Forge Platform → Remote endpoint (backend) → Plugin handler
 *
 * The backend receives:
 *   - Authorization: Bearer <FIT>   (Forge Invocation Token for verification)
 *   - x-forge-oauth-system: <appSystemToken>  (bot identity token)
 *   - x-forge-event-type: <event>   (set in manifest.yml module headers)
 *   - Body: event payload JSON
 */

// No-op export. All modules use `endpoint` (remote) not `function`.
export const handler = async (event, context) => {
  // This function is never invoked in production — all modules use remote endpoints.
  // It exists so the Forge CLI does not complain about a missing function export.
  return { status: "remote_only" };
};
