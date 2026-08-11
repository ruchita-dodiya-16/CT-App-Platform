/**
 * CognitivTrust MCP Gateway
 *
 * Consolidated MCP + Hook handler. Exposes:
 *  - HTTP /health, /status
 *  - Streamable HTTP /mcp (MCP protocol)
 *  - Hook analysis endpoint /hook/analyze
 *
 * Forwards governance requests to the Python backend API.
 *
 * Authentication: every MCP session initialization requires a valid
 * Authorization header. The token is validated against GET /v1/auth/me
 * before a session is created. Requests without a token, or with an
 * invalid/expired token, are rejected with a 401 JSON-RPC error.
 */
import http from "node:http";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { isInitializeRequest } from "@modelcontextprotocol/sdk/types.js";
import { loadGatewayEnv } from "./env.js";
import { handleHook } from "./hookHandler.js";
import { logger, validateToken } from "./utils.js";
import { registerTools } from "./mcpServer.js";

const loadedEnvFiles = loadGatewayEnv();
const API_HOST = process.env.API_HOST || "backend";
const API_PORT = Number.parseInt(process.env.API_PORT || "8000", 10);
const PORT = Number.parseInt(process.env.SSE_PORT || "7001", 10);

export const BACKEND_URL = `http://${API_HOST}:${API_PORT}`;

const transports: Record<string, StreamableHTTPServerTransport> = {};
export const sessionAuth: Record<string, string> = {};
export const sessionOrgIds: Record<string, number> = {};
// Repo RBAC caches. Populated on session init from ``/v1/auth/me`` so
// every ``brain.*`` tool dispatch can answer ``can this caller read
// repo X?`` without a second backend round-trip. ``mode === "all"`` is
// the legacy fallthrough and means "no allowlist enforcement".
export const sessionRepoScopes: Record<string, string[]> = {};
export const sessionRepoAccessMode: Record<string, "all" | "allowlist"> = {};

// ── Helpers ──────────────────────────────────────────────────────────────

function jsonRpcError(id: unknown, code: number, message: string): string {
  return JSON.stringify({ jsonrpc: "2.0", error: { code, message }, id: id ?? null });
}

function createMcpServerInstance(): McpServer {
  const mcp = new McpServer(
    { name: "ct-mcp-gateway", version: "1.0.0" },
    { capabilities: { tools: {} } },
  );
  registerTools(mcp);
  return mcp;
}

function collectBody(req: http.IncomingMessage): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on("data", (c: Buffer) => chunks.push(c));
    req.on("end", () => {
      try {
        resolve(JSON.parse(Buffer.concat(chunks).toString("utf-8")));
      } catch {
        resolve(undefined);
      }
    });
    req.on("error", reject);
  });
}

// ── MCP handler ──────────────────────────────────────────────────────────

