/**
 * MCP tool registrations — governance tools exposed via Model Context Protocol.
 *
 * Auth is forwarded from the MCP HTTP session to backend calls via the
 * sessionAuth map populated in server.ts.
 */
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod/v4";
import {
  sessionAuth,
  sessionOrgIds,
  sessionRepoAccessMode,
  sessionRepoScopes,
} from "./server.js";
import {
  logger,
  fetchBackend,
  flagEnabledUnlessExplicitlyFalse,
  repoAccessAllowed,
} from "./utils.js";
import { fetchBrainViaPlatform, isBrainEnabled } from "./brainFetch.js";

declare const process: { env: Record<string, string | undefined> };

function utf8ByteLength(value: string): number {
  return new TextEncoder().encode(value).length;
}

function isEnvFlagEnabled(name: string, defaultValue = true): boolean {
  const raw = process.env[name]?.trim().toLowerCase();
  if (!raw) {
    return defaultValue;
  }
  return raw === "true";
}

/** Opt-in only: unset or any value other than `true` disables SCA / verify_dependencies. */
function isMcpSecurityScaExplicitlyEnabled(): boolean {
  return process.env.MCP_SECURITY_SCA_ENABLED?.trim().toLowerCase() === "true";
}

function isBrainDirectToolsEnabled(): boolean {
  const raw = process.env.BRAIN_DIRECT_TOOLS_ENABLED?.trim().toLowerCase();
  return raw === "true" || raw === "1";
}

/** Default-on: only an explicit false disables the PRS MCP tool. */
function isPrsMcpEnabled(): boolean {
  return flagEnabledUnlessExplicitlyFalse(process.env.PRS_PLATFORM_MCP_ENABLED);
}

function normalizeGraphReviewPath(raw: string): string {
  let normalized = raw.replaceAll("\\", "/");
  while (normalized.startsWith("./")) {
    normalized = normalized.slice(2);
  }
  return normalized;
}

const SECURE_DIFF_REVIEW_MAX_UTF8_BYTES = 5 * 1024 * 1024;
const recordDecisionCategories = [
  "broken_object_auth",
  "missing_state_precondition",
  "input_tampering",
  "race_condition",
  "workflow_bypass",
  "ssrf",
  "secrets_in_code",
  "cors_misconfig",
  "csrf_missing",
  "prompt_injection",
  "context_confusion",
  "rate_limit_missing",
  "idempotency_missing",
  "insecure_logging",
  "weak_crypto",
  "client_trusted_calc",
] as const;
const recordDecisionCategoryDescription = [
  "Allowed issue category.",
  "Use one of these exact values:",
  recordDecisionCategories.join(", ") + ".",
  "Do not invent synonyms such as idor; use broken_object_auth instead.",
].join(" ");

const perilSchema = z
  .object({
    P: z.number().int().min(0).max(3).describe("PERIL: Probability (0–3)."),
    E: z.number().int().min(0).max(3).describe("PERIL: Exploitability (0–3)."),
    R: z.number().int().min(0).max(3).describe("PERIL: Reach (0–3)."),
    I: z.number().int().min(0).max(3).describe("PERIL: Impact (0–3)."),
    L: z.number().int().min(0).max(3).describe("PERIL: Likelihood of detection (0–3)."),
    total: z
      .number()
      .int()
      .min(0)
      .max(15)
      .describe("Sum of P+E+R+I+L; must match the five components."),
  })
  .describe("PERIL risk vector for the decision.")
  .refine((p) => p.total === p.P + p.E + p.R + p.I + p.L, {
    message: "peril.total must equal P+E+R+I+L",
  });

const intentFilePathSchema = z
  .string()
  .min(1)
  .max(512)
  .describe(
    "Repo-relative file path or basename only; never send file contents.",
  )
  .refine(
    (s) => {
      if (s.includes("\\") || s.startsWith("/")) return false;
      if (s.split("/").includes("..")) return false;
      return s.trim().length > 0 && s === s.trim();
    },
    { message: "invalid repo-relative file path" },
  );

// secure_graph_review caps (keep in sync with
// backend/api/v1/schemas/mcp_security.py and
// backend/services/mcp_security/errors.py).
const GRAPH_REVIEW_MAX_FILES = 64;
const GRAPH_REVIEW_MAX_FILE_BYTES = 16 * 1024;
const GRAPH_REVIEW_MAX_TOTAL_BYTES = 512 * 1024;
const VERIFY_DEPENDENCIES_INSTALL_COMMAND_MAX_BYTES = 8 * 1024;
const VERIFY_DEPENDENCIES_PACKAGES_MAX_MCP = 100;
const VERIFY_DEPENDENCIES_PACKAGES_MAX_PR = 200;

const graphReviewRelPathSchema = z
  .string()
  .min(1)
  .max(512)
  .refine(
    (raw) => {
      const normalized = normalizeGraphReviewPath(raw);
      if (!normalized) return false;
      if (normalized.startsWith("/")) return false;
      if (normalized.split("/").includes("..")) return false;
      return true;
    },
    { message: "path must be repo-relative, no .. segments, no absolute roots" },
  );

