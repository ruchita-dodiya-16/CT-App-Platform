/**
 * Hook handler — replaces sidecar/hook.js.
 *
 * Receives hook payloads from IDE hooks and forwards to the
 * backend governance analysis endpoint.
 */
import type { IncomingMessage, ServerResponse } from "node:http";
import { BACKEND_URL } from "./server.js";
import { logger, fetchBackend } from "./utils.js";

export async function handleHook(req: IncomingMessage, res: ServerResponse): Promise<void> {
  try {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk as Buffer);
    const body = JSON.parse(Buffer.concat(chunks).toString("utf-8"));

    const token = req.headers.authorization?.replace("Bearer ", "") || "";
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (token) headers["Authorization"] = `Bearer ${token}`;

    const result = await fetchBackend("/v1/governance/policies/analyze", "POST", body, headers);

    const verdict = result?.verdict || "allow";
    const statusCode = verdict === "block" ? 403 : 200;

    res.writeHead(statusCode, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ verdict, reason: result?.reason || "", details: result }));
  } catch (err: unknown) {
    const failOpen = process.env.CT_FAIL_OPEN !== "false";
    logger.error("Hook analysis failed", err);

    if (failOpen) {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ verdict: "allow", reason: "fail-open: backend unreachable" }));
    } else {
      res.writeHead(502, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ verdict: "block", reason: "backend unreachable" }));
    }
  }
}
