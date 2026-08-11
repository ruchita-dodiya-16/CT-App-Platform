/**
 * Integration tests for MCP Gateway authentication.
 *
 * Strategy:
 *  - All requests to the gateway use Node's http.request (not global fetch)
 *    so they are never intercepted by the fetch mock.
 *  - Global fetch is stubbed with vi.stubGlobal to mock backend calls
 *    (GET /v1/auth/me for token validation, and governance endpoints for
 *    tool calls).
 *  - The server is bound to port 0 (OS-assigned) so tests run in parallel
 *    without port conflicts.
 */
import http from "node:http";
import { describe, it, expect, vi, beforeAll, afterAll, beforeEach } from "vitest";
import { createHttpServer, sessionAuth } from "./server.js";

// ── HTTP helpers ─────────────────────────────────────────────────────────

interface TestResponse {
  status: number;
  headers: http.IncomingHttpHeaders;
  body: unknown;
}

function httpRequest(
  method: string,
  baseUrl: string,
  path: string,
  reqHeaders: Record<string, string> = {},
  body?: unknown,
): Promise<TestResponse> {
  return new Promise((resolve, reject) => {
    const parsed = new URL(path, baseUrl);
    const bodyStr = body !== undefined ? JSON.stringify(body) : undefined;

    const opts: http.RequestOptions = {
      hostname: parsed.hostname,
      port: Number(parsed.port),
      path: parsed.pathname,
      method,
      headers: {
        "Content-Type": "application/json",
        // MCP Streamable HTTP requires Accept: application/json (or text/event-stream)
        // to signal how the client wants to receive the response.
        "Accept": "application/json, text/event-stream",
        ...(bodyStr ? { "Content-Length": String(Buffer.byteLength(bodyStr)) } : {}),
        ...reqHeaders,
      },
    };

    const req = http.request(opts, (res) => {
      const chunks: Buffer[] = [];
      res.on("data", (c: Buffer) => chunks.push(c));
      res.on("end", () => {
        const raw = Buffer.concat(chunks).toString("utf-8");
        let parsedBody: unknown = null;
        try {
          parsedBody = raw ? JSON.parse(raw) : null;
        } catch {
          parsedBody = raw;
        }
        resolve({ status: res.statusCode ?? 0, headers: res.headers, body: parsedBody });
      });
    });

    req.on("error", reject);
    if (bodyStr) req.write(bodyStr);
    req.end();
  });
}

function post(
  baseUrl: string,
  path: string,
  body: unknown,
  headers: Record<string, string> = {},
): Promise<TestResponse> {
  return httpRequest("POST", baseUrl, path, headers, body);
}

function get(baseUrl: string, path: string): Promise<TestResponse> {
  return httpRequest("GET", baseUrl, path);
}

// ── MCP protocol helpers ─────────────────────────────────────────────────

const INIT_BODY = {
  jsonrpc: "2.0",
  method: "initialize",
  params: {
    protocolVersion: "2024-11-05",
    capabilities: {},
    clientInfo: { name: "test-client", version: "1.0.0" },
  },
  id: 1,
};

/** Mock /v1/auth/me for a valid token. */
function mockValidToken(mockFetch: ReturnType<typeof vi.fn>, orgId = 42): void {
  mockFetch.mockResolvedValueOnce({
    ok: true,
    status: 200,
    json: async () => ({ user: { id: 1, email: "dev@example.com", org_id: orgId } }),
  } as Response);
}

/** Mock /v1/auth/me for an invalid/expired token. */
function mockInvalidToken(
  mockFetch: ReturnType<typeof vi.fn>,
  detail = "Invalid token",
): void {
  mockFetch.mockResolvedValueOnce({
    ok: false,
    status: 401,
    json: async () => ({ detail }),
  } as Response);
}

// ── Test suite ────────────────────────────────────────────────────────────

