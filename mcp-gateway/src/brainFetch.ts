/**
 * Brain HTTP helpers for the brain.* MCP tools in `mcpServer.ts`.
 *
 * Direct Brain access (`fetchBrain`) is retained for legacy callers.
 * The MCP gateway routes brain.* tools through Platform (`fetchBrainViaPlatform`)
 * so RBAC and org_id enforcement stay on the Platform side.
 */

import { fetchBackend } from "./utils.js";

declare const process: { env: Record<string, string | undefined> };

const BRAIN_API_URL = (process.env.BRAIN_API_URL || "http://brain-api:8000").replace(/\/+$/, "");

export type BrainPlatformRoute =
  | { kind: "query" }
  | { kind: "context" }
  | { kind: "atoms" }
  | { kind: "change_timeline"; changeId: string }
  | { kind: "change_verify"; changeId: string };

function brainPlatformPath(route: BrainPlatformRoute): string {
  switch (route.kind) {
    case "query":
      return "/v1/brain/query";
    case "context":
      return "/v1/brain/context";
    case "atoms":
      return "/v1/brain/atoms";
    case "change_timeline":
      return `/v1/brain/changes/${encodeURIComponent(route.changeId)}/timeline`;
    case "change_verify":
      return `/v1/brain/changes/${encodeURIComponent(route.changeId)}/verify`;
  }
}

/** Route a brain.* MCP tool call through Platform's ``/v1/brain/*`` proxy. */
export async function fetchBrainViaPlatform(
  route: BrainPlatformRoute,
  body: Record<string, unknown>,
  headers: Record<string, string>,
  timeoutMs: number,
): Promise<Record<string, unknown>> {
  return fetchBackend(brainPlatformPath(route), "POST", body, headers, timeoutMs);
}

function isAbortError(err: unknown): boolean {
  return err instanceof Error && err.name === "AbortError";
}

export async function fetchBrain(
  path: string,
  method: string = "GET",
  body?: unknown,
  headers: Record<string, string> = {},
  timeoutMs: number = 5000,
): Promise<Record<string, unknown>> {
  const cleanPath = path.startsWith("/") ? path : `/${path}`;
  const url = `${BRAIN_API_URL}${cleanPath}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json", ...headers },
      body: body && method !== "GET" ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    clearTimeout(timer);
    if (!res.ok) {
      const text = await res.text();
      throw new Error(`Brain ${method} ${path} returned ${res.status}: ${text}`);
    }
    return (await res.json()) as Record<string, unknown>;
  } catch (err) {
    clearTimeout(timer);
    if (controller.signal.aborted || isAbortError(err)) {
      throw new Error(`Brain ${method} ${path} timed out after ${timeoutMs}ms`);
    }
    throw err;
  }
}

export function isBrainEnabled(): boolean {
  return (process.env.BRAIN_ENABLED || "false").trim().toLowerCase() === "true";
}