async function handleMcp(req: http.IncomingMessage, res: http.ServerResponse): Promise<void> {
  const sessionId = req.headers["mcp-session-id"] as string | undefined;
  const authHeader = req.headers["authorization"] as string | undefined;

  // Refresh stored auth for existing sessions when a token is provided
  // (supports transparent token rotation without session teardown).
  if (sessionId && authHeader) {
    sessionAuth[sessionId] = authHeader;
  }

  if (req.method === "GET") {
    if (sessionId && transports[sessionId]) {
      await transports[sessionId].handleRequest(req, res);
      return;
    }
    res.writeHead(400, { "Content-Type": "application/json" });
    res.end(jsonRpcError(null, -32000, "No valid session"));
    return;
  }

  if (req.method === "DELETE") {
    if (sessionId && transports[sessionId]) {
      await transports[sessionId].handleRequest(req, res);
      return;
    }
    res.writeHead(400, { "Content-Type": "application/json" });
    res.end(jsonRpcError(null, -32000, "No valid session"));
    return;
  }

  if (req.method !== "POST") {
    res.writeHead(405);
    res.end("Method Not Allowed");
    return;
  }

  const body = await collectBody(req);

  // Dispatch to existing session
  if (sessionId && transports[sessionId]) {
    await transports[sessionId].handleRequest(req, res, body);
    return;
  }

  // ── New session initialization ────────────────────────────────────────
  // Accept initialize even when the client sends a stale mcp-session-id
  // (common after server_disabled toggles or gateway restarts cleared the map).
  if (isInitializeRequest(body)) {
    if (sessionId && !transports[sessionId]) {
      logger.info(`MCP initialize: ignoring stale session id ${sessionId}`);
      delete req.headers["mcp-session-id"];
    }
    const requestId = (body as Record<string, unknown>)?.id ?? null;

    // Require Authorization header before any session work
    if (!authHeader) {
      logger.warn("MCP initialize rejected: missing Authorization header");
      res.writeHead(401, { "Content-Type": "application/json" });
      res.end(jsonRpcError(requestId, -32001, "Authorization header required"));
      return;
    }

    // Validate token against backend /v1/auth/me
    const validation = await validateToken(authHeader);
    if (!validation.valid) {
      logger.warn(`MCP initialize rejected: ${validation.error}`);
      res.writeHead(401, { "Content-Type": "application/json" });
      res.end(jsonRpcError(requestId, -32001, validation.error ?? "Unauthorized"));
      return;
    }

    logger.info(`MCP initialize: token valid, org_id=${validation.orgId ?? "unknown"}`);

    const transport = new StreamableHTTPServerTransport({
      sessionIdGenerator: () => randomUUID(),
      onsessioninitialized: (sid) => {
        logger.info(`MCP session initialized: ${sid}`);
        transports[sid] = transport;
        sessionAuth[sid] = authHeader;
        if (validation.orgId) {
          sessionOrgIds[sid] = validation.orgId;
        }
        sessionRepoScopes[sid] = validation.repoScopes ?? [];
        sessionRepoAccessMode[sid] = validation.repoAccessMode ?? "all";
      },
    });

    transport.onclose = () => {
      const sid = transport.sessionId;
      if (sid && transports[sid]) {
        logger.info(`MCP session closed: ${sid}`);
        delete transports[sid];
        delete sessionAuth[sid];
        delete sessionOrgIds[sid];
        delete sessionRepoScopes[sid];
        delete sessionRepoAccessMode[sid];
      }
    };

    const mcp = createMcpServerInstance();
    await mcp.connect(transport);
    await transport.handleRequest(req, res, body);
    return;
  }

  res.writeHead(400, { "Content-Type": "application/json" });
  res.end(jsonRpcError(null, -32000, "Bad Request: No valid session ID"));
}

// ── HTTP server factory ──────────────────────────────────────────────────

/**
 * Create and return the HTTP server without starting it.
 * Exported so integration tests can bind it to a random port.
 */
export function createHttpServer(): http.Server {
  return http.createServer(async (req, res) => {
    const url = new URL(req.url || "/", `http://localhost`);

    if (url.pathname === "/health") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ ok: true, service: "mcp-gateway" }));
      return;
    }

    if (url.pathname === "/status") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ ok: true, backend: BACKEND_URL, uptime: process.uptime() }));
      return;
    }

    if (req.method === "POST" && url.pathname === "/hook/analyze") {
      await handleHook(req, res);
      return;
    }

    if (url.pathname === "/mcp") {
      await handleMcp(req, res);
      return;
    }

    res.writeHead(404);
    res.end("Not Found");
  });
}

// ── Entry point ──────────────────────────────────────────────────────────

async function main() {
  if (loadedEnvFiles.length > 0) {
    logger.info(`Loaded MCP gateway env files: ${loadedEnvFiles.join(", ")}`);
  }
  logger.info(`MCP Gateway starting — backend=${BACKEND_URL}`);

  const httpServer = createHttpServer();
  httpServer.listen(PORT, () => {
    logger.info(`MCP Gateway listening on :${PORT}`);
  });

  process.on("SIGINT", async () => {
    logger.info("Shutting down...");
    for (const sid of Object.keys(transports)) {
      await transports[sid].close();
      delete transports[sid];
    }
    process.exit(0);
  });
}

// Only auto-start when executed directly as the entry point.
// When imported as a module (e.g. in tests) main() is not called.
const isEntryPoint = process.argv[1] === fileURLToPath(import.meta.url);
if (isEntryPoint) {
  main().catch((err) => {
    logger.error("Fatal error", err);
    process.exit(1);
  });
}