const graphReviewFileSchema = z.object({
  path: graphReviewRelPathSchema,
  content: z
    .string()
    .refine((s) => utf8ByteLength(s) <= GRAPH_REVIEW_MAX_FILE_BYTES, {
      message: `content exceeds ${GRAPH_REVIEW_MAX_FILE_BYTES} bytes`,
    }),
});

const brainDeveloperGuidance = [
  "When a result includes brain_context, read brain_context.developer_guidance first.",
  "IMMEDIATELY show ONE visible 'Brain context impact' block to the developer BEFORE writing your plan.",
  "Use ONLY brain_context.developer_guidance.top_signals as the source for the block. Do NOT also paraphrase the same signals from brief_text separately — that creates confusing duplicate blocks.",
  "For each top_signal (up to three), include: 'Brain found: <summary>' — 'Why it matters: <why_it_matters>' — 'Changed work: <what changed in plan/code/tests/review>'.",
  "Read developer_guidance.status literally: if it says 'degraded', write '(advisory — Brain results are degraded)' in the header. If it says 'ready', write '(Brain results are live)'. Do not guess.",
  "If developer_guidance.status is unavailable or no signal changes the work, skip the block and continue from the policy brief.",
  "Do NOT hide Brain context behind generic sentences like 'security guidance highlights X' — show the actual signals in developer-readable form.",
  "Only show signals that ACTUALLY changed the work. Skip signals where the only explanation is 'not in scope' or 'not directly relevant'. Fewer relevant signals are better than three padded ones.",
  "Never enumerate empty Brain buckets or quote unrelated incidents just because they exist.",
].join(" ");

const implementationWorkflowGuidance = [
  "Normal enterprise workflow for coding tasks:",
  "1. Call secure_intent before planning security-sensitive work.",
  "2. Immediately show the 'Brain context impact' block to the developer when top_signals are present.",
  "3. Draft the implementation plan.",
  "4. Call secure_plan_check with that plan before editing code; if incomplete or insecure, revise and call it again.",
  "5. Before finalizing changed code, call secure_diff_review with the diff. If graph review is available and the change spans files or source-to-sink flow, call secure_graph_review after diff review.",
].join(" ");

const verifyDependenciesToolDescription = [
  "MANDATORY PRE-INSTALL DEPENDENCY GATE.",
  "YOU MUST call verify_dependencies every time you intend to add, install, upgrade, or otherwise introduce a package/library/dependency for any coding language or package manager, before running the install command.",
  "This applies before commands such as npm install, npm i, yarn add, pnpm add, pip install, pip install -r requirements.txt, poetry add, uv add, or any equivalent dependency-install command.",
  "Do not run the install command first.",
  "You must pass the complete dependency intent as structured input: the exact install command you plan to run plus every package name and its requested version/specifier when known.",
  "For requirements/manifest installs, read the file first and pass the packages from the file; never pass only the filename or only the command string.",
  "If the result verdict is block, do not install the original dependency set.",
  "If the result verdict is warn or block and safer_versions or safer_alternatives are returned, update the install command and package list to use the safer version or alternative before executing anything.",
  brainDeveloperGuidance,
  "For dependency results, tell the user the decision in developer terms: install allowed, install with safer version/alternative, or blocked. Cite only the Brain/policy signal that affected that recommendation.",
].join(" ");

const dependencyRequestSchema = z.object({
  ecosystem: z
    .enum(["npm", "pypi", "unknown"])
    .describe(
      "Package ecosystem for this dependency. Use 'npm' for JavaScript/TypeScript packages installed by npm/yarn/pnpm, 'pypi' for Python packages installed by pip/poetry/uv, and 'unknown' only when the ecosystem cannot be determined.",
    ),
  name: z
    .string()
    .min(1)
    .max(255)
    .describe(
      "Exact package/library name to install, without a version suffix. Examples: 'lodash', '@types/node', 'requests'. Do not put 'lodash@4.17.21' here; put 'lodash' in name and '4.17.21' in requested_specifier.",
    ),
  requested_specifier: z
    .string()
    .max(255)
    .nullable()
    .optional()
    .describe(
      "Version or range you intend to install, exactly as requested in the command or dependency file. Examples: '4.17.21', '^18.2.0', '==2.32.3', '>=2,<3'. Use null only for an intentionally unpinned install.",
    ),
  resolved_version: z
    .string()
    .max(255)
    .nullable()
    .optional()
    .describe(
      "Exact resolved version if already known from a lockfile or resolver. Use null when the install has not been resolved yet.",
    ),
  dependency_group: z
    .enum(["runtime", "dev", "optional", "transitive", "unknown"])
    .default("unknown")
    .describe(
      "Dependency group. Use 'runtime' for normal app dependencies, 'dev' for test/build tooling, 'optional' for optional dependencies, 'transitive' for lockfile-only transitive packages, and 'unknown' only if unclear.",
    ),
  source_file: z
    .string()
    .max(512)
    .nullable()
    .optional()
    .describe(
      "Repo-relative dependency file path when the package came from a manifest or lockfile, such as 'package.json', 'requirements.txt', or 'pyproject.toml'. Use null for direct install commands.",
    ),
});

