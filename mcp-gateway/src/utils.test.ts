import { afterEach, describe, expect, it, vi } from "vitest";
import {
  fetchBackend,
  flagEnabledUnlessExplicitlyFalse,
  repoAccessAllowed,
  validateToken,
} from "./utils.js";

describe("fetchBackend", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("rewrites AbortError into a timeout message", async () => {
    const abortError = new Error("This operation was aborted");
    abortError.name = "AbortError";
    const mockFetch = vi.fn().mockRejectedValueOnce(abortError);
    vi.stubGlobal("fetch", mockFetch);

    await expect(
      fetchBackend("/v1/mcp_security/intent", "POST", { task: "test" }, {}, 12345),
    ).rejects.toThrow("Backend POST /v1/mcp_security/intent timed out after 12345ms");
  });
});

describe("flagEnabledUnlessExplicitlyFalse", () => {
  it("defaults to enabled for absent-ish values", () => {
    expect(flagEnabledUnlessExplicitlyFalse(undefined)).toBe(true);
    expect(flagEnabledUnlessExplicitlyFalse(null)).toBe(true);
    expect(flagEnabledUnlessExplicitlyFalse("")).toBe(true);
    expect(flagEnabledUnlessExplicitlyFalse("undefined")).toBe(true);
    expect(flagEnabledUnlessExplicitlyFalse("null")).toBe(true);
  });

  it("enables true and disables only explicit false", () => {
    expect(flagEnabledUnlessExplicitlyFalse("true")).toBe(true);
    expect(flagEnabledUnlessExplicitlyFalse("false")).toBe(false);
  });
});

describe("repoAccessAllowed (Plan §4.4 — Repo RBAC)", () => {
  it("allows everything when mode is undefined or 'all'", () => {
    expect(repoAccessAllowed("acme/api", [], undefined)).toBe(true);
    expect(repoAccessAllowed("acme/api", ["acme/other"], "all")).toBe(true);
  });

  it("allows missing repo name through (caller couldn't resolve one)", () => {
    expect(repoAccessAllowed(null, ["acme/api"], "allowlist")).toBe(true);
    expect(repoAccessAllowed(undefined, ["acme/api"], "allowlist")).toBe(true);
    expect(repoAccessAllowed("", ["acme/api"], "allowlist")).toBe(true);
  });

  it("matches the allowlist case-insensitively", () => {
    expect(repoAccessAllowed("Acme/API", ["acme/api"], "allowlist")).toBe(true);
    expect(repoAccessAllowed("acme/api", ["ACME/API"], "allowlist")).toBe(true);
  });

  it("blocks off-scope repos", () => {
    expect(repoAccessAllowed("acme/secret", ["acme/api"], "allowlist")).toBe(false);
    expect(repoAccessAllowed("acme/api", [], "allowlist")).toBe(false);
  });
});

describe("validateToken Repo RBAC propagation", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("surfaces repo_scopes + repo_access_mode from /v1/auth/me", async () => {
    const mockResponse = {
      ok: true,
      json: async () => ({
        user: {
          org_id: 1,
          repo_scopes: ["acme/api", "acme/web"],
          repo_access_mode: "allowlist",
        },
      }),
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(mockResponse as unknown));

    const result = await validateToken("Bearer x");
    expect(result.valid).toBe(true);
    expect(result.orgId).toBe(1);
    expect(result.repoScopes).toEqual(["acme/api", "acme/web"]);
    expect(result.repoAccessMode).toBe("allowlist");
  });

  it("defaults to mode='all' when /me omits the Repo RBAC fields", async () => {
    const mockResponse = {
      ok: true,
      json: async () => ({ user: { org_id: 1 } }),
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(mockResponse as unknown));

    const result = await validateToken("Bearer x");
    expect(result.valid).toBe(true);
    expect(result.repoAccessMode).toBe("all");
    expect(result.repoScopes).toEqual([]);
  });
});
