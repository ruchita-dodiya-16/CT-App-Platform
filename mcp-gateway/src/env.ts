import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

function parseDotenv(content: Buffer | string): Record<string, string> {
  const result: Record<string, string> = {};
  const text = Buffer.isBuffer(content) ? content.toString() : content;
  for (const line of text.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    const eqIdx = trimmed.indexOf("=");
    if (eqIdx < 0) continue;
    const key = trimmed.slice(0, eqIdx).trim();
    let value = trimmed.slice(eqIdx + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    result[key] = value;
  }
  return result;
}

declare const process: { env: Record<string, string | undefined> };

export const GATEWAY_ENV_ALLOWLIST = new Set([
  "MCP_SECURITY_SCA_ENABLED",
  "MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED",
  "MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED",
]);

export function resolveGatewayEnvPaths(moduleUrl: string): {
  repoRootEnvPath: string;
  gatewayEnvPath: string;
} {
  const moduleDir = path.dirname(fileURLToPath(moduleUrl));
  const gatewayDir = path.resolve(moduleDir, "..");
  return {
    repoRootEnvPath: path.join(gatewayDir, "..", ".env"),
    gatewayEnvPath: path.join(gatewayDir, ".env"),
  };
}

export function loadGatewayEnv(
  moduleUrl: string = import.meta.url,
  env: Record<string, string | undefined> = process.env,
): string[] {
  const { repoRootEnvPath, gatewayEnvPath } = resolveGatewayEnvPaths(moduleUrl);
  const loadedPaths: string[] = [];
  const originalKeys = new Set(
    Object.keys(env).filter((key) => env[key] !== undefined),
  );

  for (const candidatePath of [repoRootEnvPath, gatewayEnvPath]) {
    if (!fs.existsSync(candidatePath)) {
      continue;
    }

    const parsed = parseDotenv(fs.readFileSync(candidatePath));
    for (const [key, value] of Object.entries(parsed)) {
      if (!GATEWAY_ENV_ALLOWLIST.has(key)) {
        continue;
      }
      if (originalKeys.has(key)) {
        continue;
      }
      env[key] = value;
    }
    loadedPaths.push(candidatePath);
  }

  return loadedPaths;
}
