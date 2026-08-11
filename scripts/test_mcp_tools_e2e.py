#!/usr/bin/env python3
"""Exercise all 7 MCP gateway tools against a running stack (run inside backend container).

Usage (from repo root on host):
  docker cp scripts/test_mcp_tools_e2e.py backend:/tmp/mcp_e2e.py
  docker compose exec -T backend python3 /tmp/mcp_e2e.py
"""

from __future__ import annotations

import http.client
import json
import random
import sys
from typing import Any


def http_json(
    method: str,
    host: str,
    port: int,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    h = dict(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h.setdefault("Content-Type", "application/json")
    conn = http.client.HTTPConnection(host, port, timeout=120)
    try:
        conn.request(method, path, data, h)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, hdrs, raw
    finally:
        conn.close()


def parse_sse_json(body: str) -> dict[str, Any] | None:
    for line in body.splitlines():
        if line.startswith("data:"):
            try:
                return json.loads(line[5:].strip())
            except json.JSONDecodeError:
                continue
    return None


def main() -> int:
    email = f"mcp7-{random.randint(1, 10_000_000)}@example.com"
    password = "SmokeTest123!"

    # --- signup + login (backend) ---
    st, _, raw = http_json(
        "POST",
        "localhost",
        8000,
        "/v1/auth/signup",
        body={"email": email, "password": password, "user_name": "MCP7"},
    )
    if st not in (200, 201):
        print("FAIL signup", st, raw[:500])
        return 1
    st, _, raw = http_json(
        "POST",
        "localhost",
        8000,
        "/v1/auth/login",
        body={"email": email, "password": password},
    )
    if st != 200:
        print("FAIL login", st, raw[:500])
        return 1
    token = json.loads(raw).get("token")
    if not token:
        print("FAIL no token", raw[:500])
        return 1

    auth_h = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}

    # --- MCP initialize ---
    init_body = {
        "jsonrpc": "2.0",
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "e2e-seven", "version": "1.0.0"},
        },
        "id": 1,
    }
    st, hdrs, raw = http_json(
        "POST",
        "mcp-gateway",
        7001,
        "/mcp",
        body=init_body,
        headers=auth_h,
    )
    if st != 200:
        print("FAIL initialize", st, raw[:800])
        return 1
    session_id = hdrs.get("mcp-session-id")
    if not session_id:
        print("FAIL no mcp-session-id", raw[:800])
        return 1
    init_msg = parse_sse_json(raw)
    if not init_msg or "result" not in init_msg:
        print("FAIL initialize SSE parse", raw[:800])
        return 1

    sess_h = {
        **auth_h,
        "mcp-session-id": session_id,
    }

    def tools_call(name: str, arguments: dict[str, Any], req_id: int) -> dict[str, Any]:
        st2, _, raw2 = http_json(
            "POST",
            "mcp-gateway",
            7001,
            "/mcp",
            body={
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
                "id": req_id,
            },
            headers=sess_h,
        )
        msg = parse_sse_json(raw2) or {}
        return {"http_status": st2, "raw_head": raw2[:400], **msg}

    results: list[tuple[str, str, dict[str, Any]]] = []

    # 1 secure_intent
    r1 = tools_call(
        "secure_intent",
        {
            "task": "Add DELETE /appointments/{id} for the authenticated user.",
            "files_touched": ["routes.py"],
            "repo_signals": {"framework": "fastapi"},
        },
        10,
    )
    results.append(("secure_intent", _summarize(r1), r1))

    ctx = None
    if r1.get("result") and isinstance(r1["result"], dict):
        for block in r1["result"].get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                try:
                    inner = json.loads(block.get("text") or "{}")
                    ctx = inner.get("context_id")
                except json.JSONDecodeError:
                    pass
                break

    # 2 secure_plan_check
    r2 = tools_call(
        "secure_plan_check",
        {
            "plan": "Verify ownership, load row by id, delete, return 204.",
            "context_id": ctx,
        },
        11,
    )
    results.append(("secure_plan_check", _summarize(r2), r2))

    diff = """--- a/routes/appt.py
+++ b/routes/appt.py
@@ -0,0 +1,2 @@
+@router.delete("/{appt_id}")
+async def delete_appt(appt_id: int): ...
"""
    # 3 secure_diff_review
    r3 = tools_call("secure_diff_review", {"diff": diff, "context_id": ctx}, 12)
    results.append(("secure_diff_review", _summarize(r3), r3))

    # 4 record_security_decision
    r4 = tools_call(
        "record_security_decision",
        {
            "decision": "false_positive",
            "category": "broken_object_auth",
            "where": "routes/appt.py:L1",
            "justification": "E2E MCP tool smoke — synthetic diff only.",
            "peril": {"P": 1, "E": 1, "R": 1, "I": 1, "L": 1, "total": 5},
        },
        13,
    )
    results.append(("record_security_decision", _summarize(r4), r4))

    # 5 check_policy
    r5 = tools_call(
        "check_policy",
        {
            "event_type": "PreToolUse",
            "agent_name": "e2e",
            "payload": {"tool_name": "bash", "command": "echo hello"},
        },
        14,
    )
    results.append(("check_policy", _summarize(r5), r5))

    # 6 get_org_rules
    r6 = tools_call("get_org_rules", {}, 15)
    results.append(("get_org_rules", _summarize(r6), r6))

    # 7 report_violation
    r7 = tools_call(
        "report_violation",
        {
            "event_type": "mcp_e2e_smoke",
            "description": "Synthetic violation from scripts/test_mcp_tools_e2e.py",
            "severity": "low",
        },
        16,
    )
    results.append(("report_violation", _summarize(r7), r7))

    ok = True
    for name, summary, full in results:
        line = f"{name}: {summary}"
        print(line)
        if "FAIL" in summary or full.get("error"):
            ok = False
            print("  detail:", json.dumps(full, indent=2)[:1200])

    # tools/list count sanity
    stl, _, rawl = http_json(
        "POST",
        "mcp-gateway",
        7001,
        "/mcp",
        body={"jsonrpc": "2.0", "method": "tools/list", "params": {}, "id": 99},
        headers=sess_h,
    )
    tl = parse_sse_json(rawl) or {}
    ntools = len((tl.get("result") or {}).get("tools") or [])
    print(f"tools/list: http={stl} count={ntools}")
    if ntools != 7:
        ok = False
        print("FAIL expected 7 tools registered, got", ntools)

    return 0 if ok else 2


def _summarize(msg: dict[str, Any]) -> str:
    if msg.get("error"):
        e = msg["error"]
        return f"FAIL jsonrpc error={e}"
    if msg.get("http_status") != 200:
        return f"FAIL http={msg.get('http_status')}"
    res = msg.get("result")
    if not isinstance(res, dict):
        return "FAIL no result"
    if res.get("isError"):
        parts = res.get("content") or []
        text = ""
        for p in parts:
            if isinstance(p, dict) and p.get("type") == "text":
                text = (p.get("text") or "")[:200]
        return f"FAIL tool isError text={text!r}"
    return "OK"


if __name__ == "__main__":
    sys.exit(main())