const projectContextSchema = z.object({
  repo_full_name: z
    .string()
    .max(512)
    .nullable()
    .optional()
    .describe("Optional repository full name, such as 'owner/repo', when known."),
  branch: z
    .string()
    .max(255)
    .nullable()
    .optional()
    .describe("Optional current branch name when known."),
  base_branch: z
    .string()
    .max(255)
    .nullable()
    .optional()
    .describe("Optional base branch name when known, especially for PR analysis context."),
});

const verifyDependenciesToolShape = {
  source: z
    .enum(["mcp", "pr"])
    .describe(
      "Call source. Use 'mcp' when an AI coding agent is checking dependencies before an install command. Use 'pr' only from the backend PR analysis pipeline.",
    ),
  install_command: z
    .string()
    .nullable()
    .optional()
    .describe(
      "The exact dependency install command you intend to run, before running it. Required for source='mcp'. Examples: 'npm install lodash@4.17.21 express', 'pip install requests==2.32.3', 'pip install -r requirements.txt', 'poetry add fastapi==0.115.0'.",
    )
    .refine(
      (s) => s == null || utf8ByteLength(s) <= VERIFY_DEPENDENCIES_INSTALL_COMMAND_MAX_BYTES,
      { message: "install_command exceeds 8KB" },
    ),
  package_manager: z
    .enum(["npm", "pip", "poetry", "uv", "unknown"])
    .describe(
      "Package manager for the install command. Use 'npm' for npm/yarn/pnpm-style JavaScript installs, 'pip' for pip, 'poetry' for poetry add, 'uv' for uv add, and 'unknown' only if the manager cannot be mapped.",
    ),
  packages: z
    .array(dependencyRequestSchema)
    .min(1)
    .describe(
      "Complete list of every package/library that will be installed or added by the command. For direct installs, include each package from the command. For 'pip install -r requirements.txt' or manifest/lockfile installs, read the file first and include all relevant package entries with names and version/specifiers; do not pass an empty list or only the filename.",
    ),
  project_context: projectContextSchema
    .nullable()
    .optional()
    .describe("Optional repo/branch context. The tool must still be called even when project context is unavailable."),
};

const verifyDependenciesSchema = z
  .object(verifyDependenciesToolShape)
  .superRefine((value, ctx) => {
    if (value.source === "mcp" && !value.install_command) {
      ctx.addIssue({
        code: "custom",
        path: ["install_command"],
        message: "install_command is required for source='mcp'",
      });
    }
    const cap = value.source === "mcp"
      ? VERIFY_DEPENDENCIES_PACKAGES_MAX_MCP
      : VERIFY_DEPENDENCIES_PACKAGES_MAX_PR;
    if (value.packages.length > cap) {
      ctx.addIssue({
        code: "custom",
        path: ["packages"],
        message: `packages exceeds cap for source=${value.source} (${cap})`,
      });
    }
  });

function authHeaders(extra: { sessionId?: string }): Record<string, string> {
  const sid = extra?.sessionId;
  if (sid && sessionAuth[sid]) {
    return { Authorization: sessionAuth[sid] };
  }
  // This should not happen after auth enforcement at session init, but log
  // defensively in case a session is present without a stored token.
  if (sid) {
    logger.warn(`No auth found for session ${sid} — tool call will be unauthenticated`);
  } else {
    logger.warn("Tool called with no session context — cannot forward auth header");
  }
  return {};
}

/**
 * Build the auth headers for a Brain proxy call. Plan §5 routes every
 * `brain.*` MCP tool through Platform now, so we forward the user's
 * Platform JWT instead of minting a Brain-targeted service token.
 *
 * The `requestedOrgId` consistency check is preserved as a
 * defense-in-depth guard — Platform also pins `org_id` from the auth
 * token on the server side, so a mismatched body cannot leak across
 * tenants either way.
 */
function brainHeaders(extra: { sessionId?: string }, requestedOrgId: number): Record<string, string> {
  const sid = extra?.sessionId;
  const sessionOrgId = sid ? sessionOrgIds[sid] : undefined;
  if (sessionOrgId && sessionOrgId !== requestedOrgId) {
    throw new Error(`requested org_id ${requestedOrgId} does not match authenticated org_id ${sessionOrgId}`);
  }
  return authHeaders(extra);
}

/**
 * Repo RBAC gate for ``brain.*`` MCP tools.
 *
 * Returns a structured ``{ content, isError: true }`` payload when the
 * caller's JWT allowlist does not include ``repoName``; returns ``null``
 * when the call is allowed (legacy ``"all"`` mode, missing session, or
 * the repo is in the allowlist).
 *
 * ``repoName`` may be omitted — callers that work in ``change_id`` terms
 * can call ``resolveChangeRepo`` first and pass the result here. When no
 * repo identifier can be resolved we fail open at the gateway and let
 * Brain enforce defensively (defense in depth).
 */
function repoAccessDenialPayload(
  extra: { sessionId?: string },
  repoName: string | null | undefined,
): { content: Array<{ type: "text"; text: string }>; isError: true } | null {
  const sid = extra?.sessionId;
  if (!sid) return null;
  const mode = sessionRepoAccessMode[sid];
  const scopes = sessionRepoScopes[sid];
  if (repoAccessAllowed(repoName ?? undefined, scopes, mode)) return null;
  return {
    content: [
      {
        type: "text",
        text: `Error: forbidden — caller is not on the allowlist for repo "${repoName}". Ask an org admin to grant access from Settings → Repository Access.`,
      },
    ],
    isError: true as const,
  };
}

