import { afterEach, describe, expect, it, vi } from "vitest";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

declare const process: { env: Record<string, string | undefined> };

const { fetchBackendMock } = vi.hoisted(() => ({
  fetchBackendMock: vi.fn(),
}));

vi.mock("./utils.js", () => ({
  logger: {
    info: vi.fn(),
    warn: vi.fn(),
    error: vi.fn(),
  },
  fetchBackend: fetchBackendMock,
  flagEnabledUnlessExplicitlyFalse: (value: string | undefined) => (
    value?.trim().toLowerCase() !== "false"
  ),
  repoAccessAllowed: () => true,
}));

vi.mock("./server.js", () => ({
  sessionAuth: { "session-1": "Bearer test-token" },
}));

import { registerTools } from "./mcpServer.js";

type RegisteredTool = {
  description: string;
  inputSchema: unknown;
  handler: unknown;
};

function createFakeMcpServer(): {
  mcp: McpServer;
  tools: Map<string, RegisteredTool>;
} {
  const tools = new Map<string, RegisteredTool>();
  const mcp = {
    tool(name: string, description: string, inputSchema: unknown, handler: unknown) {
      tools.set(name, { description, inputSchema, handler });
    },
  } as unknown as McpServer;

  return { mcp, tools };
}

describe("registerTools", () => {
  const originalEnabled = process.env.MCP_SECURITY_V1_ENABLED;
  const originalDiffEnabled = process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED;
  const originalGraphEnabled = process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED;
  const originalScaEnabled = process.env.MCP_SECURITY_SCA_ENABLED;
  const originalPrsMcpEnabled = process.env.PRS_PLATFORM_MCP_ENABLED;
  const originalTimeout = process.env.CT_MCP_TOOL_TIMEOUT;
  const originalBrainEnabled = process.env.BRAIN_ENABLED;
  const originalBrainDirectToolsEnabled = process.env.BRAIN_DIRECT_TOOLS_ENABLED;

  afterEach(() => {
    fetchBackendMock.mockReset();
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
    if (originalTimeout === undefined) {
      delete process.env.CT_MCP_TOOL_TIMEOUT;
    } else {
      process.env.CT_MCP_TOOL_TIMEOUT = originalTimeout;
    }
    if (originalBrainEnabled === undefined) {
      delete process.env.BRAIN_ENABLED;
    } else {
      process.env.BRAIN_ENABLED = originalBrainEnabled;
    }
    if (originalBrainDirectToolsEnabled === undefined) {
      delete process.env.BRAIN_DIRECT_TOOLS_ENABLED;
    } else {
      process.env.BRAIN_DIRECT_TOOLS_ENABLED = originalBrainDirectToolsEnabled;
    }
  });

  it("does not register legacy governance tools when security tools are enabled", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";
    delete process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED;
    delete process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED;
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    expect([...tools.keys()]).toEqual([
      "secure_intent",
      "secure_plan_check",
      "verify_dependencies",
      "secure_diff_review",
      "secure_graph_review",
      "record_security_decision",
      "prs_readiness",
      "report_agent_trace",
    ]);
    expect(tools.has("check_policy")).toBe(false);
    expect(tools.has("get_org_rules")).toBe(false);
    expect(tools.has("report_violation")).toBe(false);
  });

  it("does not register verify_dependencies unless MCP_SECURITY_SCA_ENABLED is true", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    delete process.env.MCP_SECURITY_SCA_ENABLED;
    delete process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED;
    delete process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED;
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    expect([...tools.keys()]).toEqual([
      "secure_intent",
      "secure_plan_check",
      "secure_diff_review",
      "secure_graph_review",
      "record_security_decision",
      "prs_readiness",
      "report_agent_trace",
    ]);
  });

  it("lets secure_diff_review be disabled independently", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";
    process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED = "false";
    process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED = "true";
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    expect([...tools.keys()]).toEqual([
      "secure_intent",
      "secure_plan_check",
      "verify_dependencies",
      "secure_graph_review",
      "record_security_decision",
      "prs_readiness",
      "report_agent_trace",
    ]);
  });

  it("lets secure_graph_review be disabled independently", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";
    process.env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED = "true";
    process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED = "false";
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    expect([...tools.keys()]).toEqual([
      "secure_intent",
      "secure_plan_check",
      "verify_dependencies",
      "secure_diff_review",
      "record_security_decision",
      "prs_readiness",
      "report_agent_trace",
    ]);
  });

  it("keeps only non-security platform tools when security tools are disabled", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "false";
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    expect([...tools.keys()]).toEqual(["prs_readiness", "report_agent_trace"]);
    expect(tools.has("check_policy")).toBe(false);
    expect(tools.has("get_org_rules")).toBe(false);
    expect(tools.has("report_violation")).toBe(false);
  });

  it("does not expose direct Brain tools by default", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "false";
    process.env.BRAIN_ENABLED = "true";
    delete process.env.BRAIN_DIRECT_TOOLS_ENABLED;
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    expect([...tools.keys()]).toEqual(["prs_readiness", "report_agent_trace"]);
    expect(tools.has("brain.ask")).toBe(false);
    expect(tools.has("brain.query")).toBe(false);
    expect(tools.has("brain.context")).toBe(false);
  });

  it("exposes direct Brain tools only when explicitly enabled", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "false";
    process.env.BRAIN_ENABLED = "true";
    process.env.BRAIN_DIRECT_TOOLS_ENABLED = "true";
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    expect([...tools.keys()]).toEqual([
      "prs_readiness",
      "report_agent_trace",
      "brain.ask",
      "brain.query",
      "brain.context",
      "brain.atoms.list",
      "brain.change.timeline",
      "brain.change.verify",
    ]);
  });

  it("describes developer guidance without raw Brain bucket dumping", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SCA_ENABLED = "true";
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    const secureIntent = tools.get("secure_intent")?.description ?? "";
    const planCheck = tools.get("secure_plan_check")?.description ?? "";
    const diffReview = tools.get("secure_diff_review")?.description ?? "";
    const verifyDependencies = tools.get("verify_dependencies")?.description ?? "";
    const combined = [secureIntent, planCheck, diffReview, verifyDependencies].join(" ");

    expect(combined).toContain("brain_context.developer_guidance");
    expect(combined).toContain("For each top_signal (up to three)");
    expect(secureIntent).toContain("call secure_plan_check before editing");
    expect(planCheck).toContain("After code changes, call secure_diff_review");
    expect(combined).not.toContain("list each item from brain_context.recent_incidents");
    expect(combined).not.toContain("enumerate every populated bucket");
  });

  it("keeps prs_readiness enabled for absent-ish values and disables only explicit false", () => {
    process.env.MCP_SECURITY_V1_ENABLED = "false";
    process.env.PRS_PLATFORM_MCP_ENABLED = "undefined";
    let ctx = createFakeMcpServer();
    registerTools(ctx.mcp);
    expect([...ctx.tools.keys()]).toEqual(["prs_readiness", "report_agent_trace"]);

    process.env.PRS_PLATFORM_MCP_ENABLED = "null";
    ctx = createFakeMcpServer();
    registerTools(ctx.mcp);
    expect([...ctx.tools.keys()]).toEqual(["prs_readiness", "report_agent_trace"]);

    process.env.PRS_PLATFORM_MCP_ENABLED = "false";
    ctx = createFakeMcpServer();
    registerTools(ctx.mcp);
    expect([...ctx.tools.keys()]).toEqual(["report_agent_trace"]);
  });

  it("rejects duplicate graph-review paths after normalization", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED = "true";
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    const handler = tools.get("secure_graph_review")?.handler as (
      args: { files: Array<{ path: string; content: string }> },
      extra: { sessionId?: string },
    ) => Promise<{ isError?: boolean; content: Array<{ text: string }> }>;

    const result = await handler(
      {
        files: [
          { path: "./app/main.py", content: "x = 1\n" },
          { path: "app/main.py", content: "x = 2\n" },
        ],
      },
      { sessionId: "session-1" },
    );

    expect(result.isError).toBe(true);
    expect(result.content[0].text).toContain("duplicate path app/main.py");
  });

  it("passes normalized graph-review files and configured timeout to backend", async () => {
    process.env.MCP_SECURITY_V1_ENABLED = "true";
    process.env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED = "true";
    process.env.CT_MCP_TOOL_TIMEOUT = "12345";
    fetchBackendMock.mockResolvedValueOnce({ verdict: "ok" });
    const { mcp, tools } = createFakeMcpServer();

    registerTools(mcp);

    const handler = tools.get("secure_graph_review")?.handler as (
      args: { files: Array<{ path: string; content: string }> },
      extra: { sessionId?: string },
    ) => Promise<{ isError?: boolean }>;

    const result = await handler(
      { files: [{ path: "./app/main.py", content: "x = 1\n" }] },
      { sessionId: "session-1" },
    );

    expect(result.isError).not.toBe(true);
    expect(fetchBackendMock).toHaveBeenCalledWith(
      "/v1/mcp_security/graph_review",
      "POST",
      { files: [{ path: "app/main.py", content: "x = 1\n" }] },
      { Authorization: "Bearer test-token" },
      12345,
    );
  });
});
