import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, describe, expect, it } from "vitest";
import { loadGatewayEnv } from "./env.js";

function createTempGatewayLayout(): {
  rootDir: string;
  cleanup: () => void;
  moduleUrl: string;
  repoEnvPath: string;
  gatewayEnvPath: string;
} {
  const rootDir = fs.mkdtempSync(path.join(os.tmpdir(), "ct-mcp-gateway-"));
  const gatewayDir = path.join(rootDir, "mcp-gateway");
  const srcDir = path.join(gatewayDir, "src");
  fs.mkdirSync(srcDir, { recursive: true });

  return {
    rootDir,
    cleanup: () => fs.rmSync(rootDir, { recursive: true, force: true }),
    moduleUrl: pathToFileURL(path.join(srcDir, "server.js")).href,
    repoEnvPath: path.join(rootDir, ".env"),
    gatewayEnvPath: path.join(gatewayDir, ".env"),
  };
}

describe("loadGatewayEnv", () => {
  const cleanupFns: Array<() => void> = [];

  afterEach(() => {
    while (cleanupFns.length > 0) {
      cleanupFns.pop()?.();
    }
  });

  it("loads flags from the repo root .env", () => {
    const fixture = createTempGatewayLayout();
    cleanupFns.push(fixture.cleanup);
    fs.writeFileSync(
      fixture.repoEnvPath,
      [
        "MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED=false",
        "BACKEND_URL=http://should-not-load",
      ].join("\n"),
      "utf-8",
    );

    const env: Record<string, string | undefined> = {};
    const loadedPaths = loadGatewayEnv(fixture.moduleUrl, env);

    expect(env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED).toBe("false");
    expect(env.BACKEND_URL).toBeUndefined();
    expect(loadedPaths).toEqual([fixture.repoEnvPath]);
  });

  it("lets mcp-gateway/.env override the repo root .env", () => {
    const fixture = createTempGatewayLayout();
    cleanupFns.push(fixture.cleanup);
    fs.writeFileSync(
      fixture.repoEnvPath,
      "MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED=false\n",
      "utf-8",
    );
    fs.writeFileSync(
      fixture.gatewayEnvPath,
      "MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED=true\n",
      "utf-8",
    );

    const env: Record<string, string | undefined> = {};
    const loadedPaths = loadGatewayEnv(fixture.moduleUrl, env);

    expect(env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED).toBe("true");
    expect(loadedPaths).toEqual([fixture.repoEnvPath, fixture.gatewayEnvPath]);
  });

  it("does not override environment variables already provided by the process", () => {
    const fixture = createTempGatewayLayout();
    cleanupFns.push(fixture.cleanup);
    fs.writeFileSync(
      fixture.repoEnvPath,
      "MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED=true\n",
      "utf-8",
    );
    fs.writeFileSync(
      fixture.gatewayEnvPath,
      "MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED=true\n",
      "utf-8",
    );

    const env: Record<string, string | undefined> = {
      MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED: "false",
    };
    loadGatewayEnv(fixture.moduleUrl, env);

    expect(env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED).toBe("false");
  });

  it("loads only the allowlisted MCP security toggles from repo .env", () => {
    const fixture = createTempGatewayLayout();
    cleanupFns.push(fixture.cleanup);
    fs.writeFileSync(
      fixture.repoEnvPath,
      [
        "MCP_SECURITY_SCA_ENABLED=true",
        "MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED=false",
        "MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED=true",
        "API_HOST=backend-from-env-file",
        "JWT_SECRET=should-not-load",
      ].join("\n"),
      "utf-8",
    );

    const env: Record<string, string | undefined> = {};
    loadGatewayEnv(fixture.moduleUrl, env);

    expect(env.MCP_SECURITY_SCA_ENABLED).toBe("true");
    expect(env.MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED).toBe("false");
    expect(env.MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED).toBe("true");
    expect(env.API_HOST).toBeUndefined();
    expect(env.JWT_SECRET).toBeUndefined();
  });
});
