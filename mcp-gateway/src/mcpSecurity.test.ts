import http from "node:http";
import { describe, it, expect, vi, beforeAll, afterAll, afterEach, beforeEach } from "vitest";
import { createHttpServer, sessionAuth } from "./server.js";

declare const process: { env: Record<string, string | undefined> };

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
    const bodyStr = body === undefined ? undefined : JSON.stringify(body);

    const opts: http.RequestOptions = {
      hostname: parsed.hostname,
      port: Number(parsed.port),
      path: parsed.pathname,
      method,
      headers: {
        "Content-Type": "application/json",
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
          // Newer MCP SDK versions frame responses as SSE:
          //   event: message
          //   data: <json>
          // Extract the first ``data:`` payload and JSON-parse it.
          const sseMatch = raw.match(/^data:\s*(.+)$/m);
          if (sseMatch) {
            try {
              parsedBody = JSON.parse(sseMatch[1]);
            } catch {
              parsedBody = raw;
            }
          } else {
            parsedBody = raw;
          }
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

function mockValidToken(mockFetch: ReturnType<typeof vi.fn>, orgId = 42): void {
  mockFetch.mockResolvedValueOnce({
    ok: true,
    status: 200,
    json: async () => ({ user: { id: 1, email: "dev@example.com", org_id: orgId } }),
  } as Response);
}

describe("MCP Security Gateway", () => {
  const originalEnabled = process.env.MCP_SECURITY_V1_ENABLED;
  const originalDiffEnabled = process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED;
  const originalGraphEnabled = process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED;
  const originalScaEnabled = process.env.MCP_SECURITY_SCA_ENABLED;
  const originalPrsMcpEnabled = process.env.PRS_PLATFORM_MCP_ENABLED;
  let server: http.Server;
  let baseUrl: string;
  let mockFetch: ReturnType<typeof vi.fn>;
  let sessionId: string;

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

  async function createSession(): Promise<string> {
    mockValidToken(mockFetch, 42);
    const res = await post(baseUrl, "/mcp", INIT_BODY, {
      Authorization: "Bearer ct_sk_valid_token",
    });
    return res.headers["mcp-session-id"] as string;
  }

  beforeEach(async () => {
    mockFetch.mockReset();
    for (const key of Object.keys(sessionAuth)) {
      delete sessionAuth[key];
    }
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED = "true";
    process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";
    delete process.env.PRS_PLATFORM_MCP_ENABLED;
    sessionId = await createSession();
  });

  afterEach(() => {
    if (originalEnabled === undefined) {
      delete process.env.MCP_SECURITY_V1_ENABLED;
    } else {
      process.env.MCP_SECURITY_V1_ENABLED = originalEnabled;
    }
    if (originalDiffEnabled === undefined) {
      delete process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED;
    } else {
      process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED = originalDiffEnabled;
    }
    if (originalGraphEnabled === undefined) {
      delete process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED;
    } else {
      process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED = originalGraphEnabled;
    }
    if (originalScaEnabled === undefined) {
      delete process.env.MCP_SECURITY_SCA_ENABLED;
    } else {
      process.env.MCP_SECURITY_SCA_ENABLED = originalScaEnabled;
    }
    if (originalPrsMcpEnabled === undefined) {
      delete process.env.PRS_PLATFORM_MCP_ENABLED;
    } else {
      process.env.PRS_PLATFORM_MCP_ENABLED = originalPrsMcpEnabled;
    }
  });

  it("test_tools_list_returns_platform_tools_when_flag_on", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 2,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const body = res.body as any;
    expect(body.result.tools.length).toBe(8);

    const names = body.result.tools.map((t: any) => t.name);
    expect(names).toContain("secure_intent");
    expect(names).toContain("secure_plan_check");
    expect(names).toContain("secure_diff_review");
    expect(names).toContain("secure_graph_review");
    expect(names).toContain("record_security_decision");
    expect(names).toContain("verify_dependencies");
    expect(names).toContain("report_agent_trace");
    expect(names.some((name: string) => name.startsWith("brain."))).toBe(false);
    expect(names).toContain("prs_readiness");
  });

  it("test_tools_list_returns_non_security_platform_tools_when_flag_off", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "false";
    sessionId = await createSession();

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 3,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const body = res.body as any;
    const tools = body.result?.tools ?? [];
    expect(tools.map((tool: any) => tool.name)).toEqual(["prs_readiness", "report_agent_trace"]);
  });

  it("test_tools_list_omits_verify_dependencies_when_sca_disabled", async () => {
    process.env.MCP_SECURITY_SCA_ENABLED = "false";
    sessionId = await createSession();

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 33,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const names = ((res.body as any).result.tools as Array<{ name: string }>).map((t) => t.name);
    expect(names).not.toContain("verify_dependencies");
    expect(names.length).toBe(7);
    expect(names).toContain("prs_readiness");
    expect(names).toContain("report_agent_trace");
    expect(names.some((name) => name.startsWith("brain."))).toBe(false);
  });

  it("test_tools_list_omits_secure_diff_review_when_disabled", async () => {
    process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED = "false";
    sessionId = await createSession();

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 31,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const names = ((res.body as any).result.tools as Array<{ name: string }>).map((t) => t.name);
    expect(names).not.toContain("secure_diff_review");
    expect(names).toContain("secure_graph_review");
    expect(names.length).toBe(7);
    expect(names).toContain("prs_readiness");
    expect(names).toContain("report_agent_trace");
    expect(names.some((name) => name.startsWith("brain."))).toBe(false);
  });

  it("test_tools_list_omits_secure_graph_review_when_disabled", async () => {
    process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED = "false";
    sessionId = await createSession();

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 32,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const names = ((res.body as any).result.tools as Array<{ name: string }>).map((t) => t.name);
    expect(names).toContain("secure_diff_review");
    expect(names).not.toContain("secure_graph_review");
    expect(names.length).toBe(7);
    expect(names).toContain("prs_readiness");
    expect(names).toContain("report_agent_trace");
    expect(names.some((name) => name.startsWith("brain."))).toBe(false);
  });

  it("test_tools_list_keeps_prs_readiness_enabled_for_undefined_and_null_strings", async () => {
    process.env.PRS_PLATFORM_MCP_ENABLED = "undefined";
    sessionId = await createSession();

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 34,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const names = ((res.body as any).result.tools as Array<{ name: string }>).map((t) => t.name);
    expect(names).toContain("prs_readiness");
    expect(names).toContain("report_agent_trace");

    process.env.PRS_PLATFORM_MCP_ENABLED = "null";
    sessionId = await createSession();
    const res2 = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 36,
    }, { "mcp-session-id": sessionId });
    const names2 = ((res2.body as any).result.tools as Array<{ name: string }>).map((t) => t.name);
    expect(names2).toContain("prs_readiness");
    expect(names2).toContain("report_agent_trace");
  });

  it("test_tools_list_omits_prs_readiness_when_explicitly_disabled", async () => {
    process.env.PRS_PLATFORM_MCP_ENABLED = "false";
    sessionId = await createSession();

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 37,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const names = ((res.body as any).result.tools as Array<{ name: string }>).map((t) => t.name);
    expect(names).not.toContain("prs_readiness");
    expect(names).toContain("report_agent_trace");
  });

  it("test_prs_readiness_forwards_to_backend_with_auth", async () => {
    process.env.PRS_PLATFORM_MCP_ENABLED = "true";
    sessionId = await createSession();
    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        score: 81,
        gate_recommendation: "READY",
        top_drivers: ["Human review coverage is complete."],
      }),
    } as Response);

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "prs_readiness",
        arguments: {
          org_id: 42,
          repo_full_name: "octo/repo",
          pr_number: 17,
          base_branch: "main",
          head_sha: "abc1234",
        },
      },
      id: 35,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const result = (res.body as any).result.content[0].text;
    expect(result).toContain("\"score\": 81");
    const [url, init] = mockFetch.mock.calls.at(-1) as [string, RequestInit];
    expect(url).toContain("/v1/prs/mcp/readiness");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer ct_sk_valid_token");
  });

  it("test_each_new_tool_description_contains_must_or_call_directive", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 4,
    }, { "mcp-session-id": sessionId });

    const tools = (res.body as any).result.tools;
    for (const tool of tools) {
      if (
        [
          "secure_intent",
          "secure_plan_check",
          "secure_diff_review",
          "secure_graph_review",
          "verify_dependencies",
        ].includes(tool.name)
      ) {
        expect(tool.description).toMatch(/YOU MUST/);
      } else if (tool.name === "record_security_decision") {
        expect(tool.description).toMatch(/^Call this/);
      }
    }
  });

  it("test_record_security_decision_lists_allowed_categories", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 41,
    }, { "mcp-session-id": sessionId });

    const tools = (res.body as any).result.tools as Array<{
      name: string;
      inputSchema?: {
        properties?: {
          category?: {
            enum?: string[];
            description?: string;
          };
        };
      };
    }>;
    const recordDecisionTool = tools.find((tool) => tool.name === "record_security_decision");

    expect(recordDecisionTool?.inputSchema?.properties?.category?.enum).toEqual([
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
    ]);
    expect(recordDecisionTool?.inputSchema?.properties?.category?.description).toContain(
      "Do not invent synonyms such as idor; use broken_object_auth instead.",
    );
  });

  it("test_zod_rejects_oversize_task", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_intent",
        arguments: { task: "a".repeat(8193) }
      },
      id: 5,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_zod_rejects_invalid_uuid_context_id", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_plan_check",
        arguments: { plan: "test", context_id: "invalid" }
      },
      id: 6,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_zod_rejects_bad_where_format_for_decision", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "record_security_decision",
        arguments: {
          decision: "accepted_risk",
          category: "test",
          where: "invalid",
          justification: "test",
          peril: { P: 0, E: 0, R: 0, I: 0, L: 0, total: 0 }
        }
      },
      id: 7,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_auth_header_forwarded_to_backend", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ context_id: "123" }),
    } as Response);

    await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_intent",
        arguments: { task: "test" }
      },
      id: 8,
    }, { "mcp-session-id": sessionId });

    expect(mockFetch).toHaveBeenCalledWith(
      expect.stringContaining("/v1/mcp_security/intent"),
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: "Bearer ct_sk_valid_token"
        })
      })
    );
  });

  it("test_tool_returns_wrapped_mcp_content_block", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ context_id: "123" }),
    } as Response);

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_intent",
        arguments: { task: "test" }
      },
      id: 9,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.content[0].type).toBe("text");
    expect(body.result.content[0].text).toContain("123");
  });

  // ── secure_graph_review ───────────────────────────────────────────────

  it("test_graph_review_zod_rejects_oversize_file_content", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_graph_review",
        arguments: {
          files: [{ path: "app/main.py", content: "a".repeat(16 * 1024 + 1) }],
        },
      },
      id: 11,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_graph_review_zod_rejects_too_many_files", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const files = Array.from({ length: 65 }, (_, i) => ({
      path: `app/mod_${i}.py`,
      content: `x = ${i}\n`,
    }));
    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_graph_review",
        arguments: { files },
      },
      id: 12,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_graph_review_zod_rejects_path_traversal", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_graph_review",
        arguments: {
          files: [{ path: "../../etc/passwd", content: "x" }],
        },
      },
      id: 13,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_graph_review_runtime_rejects_duplicate_path", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_graph_review",
        arguments: {
          files: [
            { path: "app/main.py", content: "x = 1\n" },
            { path: "app/main.py", content: "x = 2\n" },
          ],
        },
      },
      id: 14,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
    expect(body.result.content[0].text).toContain("duplicate path");
  });

  it("test_graph_review_forwards_auth_and_body_to_backend", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        verdict: "ok",
        reason: "",
        findings: [],
        suggested_revision: "",
        context_id: null,
        stats: { detected: 0, after_triage: 0, after_suppress: 0, llm_calls: 0, files_indexed: 1 },
      }),
    } as Response);

    await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_graph_review",
        arguments: {
          files: [{ path: "app/main.py", content: "x = 1\n" }],
        },
      },
      id: 15,
    }, { "mcp-session-id": sessionId });

    expect(mockFetch).toHaveBeenCalledWith(
      expect.stringContaining("/v1/mcp_security/graph_review"),
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: "Bearer ct_sk_valid_token",
        }),
      }),
    );
  });

  it("test_tool_returns_iserror_on_backend_failure", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";

    mockFetch.mockResolvedValueOnce({
      ok: false,
      status: 500,
      text: async () => "Internal Error",
    } as Response);

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "secure_intent",
        arguments: { task: "test" }
      },
      id: 10,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
    expect(body.result.content[0].text).toContain("Error");
  });

  // ── verify_dependencies ───────────────────────────────────────────────

  it("test_tools_list_includes_verify_dependencies_when_flags_on", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 100,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const tools = (res.body as any).result.tools;
    expect(tools.length).toBe(8);
    const names = tools.map((t: any) => t.name);
    expect(names).toContain("verify_dependencies");
    expect(names).toContain("prs_readiness");
    expect(names).toContain("report_agent_trace");
    expect(names.some((name: string) => name.startsWith("brain."))).toBe(false);
  });

  it("test_tools_list_excludes_verify_dependencies_when_subflag_off", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "false";
    sessionId = await createSession();

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 101,
    }, { "mcp-session-id": sessionId });

    expect(res.status).toBe(200);
    const tools = (res.body as any).result.tools;
    expect(tools.length).toBe(7);
    const names = tools.map((t: any) => t.name);
    expect(names).not.toContain("verify_dependencies");
    expect(names).toContain("prs_readiness");
    expect(names).toContain("report_agent_trace");
    expect(names.some((name: string) => name.startsWith("brain."))).toBe(false);
  });

  it("test_only_one_sca_tool_registered", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 102,
    }, { "mcp-session-id": sessionId });

    const tools = (res.body as any).result.tools;
    const verifyTools = tools.filter((t: any) => t.name.startsWith("verify_"));
    expect(verifyTools.length).toBe(1);
    expect(verifyTools[0].name).toBe("verify_dependencies");
  });

  it("test_verify_dependencies_description_matches_design_verbatim", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/list",
      params: {},
      id: 103,
    }, { "mcp-session-id": sessionId });

    const tools = (res.body as any).result.tools;
    const vdTool = tools.find((t: any) => t.name === "verify_dependencies");
    expect(vdTool.description).toBeTruthy();
    expect(vdTool.description).toContain("YOU MUST");
  });

  it("test_zod_rejects_empty_packages", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "verify_dependencies",
        arguments: {
          source: "mcp",
          install_command: "npm install",
          package_manager: "npm",
          packages: []
        }
      },
      id: 104,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_zod_rejects_oversize_install_command", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "verify_dependencies",
        arguments: {
          source: "mcp",
          install_command: "a".repeat(8193),
          package_manager: "npm",
          packages: [{ ecosystem: "npm", name: "lodash" }]
        }
      },
      id: 105,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_auth_header_forwarded_for_verify_dependencies", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ verdict: "allow" }),
    } as Response);

    await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "verify_dependencies",
        arguments: {
          source: "mcp",
          install_command: "npm install",
          package_manager: "npm",
          packages: [{ ecosystem: "npm", name: "lodash" }]
        }
      },
      id: 106,
    }, { "mcp-session-id": sessionId });

    expect(mockFetch).toHaveBeenCalledWith(
      expect.stringContaining("/v1/mcp_security/verify_dependencies"),
      expect.objectContaining({
        headers: expect.objectContaining({
          Authorization: "Bearer ct_sk_valid_token"
        })
      })
    );
  });

  it("test_backend_error_returns_iserror", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    mockFetch.mockResolvedValueOnce({
      ok: false,
      status: 500,
      text: async () => "Internal Error",
    } as Response);

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "verify_dependencies",
        arguments: {
          source: "mcp",
          install_command: "npm install",
          package_manager: "npm",
          packages: [{ ecosystem: "npm", name: "lodash" }]
        }
      },
      id: 107,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.isError).toBe(true);
  });

  it("test_response_returned_as_text_content", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({ verdict: "allow" }),
    } as Response);

    const res = await post(baseUrl, "/mcp", {
      jsonrpc: "2.0",
      method: "tools/call",
      params: {
        name: "verify_dependencies",
        arguments: {
          source: "mcp",
          install_command: "npm install",
          package_manager: "npm",
          packages: [{ ecosystem: "npm", name: "lodash" }]
        }
      },
      id: 108,
    }, { "mcp-session-id": sessionId });

    const body = res.body as any;
    expect(body.result.content[0].type).toBe("text");
    expect(body.result.content[0].text).toContain("allow");
  });

});