describe("MCP Gateway Authentication", () => {
  let server: http.Server;
  let baseUrl: string;
  let mockFetch: ReturnType<typeof vi.fn>;

  beforeAll(async () => {
    mockFetch = vi.fn();
    vi.stubGlobal("fetch", mockFetch);

    server = createHttpServer();

    await new Promise<void>((resolve) => {
      server.listen(0, () => {
        const addr = server.address() as { port: number };
        baseUrl = `http://localhost:${addr.port}`;
        resolve();
      });
    });
  });

  afterAll(async () => {
    vi.unstubAllGlobals();
    await new Promise<void>((resolve, reject) =>
      server.close((err) => (err ? reject(err) : resolve())),
    );
  });

  beforeEach(() => {
    mockFetch.mockReset();
  });

  // ── 1: No Authorization header ───────────────────────────────────────────

  it("rejects initialize with no Authorization header", async () => {
    const res = await post(baseUrl, "/mcp", INIT_BODY);

    expect(res.status).toBe(401);
    const body = res.body as Record<string, unknown>;
    expect(body.jsonrpc).toBe("2.0");

    const err = body.error as Record<string, unknown>;
    expect(err.code).toBe(-32001);
    expect(String(err.message)).toContain("Authorization");

    // Backend should never be contacted for a missing header
    expect(mockFetch).not.toHaveBeenCalled();
  });

  // ── 2: Invalid token ─────────────────────────────────────────────────────

  it("rejects initialize with an invalid token", async () => {
    mockInvalidToken(mockFetch, "Invalid token");

    const res = await post(baseUrl, "/mcp", INIT_BODY, {
      Authorization: "Bearer bad_token",
    });

    expect(res.status).toBe(401);
    const err = (res.body as Record<string, unknown>).error as Record<string, unknown>;
    expect(err.code).toBe(-32001);
    expect(err.message).toBe("Invalid token");

    // Exactly one call to /v1/auth/me
    expect(mockFetch).toHaveBeenCalledOnce();
    expect(mockFetch.mock.calls[0][0]).toContain("/v1/auth/me");
  });

  // ── 3: Expired token ─────────────────────────────────────────────────────

  it("rejects initialize with an expired token", async () => {
    mockInvalidToken(mockFetch, "Token has expired");

    const res = await post(baseUrl, "/mcp", INIT_BODY, {
      Authorization: "Bearer expired_jwt",
    });

    expect(res.status).toBe(401);
    const err = (res.body as Record<string, unknown>).error as Record<string, unknown>;
    expect(err.message).toBe("Token has expired");
  });

  // ── 4: Valid token — session created ─────────────────────────────────────

  it("creates an MCP session with a valid token", async () => {
    mockValidToken(mockFetch, 42);

    const res = await post(baseUrl, "/mcp", INIT_BODY, {
      Authorization: "Bearer ct_sk_valid_token",
    });

    // The MCP Streamable HTTP transport may respond with SSE (text/event-stream)
    // for initialize. We check that the session was created via the header.
    expect(res.status).toBe(200);
    const sessionId = res.headers["mcp-session-id"] as string;
    expect(sessionId).toBeTruthy();

    // Exactly one call to /v1/auth/me
    expect(mockFetch).toHaveBeenCalledOnce();
    expect(mockFetch.mock.calls[0][0]).toContain("/v1/auth/me");
  });

  // ── 5: Auth stored in session map ────────────────────────────────────────
  //
  // Confirms that the token is stored under the session ID so that tool
  // handlers can retrieve it via sessionAuth[sessionId].

  it("stores auth header in sessionAuth after successful init", async () => {
    const token = "Bearer ct_sk_storage_test";
    mockValidToken(mockFetch, 7);

    const res = await post(baseUrl, "/mcp", INIT_BODY, { Authorization: token });

    expect(res.status).toBe(200);
    const sessionId = res.headers["mcp-session-id"] as string;
    expect(sessionId).toBeTruthy();

    // The token must be directly accessible to tool handlers
    expect(sessionAuth[sessionId]).toBe(token);
  });

  // ── 6: Token refresh updates session auth ────────────────────────────────
  //
  // When a subsequent request arrives for an existing session with a new
  // Authorization header, sessionAuth is updated (supports token rotation).

  it("updates sessionAuth when a new token is sent on an existing session", async () => {
    mockValidToken(mockFetch, 99);

    const initRes = await post(baseUrl, "/mcp", INIT_BODY, {
      Authorization: "Bearer ct_sk_old_token",
    });
    expect(initRes.status).toBe(200);
    const sessionId = initRes.headers["mcp-session-id"] as string;
    expect(sessionAuth[sessionId]).toBe("Bearer ct_sk_old_token");

    // Send a follow-up notification with a refreshed token
    const notifBody = {
      jsonrpc: "2.0",
      method: "notifications/initialized",
      params: {},
    };
    await post(baseUrl, "/mcp", notifBody, {
      "mcp-session-id": sessionId,
      Authorization: "Bearer ct_sk_new_token",
    });

    expect(sessionAuth[sessionId]).toBe("Bearer ct_sk_new_token");
  });

  // ── 7: Backend unreachable — fail-open mode ──────────────────────────────

  it("allows session when backend is unreachable and CT_MCP_FAIL_OPEN=true", async () => {
    const original = process.env.CT_MCP_FAIL_OPEN;
    process.env.CT_MCP_FAIL_OPEN = "true";

    try {
      mockFetch.mockRejectedValueOnce(new Error("ECONNREFUSED"));

      const res = await post(baseUrl, "/mcp", INIT_BODY, {
        Authorization: "Bearer ct_sk_any",
      });

      expect(res.status).toBe(200);
      expect(res.headers["mcp-session-id"]).toBeTruthy();
    } finally {
      if (original === undefined) {
        delete process.env.CT_MCP_FAIL_OPEN;
      } else {
        process.env.CT_MCP_FAIL_OPEN = original;
      }
    }
  });

  // ── 8: Backend unreachable — fail-closed (default) ───────────────────────

  it("rejects session when backend is unreachable and CT_MCP_FAIL_OPEN is not set", async () => {
    const original = process.env.CT_MCP_FAIL_OPEN;
    delete process.env.CT_MCP_FAIL_OPEN;

    try {
      mockFetch.mockRejectedValueOnce(new Error("ECONNREFUSED"));

      const res = await post(baseUrl, "/mcp", INIT_BODY, {
        Authorization: "Bearer ct_sk_any",
      });

      expect(res.status).toBe(401);
      const err = (res.body as Record<string, unknown>).error as Record<string, unknown>;
      expect(String(err.message)).toContain("unavailable");
    } finally {
      if (original !== undefined) {
        process.env.CT_MCP_FAIL_OPEN = original;
      }
    }
  });

  // ── 9: /health endpoint requires no auth ─────────────────────────────────

  it("health endpoint is accessible without authentication", async () => {
    const res = await get(baseUrl, "/health");

    expect(res.status).toBe(200);
    expect((res.body as Record<string, unknown>).ok).toBe(true);
    expect(mockFetch).not.toHaveBeenCalled();
  });

  // ── 10: /status endpoint requires no auth ────────────────────────────────

  it("status endpoint is accessible without authentication", async () => {
    const res = await get(baseUrl, "/status");

    expect(res.status).toBe(200);
    expect((res.body as Record<string, unknown>).ok).toBe(true);
  });

  // ── 11: Unknown route returns 404 ────────────────────────────────────────

  it("returns 404 for unknown routes", async () => {
    const res = await get(baseUrl, "/unknown");
    expect(res.status).toBe(404);
  });

  // ── 12: Initialize with a stale session id creates a fresh session ───────

  it("creates a new session when initialize is sent with a stale session id", async () => {
    mockValidToken(mockFetch, 55);

    const res = await post(baseUrl, "/mcp", INIT_BODY, {
      Authorization: "Bearer ct_sk_valid_token",
      "mcp-session-id": "00000000-0000-0000-0000-000000000000",
    });

    expect(res.status).toBe(200);
    const sessionId = res.headers["mcp-session-id"] as string;
    expect(sessionId).toBeTruthy();
    expect(sessionId).not.toBe("00000000-0000-0000-0000-000000000000");
    expect(sessionAuth[sessionId]).toBe("Bearer ct_sk_valid_token");
  });

  // ── 13: POST to /mcp without session ID and without initialize body ───────

  it("returns 400 for a non-initialize POST with no session ID", async () => {
    mockValidToken(mockFetch);

    const res = await post(
      baseUrl,
      "/mcp",
      { jsonrpc: "2.0", method: "tools/call", params: {}, id: 9 },
      { Authorization: "Bearer ct_sk_valid" },
    );

    expect(res.status).toBe(400);
    const err = (res.body as Record<string, unknown>).error as Record<string, unknown>;
    expect(err.code).toBe(-32000);
  });

  // ── 14: Correct request ID echoed back in error responses ────────────────

  it("echoes the JSON-RPC request id in auth error responses", async () => {
    const bodyWithId = { ...INIT_BODY, id: 42 };
    const res = await post(baseUrl, "/mcp", bodyWithId);

    expect(res.status).toBe(401);
    expect((res.body as Record<string, unknown>).id).toBe(42);
  });
});