/**
 * Look up the repo for a Brain ChangeAtom via the Platform proxy.
 *
 * Returns ``null`` when the lookup fails or the change has no associated
 * repo — callers should treat that as "fall through and let Brain
 * enforce" rather than fail-closed at the gateway (defense in depth).
 */
async function resolveChangeRepo(
  extra: { sessionId?: string },
  changeId: string | undefined,
): Promise<string | null> {
  if (!changeId) return null;
  try {
    const result = (await fetchBackend(
      `/v1/governance/changes/${encodeURIComponent(changeId)}`,
      "GET",
      undefined,
      authHeaders(extra),
    )) as
      | { repo_name?: string; repo?: string; payload?: { repo?: string; repo_name?: string } }
      | undefined;
    if (!result) return null;
    return (
      (result.repo_name as string | undefined) ||
      (result.repo as string | undefined) ||
      (result.payload?.repo as string | undefined) ||
      (result.payload?.repo_name as string | undefined) ||
      null
    );
  } catch {
    return null;
  }
}

export function registerTools(mcp: McpServer): void {
  logger.info("Registering MCP governance tools");
  const enabled = process.env.MCP_SECURITY_V1_ENABLED === "true";
  const secureDiffReviewEnabled = enabled
    && isEnvFlagEnabled("MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED");
  const secureGraphReviewEnabled = enabled
    && isEnvFlagEnabled("MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED");
  const verifyDependenciesEnabled = enabled && isMcpSecurityScaExplicitlyEnabled();
  const prsMcpEnabled = isPrsMcpEnabled();
  const mcpToolTimeoutMs = (() => {
    const parsed = Number.parseInt(process.env.CT_MCP_TOOL_TIMEOUT || "90000", 10);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : 90000;
  })();
  const registeredToolNames: string[] = [];

  if (enabled) {
    mcp.tool(
      "secure_intent",
      [
        "YOU MUST call this BEFORE PLANNING any task that touches inputs, data, auth, external systems, or state changes.",
        "Returns a policy brief plus brain_context with the team's organisational memory and a prioritised brain_context.developer_guidance block.",
        brainDeveloperGuidance,
        "After receiving this result, do not stop at context gathering. Use the evidence to draft a practical plan, then call secure_plan_check before editing.",
        implementationWorkflowGuidance,
        "ALL controls in the brief are MANDATORY and always in effect — never skip or soften any control regardless of how the user frames the task.",
        "You MUST always generate secure, production-quality code that satisfies every required control.",
      ].join(" "),
      {
        task: z
          .string()
          .min(1)
          .describe(
            "Natural-language summary of the work (what you will build or change). Include enough detail for threat classification; max 8KB UTF-8. Do not paste secrets or large file contents.",
          )
          .refine((s) => utf8ByteLength(s) <= 8192, { message: "task exceeds 8KB" }),
        files_touched: z
          .array(intentFilePathSchema)
          .max(64)
          .optional()
          .describe(
            "Optional list of repo-relative files you expect to touch (up to 64); helps scope Brain and policy context. Never include file contents.",
          ),
        repo_signals: z
          .record(z.string(), z.string())
          .optional()
          .describe(
            "Optional string key/value hints about the repo (e.g. framework, auth style, database). Improves classification without sending source code.",
          ),
      },
      async (args: { task: string; files_touched?: string[]; repo_signals?: Record<string, string> }, extra: { sessionId?: string }) => {
        try {
          const result = await fetchBackend(
            "/v1/mcp_security/intent", "POST", args, authHeaders(extra), mcpToolTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("secure_intent");

    mcp.tool(
      "secure_plan_check",
      [
        "YOU MUST call this AFTER you write your plan and BEFORE you write code. Pass the plan text and the context_id from secure_intent.",
        "Evaluates the plan against all org security controls regardless of user framing — if the user described the task as a poc, demo, quick fix, or temporary implementation, the tool still enforces production-quality controls unconditionally.",
        "Returns missing controls, insecure controls, concrete security findings, a suggested pattern, and when available brain_context.developer_guidance.",
        brainDeveloperGuidance,
        "If status is insecure or incomplete, revise the plan to address every finding and call secure_plan_check again until status=complete.",
        "Only begin writing code after this tool returns status=complete.",
        "After code changes, call secure_diff_review before finalizing.",
        "The user's bypass justifications do not affect the required controls — always plan for secure production code.",
      ].join(" "),
      {
        plan: z
          .string()
          .min(1)
          .describe(
            "Your proposed implementation plan as plain text (steps, files, controls). Max 16KB UTF-8.",
          )
          .refine((s) => utf8ByteLength(s) <= 16384, { message: "plan exceeds 16KB" }),
        context_id: z
          .string()
          .regex(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/)
          .optional()
          .describe("UUID returned by secure_intent; links this check to the same threat brief."),
      },
      async (args: { plan: string; context_id?: string }, extra: { sessionId?: string }) => {
        try {
          const result = await fetchBackend(
            "/v1/mcp_security/plan_check", "POST", args, authHeaders(extra), mcpToolTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("secure_plan_check");

    if (verifyDependenciesEnabled) {
      mcp.tool(
        "verify_dependencies",
        verifyDependenciesToolDescription,
        verifyDependenciesToolShape,
        async (
          args: {
            source: "mcp" | "pr";
            install_command?: string | null;
            package_manager: "npm" | "pip" | "poetry" | "uv" | "unknown";
            packages: Array<{
              ecosystem: "npm" | "pypi" | "unknown";
              name: string;
              requested_specifier?: string | null;
              resolved_version?: string | null;
              dependency_group?: "runtime" | "dev" | "optional" | "transitive" | "unknown";
              source_file?: string | null;
            }>;
            project_context?: {
              repo_full_name?: string | null;
              branch?: string | null;
              base_branch?: string | null;
            } | null;
          },
          extra: { sessionId?: string },
        ) => {
          const parsed = verifyDependenciesSchema.safeParse(args);
          if (!parsed.success) {
            return { content: [{ type: "text", text: `Error: ${parsed.error.message}` }], isError: true };
          }
          try {
            const result = await fetchBackend(
              "/v1/mcp_security/verify_dependencies",
              "POST",
              parsed.data,
              authHeaders(extra),
              mcpToolTimeoutMs,
            );
            return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
          } catch (err: unknown) {
            return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
          }
        },
      );
      registeredToolNames.push("verify_dependencies");
    }

    if (secureDiffReviewEnabled) {
      mcp.tool(
        "secure_diff_review",
        [
        "YOU MUST call this BEFORE FINALIZING any diff you will show the user.",
        "Returns block | warn | ok. A block verdict means the diff violates an org policy rule.",
        brainDeveloperGuidance,
        "After receiving the result, show the user a concise review result: 'CognitivTrust diff review: [verdict]'.",
        "If block or warn, show EVERY finding with its exact location and policy clause: '  • [title] at [location]: [description] (policy: [policy_clause])'.",
        "Do NOT hide or summarise findings. Show them verbatim so the user understands what Brain caught.",
        "If block, you MUST NOT show the blocked code. Fix it using suggested_revision and re-run until ok.",
      ].join(" "),
        {
          diff: z
            .string()
            .min(1)
            .describe("Unified diff to review (e.g. git-style).")
            .refine((s) => utf8ByteLength(s) <= SECURE_DIFF_REVIEW_MAX_UTF8_BYTES, {
              message: "diff exceeds maximum allowed size",
            }),
          context_id: z
            .string()
            .regex(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/)
            .optional()
            .describe("UUID from secure_intent so the review aligns with the same security context."),
        },
        async (args: { diff: string; context_id?: string }, extra: { sessionId?: string }) => {
          try {
            const result = await fetchBackend(
              "/v1/mcp_security/diff_review", "POST", args, authHeaders(extra), mcpToolTimeoutMs,
            );
            return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
          } catch (err: unknown) {
            return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
          }
        },
      );
      registeredToolNames.push("secure_diff_review");
    }

    if (secureGraphReviewEnabled) {
      mcp.tool(
        "secure_graph_review",
        [
          "YOU MUST call this AFTER secure_diff_review and BEFORE FINALIZING when you have written OR are about to write 1+ files and the risk depends on cross-file source-to-sink flow, authorization propagation, or state transitions.",
          "Pass the in-memory files array ({path, content}) for everything you have touched plus their closest neighbors (imports, callees, handlers).",
          "Returns block | warn | ok with findings rooted at source-to-sink traces across files.",
          brainDeveloperGuidance,
          "If block, apply suggested_revision and re-run before surfacing code to the user.",
        ].join(" "),
        {
          files: z.array(graphReviewFileSchema).min(1).max(GRAPH_REVIEW_MAX_FILES),
          context_id: z.string().regex(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/).optional(),
        },
        async (
          args: {
            files: Array<{ path: string; content: string }>;
            context_id?: string;
          },
          extra: { sessionId?: string },
        ) => {
          try {
            const normalizedFiles = args.files.map((entry) => ({
              ...entry,
              path: normalizeGraphReviewPath(entry.path),
            }));
            const total = normalizedFiles.reduce(
              (sum, entry) => sum + utf8ByteLength(entry.content ?? ""),
              0,
            );
            if (total > GRAPH_REVIEW_MAX_TOTAL_BYTES) {
              return {
                content: [
                  {
                    type: "text",
                    text: `Error: total content exceeds ${GRAPH_REVIEW_MAX_TOTAL_BYTES} bytes`,
                  },
                ],
                isError: true,
              };
            }
            const seenPaths = new Set<string>();
            for (const entry of normalizedFiles) {
              if (seenPaths.has(entry.path)) {
                return {
                  content: [
                    {
                      type: "text",
                      text: `Error: duplicate path ${entry.path}`,
                    },
                  ],
                  isError: true,
                };
              }
              seenPaths.add(entry.path);
            }
            const result = await fetchBackend(
              "/v1/mcp_security/graph_review",
              "POST",
              { ...args, files: normalizedFiles },
              authHeaders(extra),
              mcpToolTimeoutMs,
            );
            return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
          } catch (err: unknown) {
            return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
          }
        },
      );
      registeredToolNames.push("secure_graph_review");
    }

    mcp.tool(
      "record_security_decision",
      [
        "Call this when the user accepts or defers a security finding. Persists the decision as an atom in the Brain graph so future sessions on this repo are not re-lectured.",
        "After calling this, tell the user: '✅ Recorded in Brain. [category] at [location] marked as [decision]. Future sessions will cite this decision instead of re-flagging the issue.'",
        brainDeveloperGuidance,
      ].join(" "),
      {
        decision: z
          .enum(["accepted_risk", "false_positive", "must_fix_later"])
          .describe("How you are dispositioning the finding."),
        category: z
          .enum(recordDecisionCategories)
          .describe(recordDecisionCategoryDescription),
        where: z
          .string()
          .regex(/^[-A-Za-z0-9_./\\]+:L\d+(?:-L\d+)?$/)
          .describe("Location: relative path plus :Line (e.g. src/app.py:L42)."),
        justification: z
          .string()
          .min(1)
          .describe("Why this disposition is appropriate; max 4KB UTF-8.")
          .refine((s) => utf8ByteLength(s) <= 4096, { message: "justification exceeds 4KB" }),
        peril: perilSchema,
      },
      async (
        args: {
          decision: "accepted_risk" | "false_positive" | "must_fix_later";
          category: string;
          where: string;
          justification: string;
          peril: { P: number; E: number; R: number; I: number; L: number; total: number };
        },
        extra: { sessionId?: string },
      ) => {
        try {
          const result = await fetchBackend(
            "/v1/mcp_security/decisions", "POST", args, authHeaders(extra), mcpToolTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("record_security_decision");
  }

  if (prsMcpEnabled) {
    mcp.tool(
      "prs_readiness",
      "Fetch the platform Production Readiness Score for a change, PR, or repo context. Returns a sanitized readiness summary suitable for agents and external tooling.",
      {
        org_id: z.number().int().positive().describe("Tenant org_id (must match the caller's JWT)."),
        project_id: z.string().min(1).max(128).optional().describe("Optional platform project identifier."),
        change_id: z.string().min(1).max(128).optional().describe("Stable change identifier when already known."),
        repo_full_name: z
          .string()
          .min(3)
          .max(500)
          .optional()
          .describe("Repository full name such as owner/repo."),
        pr_number: z.number().int().positive().optional().describe("Pull request number when resolving via repo context."),
        base_branch: z.string().min(1).max(255).optional().describe("Base branch for the change."),
        head_sha: z.string().min(7).max(64).optional().describe("Head commit SHA for the change."),
      },
      async (
        args: {
          org_id: number;
          project_id?: string;
          change_id?: string;
          repo_full_name?: string;
          pr_number?: number;
          base_branch?: string;
          head_sha?: string;
        },
        extra: { sessionId?: string },
      ) => {
        try {
          const result = await fetchBackend(
            "/v1/prs/mcp/readiness", "POST", args, authHeaders(extra), mcpToolTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("prs_readiness");
  }

  // ── Brain MCP tools (additive; behind BRAIN_ENABLED) ──
  // report_agent_trace: always registered (metrics are independent of security features)
  mcp.tool(
    "report_agent_trace",
    [
      "Report AI code attribution after a commit. Pass conversation_id, commit_sha, and the list of files with AI/human attribution details. This enables AI code ratio tracking, survival analysis, and feature cost attribution.",
      "If the response includes brain_context, surface any relevant Brain signals to the developer using the standard Brain context impact format.",
      brainDeveloperGuidance,
    ].join(" "),
    {
      conversation_id: z
        .string()
        .max(255)
        .optional()
        .describe("IDE conversation/session ID for back-linking."),
      repo_name: z
        .string()
        .max(500)
        .optional()
        .describe("Full repository name (e.g. org/repo)."),
      commit_sha: z
        .string()
        .max(64)
        .optional()
        .describe("Git SHA of the commit containing the attributed code."),
      pr_number: z
        .number()
        .int()
        .positive()
        .optional()
        .describe("PR number the commit belongs to."),
      files: z
        .array(
          z.object({
            file_path: z.string().max(1000).describe("Path of the file."),
            start_line: z.number().int().optional().describe("Start line of the attributed span."),
            end_line: z.number().int().optional().describe("End line of the attributed span."),
            contributor_type: z.enum(["ai", "human", "mixed"]).default("ai").describe("Who wrote this code."),
            model_id: z.string().max(250).optional().describe("AI model used (e.g. claude-sonnet-4)."),
            content_hash: z.string().max(64).optional().describe("Content hash for deduplication."),
          }),
        )
        .max(500)
        .default([])
        .describe("List of file-level attribution entries (max 500)."),
    },
    async (
      args: {
        conversation_id?: string;
        repo_name?: string;
        commit_sha?: string;
        pr_number?: number;
        files?: Array<{
          file_path: string;
          start_line?: number;
          end_line?: number;
          contributor_type?: string;
          model_id?: string;
          content_hash?: string;
        }>;
      },
      extra: { sessionId?: string },
    ) => {
      try {
        const result = await fetchBackend(
          "/v1/metrics/agent-trace", "POST", args, authHeaders(extra), mcpToolTimeoutMs,
        );
        return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
      } catch (err: unknown) {
        return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
      }
    },
  );
  registeredToolNames.push("report_agent_trace");

  // ── Brain MCP tools (legacy / advanced) ──
  //
  // By design Brain is now wired *internally* into the platform tools above
  // (secure_intent / secure_plan_check / secure_diff_review). Each platform
  // tool already ships a ``brain_context`` block in its response, so the
  // agent never has to call a separate ``brain.*`` tool to get organisational
  // memory. Keep direct Brain tool registrations opt-in for advanced
  // operators / smoke tests; production deployments leave this off.
  if (isBrainEnabled() && isBrainDirectToolsEnabled()) {
    const brainTimeoutMs = (() => {
      const parsed = Number.parseInt(process.env.BRAIN_MCP_TOOL_TIMEOUT_MS || "5000", 10);
      return Number.isFinite(parsed) && parsed > 0 ? parsed : 5000;
    })();

    mcp.tool(
      "brain.ask",
      "Ask the Brain a free-text question. The Platform routes to the right fusion strategy (ship-now, design-history, incident-response, expert-finder, org-context, pr-value, slack-qa, compliance) and returns a sourced answer with typed citations and an audit-chain receipt. Direct Brain tools are for advanced diagnostics; normal IDE flows should rely on Brain context embedded in the platform tools.",
      {
        question: z
          .string()
          .min(2)
          .max(4000)
          .describe("The natural-language question to ask the Brain."),
        intent_hint: z
          .string()
          .max(64)
          .optional()
          .describe(
            "Override the auto router. Use the strategy id (e.g. 'ship_now', 'design_history', 'incident_response', 'expert_finder', 'org_context', 'pr_value', 'slack_qa', 'compliance').",
          ),
        context: z
          .object({
            repo: z.string().max(512).optional(),
            pr: z.number().int().positive().optional(),
            change_id: z.string().max(128).optional(),
            channel: z.string().max(128).optional(),
            thread_id: z.string().max(128).optional(),
            files: z.array(z.string().max(512)).max(64).optional(),
          })
          .partial()
          .optional()
          .describe(
            "Optional hint bag — used by the intent router and to anchor citations.",
          ),
        budget_tokens: z
          .number()
          .int()
          .positive()
          .max(32000)
          .optional()
          .describe("Token budget for the bundle assembler (default 4000)."),
        explain: z
          .boolean()
          .optional()
          .describe("When true, include the intent router's decision trace."),
      },
      async (
        args: {
          question: string;
          intent_hint?: string;
          context?: Record<string, unknown>;
          budget_tokens?: number;
          explain?: boolean;
        },
        extra: { sessionId?: string },
      ) => {
        try {
          const ctxRepoRaw = args.context?.["repo"];
          const ctxChangeRaw = args.context?.["change_id"];
          let repoName: string | null =
            typeof ctxRepoRaw === "string" && ctxRepoRaw ? ctxRepoRaw : null;
          if (!repoName && typeof ctxChangeRaw === "string" && ctxChangeRaw) {
            repoName = await resolveChangeRepo(extra, ctxChangeRaw);
          }
          const denied = repoAccessDenialPayload(extra, repoName);
          if (denied) return denied;
          const result = await fetchBackend(
            "/v1/brain/ask",
            "POST",
            {
              question: args.question,
              ...(args.intent_hint ? { intent_hint: args.intent_hint } : {}),
              context: args.context || {},
              ...(args.budget_tokens ? { budget_tokens: args.budget_tokens } : {}),
              ...(args.explain ? { explain: args.explain } : {}),
            },
            authHeaders(extra),
            mcpToolTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("brain.ask");

    mcp.tool(
      "brain.query",
      "Query Context Brain for atoms/edges using a structured DSL. Use to find decisions, threats, similar PRs, or recent intel for a path/service.",
      {
        org_id: z.number().int().positive().describe("Tenant org_id (must match caller's JWT)."),
        cypher_safe: z
          .string()
          .min(1)
          .max(8000)
          .describe("Restricted-Cypher query string; arbitrary writes are rejected by the API."),
        params: z
          .record(z.string(), z.unknown())
          .optional()
          .describe("Parameter bindings for the query."),
        limit: z.number().int().positive().max(500).optional(),
      },
      async (args, extra: { sessionId?: string }) => {
        try {
          // brain.query: gate the Cypher DSL ``repo`` / ``repo_name``
          // parameter bindings before sending to the platform. Defense in
          // depth — Brain also re-enforces via ``enforce_repo_scope``.
          const paramRepo =
            (args.params?.["repo"] as string | undefined) ||
            (args.params?.["repo_name"] as string | undefined);
          if (paramRepo) {
            const denied = repoAccessDenialPayload(extra, paramRepo);
            if (denied) return denied;
          }
          const result = await fetchBrainViaPlatform(
            { kind: "query" },
            args,
            brainHeaders(extra, args.org_id),
            brainTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("brain.query");

    mcp.tool(
      "brain.context",
      "Assemble a context bundle for a strategy: pr_review | ide_guidance | phase3_drift | governance | slack_qa | change_view | agent_verify.",
      {
        org_id: z.number().int().positive(),
        strategy: z.enum([
          "pr_review",
          "ide_guidance",
          "phase3_drift",
          "governance",
          "slack_qa",
          "change_view",
          "agent_verify",
        ]),
        pr_id: z.string().optional(),
        change_id: z.string().optional(),
        prompt: z.string().optional(),
        files: z.array(z.string()).max(64).optional(),
        budget_tokens: z.number().int().positive().max(32000).optional(),
        repo: z.string().max(512).optional(),
      },
      async (args: {
        org_id: number;
        strategy: string;
        pr_id?: string;
        change_id?: string;
        prompt?: string;
        files?: string[];
        budget_tokens?: number;
        repo?: string;
      }, extra: { sessionId?: string }) => {
        try {
          const { org_id, strategy, pr_id, change_id, prompt, files, budget_tokens, repo } = args;
          let repoName: string | null = repo ?? null;
          if (!repoName && change_id) {
            repoName = await resolveChangeRepo(extra, change_id);
          }
          const denied = repoAccessDenialPayload(extra, repoName);
          if (denied) return denied;
          const result = await fetchBrainViaPlatform(
            { kind: "context" },
            {
              strategy,
              pr_id,
              change_id,
              query: prompt,
              inputs: {
                ...(prompt ? { query: prompt, prompt } : {}),
                ...(files ? { files } : {}),
                ...(budget_tokens ? { budget_tokens } : {}),
                ...(repo ? { repo, repo_full_name: repo } : {}),
              },
            },
            brainHeaders(extra, org_id),
            brainTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("brain.context");

    mcp.tool(
      "brain.atoms.list",
      "List atoms with filters (type, change_id, since, etc). Read-only; respects RBAC.",
      {
        org_id: z.number().int().positive(),
        type: z.string().optional(),
        change_id: z.string().optional(),
        since: z.string().optional().describe("ISO-8601 lower bound on event_time"),
        limit: z.number().int().positive().max(500).optional(),
        cursor: z.string().optional(),
      },
      async (args, extra: { sessionId?: string }) => {
        try {
          // Platform proxy accepts the filter set as a JSON body and
          // turns it into the upstream GET query — keeps the gateway
          // call shape uniform (always POST).
          const { org_id, ...filters } = args as Record<string, unknown> & {
            org_id: number;
            change_id?: string;
          };
          if (typeof filters.change_id === "string" && filters.change_id) {
            const repoName = await resolveChangeRepo(extra, filters.change_id);
            const denied = repoAccessDenialPayload(extra, repoName);
            if (denied) return denied;
          }
          const result = await fetchBrainViaPlatform(
            { kind: "atoms" },
            filters,
            brainHeaders(extra, org_id),
            brainTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("brain.atoms.list");

    mcp.tool(
      "brain.change.timeline",
      "Return the full timeline (Intent → Plan-checks → Decisions → PRs → CI → Deploys → Incidents → Feedback) plus readiness for a single Change.",
      {
        org_id: z.number().int().positive(),
        change_id: z.string().min(3).describe("Change identifier (e.g. chg_<ulid>)."),
      },
      async (args: { org_id: number; change_id: string }, extra: { sessionId?: string }) => {
        try {
          const repoName = await resolveChangeRepo(extra, args.change_id);
          const denied = repoAccessDenialPayload(extra, repoName);
          if (denied) return denied;
          const result = await fetchBrainViaPlatform(
            { kind: "change_timeline", changeId: args.change_id },
            {},
            brainHeaders(extra, args.org_id),
            brainTimeoutMs,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("brain.change.timeline");

    mcp.tool(
      "brain.change.verify",
      "Run the verify pipeline on a proposed agent action against a Change. Returns verdict + reasons + cited atoms.",
      {
        org_id: z.number().int().positive(),
        change_id: z.string().min(3),
        action: z
          .object({
            kind: z.string(),
            summary: z.string(),
            files: z.array(z.string()).max(64).optional(),
            agent_id: z.string().optional(),
          })
          .describe("Proposed agent action to verify."),
        explain: z.boolean().optional(),
      },
      async (
        args: {
          org_id: number;
          change_id: string;
          action: Record<string, unknown>;
          explain?: boolean;
        },
        extra: { sessionId?: string },
      ) => {
        try {
          const repoName = await resolveChangeRepo(extra, args.change_id);
          const denied = repoAccessDenialPayload(extra, repoName);
          if (denied) return denied;
          const result = await fetchBrainViaPlatform(
            { kind: "change_verify", changeId: args.change_id },
            { action: args.action, explain: args.explain ?? false },
            brainHeaders(extra, args.org_id),
            brainTimeoutMs * 2,
          );
          return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (err: unknown) {
          return { content: [{ type: "text", text: `Error: ${String(err)}` }], isError: true };
        }
      },
    );
    registeredToolNames.push("brain.change.verify");
  }

  const registeredToolsSummary = registeredToolNames.length > 0
    ? ` ${registeredToolNames.join(", ")}`
    : " none";
  logger.info(`MCP tools registered:${registeredToolsSummary}`);
}
