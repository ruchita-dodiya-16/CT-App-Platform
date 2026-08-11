/**
 * Shared utilities — logger and HTTP helpers.
 */

export const logger = {
  info: (...args: unknown[]) => console.info(`[MCP-GW] INFO`, ...args),
  warn: (...args: unknown[]) => console.warn(`[MCP-GW] WARN`, ...args),
  error: (...args: unknown[]) => console.error(`[MCP-GW] ERROR`, ...args),
};

import { BACKEND_URL } from "./server.js";

export function flagEnabledUnlessExplicitlyFalse(value: string | undefined | null): boolean {
  return String(value ?? "").trim().toLowerCase() !== "false";
}

function parseTimeoutMs(rawValue: string | undefined, fallbackMs: number): number {
  const parsed = Number.parseInt(rawValue || "", 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallbackMs;
}

function isAbortError(err: unknown): boolean {
  return err instanceof Error && err.name === "AbortError";
}

/**
 * Build a full URL from a backend API path.
 *
 * Mirrors frontend buildApiUrl() logic — handles every deployment shape:
 *   BACKEND_URL = "http://backend:8000"          → http://backend:8000/v1/…
 *   BACKEND_URL = "http://1.2.3.4/api"           → http://1.2.3.4/api/v1/…
 *   BACKEND_URL = "http://localhost:8000/prefix" → http://localhost:8000/prefix/v1/…
 */
export function buildBackendUrl(path: string): string {
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  const base = new URL(BACKEND_URL);
  const prefix = base.pathname.replace(/\/+$/, "");
  return new URL(`${prefix}${cleanPath}`, base.origin).toString();
}

export async function fetchBackend(
  path: string,
  method: string = "GET",
  body?: unknown,
  headers: Record<string, string> = {},
  timeoutMs?: number,
): Promise<Record<string, unknown>> {
  const url = buildBackendUrl(path);
  const opts: RequestInit = {
    method,
    headers: { "Content-Type": "application/json", ...headers },
  };
  if (body && method !== "GET") {
    opts.body = JSON.stringify(body);
  }

  const timeout = timeoutMs ?? parseTimeoutMs(process.env.CT_HOOK_TIMEOUT, 10000);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  opts.signal = controller.signal;

  try {
    const res = await fetch(url, opts);
    clearTimeout(timer);
    if (!res.ok) {
      const text = await res.text();
      throw new Error(`Backend ${method} ${path} returned ${res.status}: ${text}`);
    }
    return (await res.json()) as Record<string, unknown>;
  } catch (err) {
    clearTimeout(timer);
    if (controller.signal.aborted || isAbortError(err)) {
      throw new Error(`Backend ${method} ${path} timed out after ${timeout}ms`);
    }
    throw err;
  }
}

export type RepoAccessMode = "all" | "allowlist";

export interface TokenValidationResult {
  valid: boolean;
  orgId?: number;
  error?: string;
  /**
   * Canonical ``owner/repo`` names the caller is allowed to read.
   * Empty when ``repoAccessMode === "all"`` (legacy/full-access tokens).
   */
  repoScopes?: string[];
  /** ``"allowlist"`` → enforce ``repoScopes``; ``"all"`` → bypass. */
  repoAccessMode?: RepoAccessMode;
}

/**
 * Validate a bearer token by calling GET /v1/auth/me on the backend.
 *
 * Returns the org_id on success so the session can carry org context.
 * Also surfaces Repo RBAC claims (``repo_scopes`` + ``repo_access_mode``)
 * so the gateway can gate ``brain.*`` tools per-repo without a second
 * round-trip per call. Mirrors the dict the platform attaches in
 * ``backend/api/v1/routes/auth.py`` ``/me``.
 *
 * Respects CT_MCP_FAIL_OPEN env var when the backend is unreachable:
 *   "true"  → allow the session (maintain availability)
 *   default → deny the session (maintain security)
 */
export async function validateToken(
  authHeader: string,
): Promise<TokenValidationResult> {
  try {
    const res = await fetch(buildBackendUrl("/v1/auth/me"), {
      method: "GET",
      headers: { Authorization: authHeader },
    });

    if (res.ok) {
      const data = (await res.json()) as {
        user?: {
          org_id?: number;
          repo_scopes?: unknown;
          repo_access_mode?: unknown;
        };
        repo_scopes?: unknown;
        repo_access_mode?: unknown;
      };
      // ``/me`` may surface these on either the top-level body or the
      // nested ``user`` object depending on platform version — read both.
      const rawScopes =
        (data.repo_scopes as unknown) ?? (data.user?.repo_scopes as unknown);
      const rawMode =
        (data.repo_access_mode as unknown) ??
        (data.user?.repo_access_mode as unknown);
      const repoScopes = Array.isArray(rawScopes)
        ? rawScopes.map((s) => String(s))
        : [];
      const repoAccessMode: RepoAccessMode =
        typeof rawMode === "string" && rawMode.toLowerCase() === "allowlist"
          ? "allowlist"
          : "all";
      return {
        valid: true,
        orgId: data.user?.org_id,
        repoScopes,
        repoAccessMode,
      };
    }

    const data = (await res.json().catch(() => ({}))) as { detail?: string };
    return { valid: false, error: data.detail || "Invalid token" };
  } catch {
    const failOpen = process.env.CT_MCP_FAIL_OPEN === "true";
    if (failOpen) {
      logger.warn(
        "Backend unreachable during token validation — allowing session (fail-open mode)",
      );
      return { valid: true };
    }
    logger.warn(
      "Backend unreachable during token validation — denying session (fail-closed mode)",
    );
    return { valid: false, error: "Authentication service unavailable" };
  }
}

/**
 * Returns ``true`` when the session is allowed to read ``repoName``.
 *
 * - ``repoAccessMode === "all"`` → always allowed (legacy/admin path).
 * - Missing/blank ``repoName`` → allowed (caller couldn't resolve a repo).
 * - Otherwise the canonical lowercase form must be in ``repoScopes``.
 */
export function repoAccessAllowed(
  repoName: string | null | undefined,
  scopes: string[] | undefined,
  mode: RepoAccessMode | undefined,
): boolean {
  if (!mode || mode === "all") return true;
  if (!repoName) return true;
  const needle = String(repoName).toLowerCase();
  return (scopes || []).some((s) => String(s).toLowerCase() === needle);
}
