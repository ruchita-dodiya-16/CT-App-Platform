/**
 * Brain MCP server — registers 5 tools that proxy to brain-api.
 *
 * Auth: each tool call carries the caller's JWT in the `Authorization` header
 * (set by the MCP host in `extra.requestInfo.headers.authorization`). We
 * forward that exact JWT to brain-api so org_id RBAC is enforced server-side.
 */

import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import {
  CallToolRequestSchema,
  ListToolsRequestSchema,
} from '@modelcontextprotocol/sdk/types.js';
import winston from 'winston';

import { loadEnv } from './env.js';
import { allTools } from './tools/index.js';

const env = loadEnv();
// MCP stdio transport reserves stdout for JSON-RPC frames; logs MUST go to
// stderr or the host (Cursor / Claude Code) will treat them as malformed
// protocol messages and disconnect.
const logger = winston.createLogger({
  level: process.env.BRAIN_LOG_LEVEL ?? 'info',
  format: winston.format.json(),
  transports: [new winston.transports.Console({ stderrLevels: ['error', 'warn', 'info', 'debug', 'verbose', 'silly'] })],
});

function jwtFromExtra(extra: unknown): string {
  const headers = (extra as { requestInfo?: { headers?: Record<string, unknown> } })
    ?.requestInfo?.headers;
  const auth = headers?.authorization ?? headers?.Authorization;
  const value = Array.isArray(auth) ? auth[0] : auth;
  if (typeof value === 'string' && value.toLowerCase().startsWith('bearer ')) {
    return value.slice(7);
  }
  return env.defaultJwt;
}

const server = new Server(
  { name: env.serverName, version: env.serverVersion },
  { capabilities: { tools: {} } },
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({
  tools: allTools.map((t) => ({
    name: t.name,
    description: t.description,
    inputSchema: t.inputSchema,
  })),
}));

server.setRequestHandler(CallToolRequestSchema, async (req, extra) => {
  const tool = allTools.find((t) => t.name === req.params.name);
  if (!tool) {
    return {
      isError: true,
      content: [{ type: 'text', text: `unknown tool: ${req.params.name}` }],
    };
  }
  const jwt = jwtFromExtra(extra);
  const started = Date.now();
  try {
    const result = await tool.invoke(req.params.arguments ?? {}, jwt);
    logger.info('brain_mcp.tool_ok', {
      tool: tool.name,
      latency_ms: Date.now() - started,
    });
    return {
      content: [{ type: 'text', text: JSON.stringify(result, null, 2) }],
    };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    logger.error('brain_mcp.tool_err', {
      tool: tool.name,
      err: message,
      latency_ms: Date.now() - started,
    });
    return {
      isError: true,
      content: [{ type: 'text', text: `error: ${message}` }],
    };
  }
});

async function main(): Promise<void> {
  const transport = new StdioServerTransport();
  await server.connect(transport);
  logger.info('brain_mcp.ready', {
    tools: allTools.map((t) => t.name),
    api: env.brainApiUrl,
  });
}

main().catch((err) => {
  logger.error('brain_mcp.fatal', { err: err instanceof Error ? err.message : String(err) });
  process.exit(1);
});
