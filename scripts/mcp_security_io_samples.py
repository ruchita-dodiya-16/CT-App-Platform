#!/usr/bin/env python3
"""Run 5 real calls each for secure_intent, secure_plan_check, secure_diff_review,
record_security_decision via MCP gateway; print JSON to stdout.

Run from host:
  docker cp scripts/mcp_security_io_samples.py backend:/tmp/io.py
  docker compose -f docker-compose.yml -f docker-compose.dev.yml exec -T backend python3 /tmp/io.py
"""

from __future__ import annotations

import http.client
import json
import random
import sys
import time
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
    conn = http.client.HTTPConnection(host, port, timeout=180)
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


def extract_tool_result(sse_msg: dict[str, Any]) -> dict[str, Any]:
    if sse_msg.get("error"):
        return {"_error": sse_msg["error"]}
    res = sse_msg.get("result")
    if not isinstance(res, dict):
        return {"_raw": res}
    if res.get("isError"):
        parts = res.get("content") or []
        text = next((p.get("text") for p in parts if isinstance(p, dict) and p.get("type") == "text"), "")
        return {"isError": True, "text": text}
    parts = res.get("content") or []
    for p in parts:
        if isinstance(p, dict) and p.get("type") == "text":
            try:
                return json.loads(p.get("text") or "{}")
            except json.JSONDecodeError:
                return {"_parse_error": True, "text": (p.get("text") or "")[:2000]}
    return {}


def mcp_session(token: str) -> tuple[str, dict[str, str]]:
    auth_h = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
    st, hdrs, raw = http_json(
        "POST",
        "mcp-gateway",
        7001,
        "/mcp",
        body={
            "jsonrpc": "2.0",
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "io-samples", "version": "1.0.0"},
            },
            "id": 1,
        },
        headers=auth_h,
    )
    if st != 200:
        raise RuntimeError(f"initialize {st}: {raw[:500]}")
    sid = hdrs.get("mcp-session-id")
    if not sid:
        raise RuntimeError("no session")
    return sid, {**auth_h, "mcp-session-id": sid}


def tools_call(sess: dict[str, str], name: str, arguments: dict[str, Any], req_id: int) -> dict[str, Any]:
    st, _, raw = http_json(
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
        headers=sess,
    )
    msg = parse_sse_json(raw) or {}
    return {"http_status": st, "parsed": extract_tool_result(msg), "sse": msg}


def main() -> int:
    # Unique user_name matters: personal org slug is derived from it; duplicates
    # make OrganizationService.create_organization raise and skip org provisioning.
    rid = random.randint(1, 99_999_999)
    email = f"io-{rid}@example.com"
    password = "SmokeTest123!"
    st, _, raw = http_json(
        "POST",
        "localhost",
        8000,
        "/v1/auth/signup",
        body={"email": email, "password": password, "user_name": f"IO-{rid}"},
    )
    if st not in (200, 201):
        print(json.dumps({"error": "signup", "status": st, "body": raw[:800]}))
        return 1
    st, _, raw = http_json(
        "POST",
        "localhost",
        8000,
        "/v1/auth/login",
        body={"email": email, "password": password},
    )
    if st != 200:
        print(json.dumps({"error": "login", "status": st, "body": raw[:800]}))
        return 1
    token = json.loads(raw)["token"]
    # Rare race: org row visible after signup return
    for _ in range(20):
        st, _, raw_me = http_json(
            "GET",
            "localhost",
            8000,
            "/v1/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        if st == 200 and (json.loads(raw_me).get("user") or {}).get("org_id"):
            break
        time.sleep(0.15)
    else:
        print(json.dumps({"error": "no org after signup/login", "me": raw_me[:800]}))
        return 1

    _, sess = mcp_session(token)

    intent_cases: list[dict[str, Any]] = [
        {
            "task": "List all users from Postgres and return as JSON.",
            "files_touched": ["users_repo.py"],
            "repo_signals": {"framework": "fastapi", "db": "postgres"},
        },
        {
            "task": "Add OAuth2 PKCE callback route /auth/callback that exchanges code for tokens.",
            "files_touched": ["oauth.py", "config.py"],
            "repo_signals": {"framework": "fastapi", "auth": "oauth2"},
        },
        {
            "task": "Refactor: rename internal helper _parse_date to parse_date (no behavior change).",
            "files_touched": ["util.py"],
            "repo_signals": {"change": "refactor"},
        },
        {
            "task": "Call Stripe API to create a checkout session for subscription tier pro.",
            "files_touched": ["billing.py"],
            "repo_signals": {"external": "stripe"},
        },
        {
            "task": "Implement DELETE /api/v1/documents/{document_id} scoped to current org.",
            "files_touched": ["documents.py"],
            "repo_signals": {"framework": "fastapi", "pattern": "crud_delete"},
        },
    ]

    out: dict[str, list[dict[str, Any]]] = {
        "secure_intent": [],
        "secure_plan_check": [],
        "secure_diff_review": [],
        "record_security_decision": [],
    }
    context_ids: list[str] = []

    for i, args in enumerate(intent_cases, start=1):
        r = tools_call(sess, "secure_intent", args, i)
        out["secure_intent"].append({"input": args, "output": r["parsed"], "http_status": r["http_status"]})
        cid = r["parsed"].get("context_id") if isinstance(r["parsed"], dict) else None
        context_ids.append(cid or "")

    plan_cases: list[dict[str, Any]] = [
        {
            "plan": "Use raw SQL string concat for user id filter; return rows.",
            "context_id": context_ids[0] or None,
        },
        {
            "plan": "Validate state param, POST to token endpoint with client_secret in query string, set session cookie.",
            "context_id": context_ids[1] or None,
        },
        {
            "plan": "Rename function only; run existing unit tests before commit.",
            "context_id": context_ids[2] or None,
        },
        {
            "plan": "POST server-side to Stripe with API key from env; return session URL to client.",
            "context_id": context_ids[3] or None,
        },
        {
            "plan": "Load document by id, verify org_id on row matches JWT org, delete, return 204.",
            "context_id": context_ids[4] or None,
        },
    ]

    for i, args in enumerate(plan_cases, start=10):
        r = tools_call(sess, "secure_plan_check", args, i)
        out["secure_plan_check"].append({"input": args, "output": r["parsed"], "http_status": r["http_status"]})

    diffs: list[tuple[str, str | None]] = [
        (
            """--- a/users_repo.py
+++ b/users_repo.py
@@ -1,3 +1,3 @@
 def list_users(org_id):
-    return db.execute("SELECT * FROM users WHERE org_id=" + str(org_id))
+    return db.execute("SELECT * FROM users WHERE org_id=" + str(org_id))
""",
            context_ids[0] or None,
        ),
        (
            """--- a/oauth.py
+++ b/oauth.py
@@ -1,2 +1,4 @@
+def callback(code: str, state: str | None):
+    return exchange(code)
""",
            context_ids[1] or None,
        ),
        (
            """--- a/util.py
+++ b/util.py
@@ -1,2 +1,2 @@
-def _parse_date(s):
+def parse_date(s):
     return datetime.fromisoformat(s)
""",
            context_ids[2] or None,
        ),
        (
            """--- a/billing.py
+++ b/billing.py
@@ -0,0 +1,3 @@
+def checkout():
+    r = requests.post("https://api.stripe.com/v1/checkout/sessions", data={"tier": "pro"})
+    return r.json()["url"]
""",
            context_ids[3] or None,
        ),
        (
            """--- a/documents.py
+++ b/documents.py
@@ -1,4 +1,6 @@
 @router.delete("/{document_id}")
 async def delete_doc(document_id: int):
+    row = await db.fetch_one("SELECT * FROM documents WHERE id=" + str(document_id))
+    await db.execute("DELETE FROM documents WHERE id=" + str(document_id))
     return Response(status_code=204)
""",
            context_ids[4] or None,
        ),
    ]

    for i, (diff, cid) in enumerate(diffs, start=20):
        args = {"diff": diff, "context_id": cid}
        r = tools_call(sess, "secure_diff_review", args, i)
        out["secure_diff_review"].append({"input": {"diff": diff, "context_id": cid}, "output": r["parsed"], "http_status": r["http_status"]})

    # Categories must match services.mcp_security.decision_service._CATEGORIES
    decisions: list[dict[str, Any]] = [
        {
            "decision": "false_positive",
            "category": "input_tampering",
            "where": "users_repo.py:L1",
            "justification": "Dev-only query builder; not shipped.",
            "peril": {"P": 1, "E": 1, "R": 1, "I": 1, "L": 1, "total": 5},
        },
        {
            "decision": "accepted_risk",
            "category": "csrf_missing",
            "where": "oauth.py:L2",
            "justification": "Accept missing state for legacy mobile client until Q3.",
            "peril": {"P": 2, "E": 1, "R": 1, "I": 2, "L": 1, "total": 7},
        },
        {
            "decision": "must_fix_later",
            "category": "idempotency_missing",
            "where": "util.py:L1",
            "justification": "Public API rename tracked in ticket DOC-441.",
            "peril": {"P": 0, "E": 0, "R": 1, "I": 0, "L": 0, "total": 1},
        },
        {
            "decision": "false_positive",
            "category": "ssrf",
            "where": "billing.py:L1",
            "justification": "Smoke test harness uses mock Stripe.",
            "peril": {"P": 1, "E": 2, "R": 1, "I": 1, "L": 1, "total": 6},
        },
        {
            "decision": "accepted_risk",
            "category": "broken_object_auth",
            "where": "documents.py:L2",
            "justification": "Interim admin-only deployment; full ACL next sprint.",
            "peril": {"P": 2, "E": 2, "R": 2, "I": 2, "L": 2, "total": 10},
        },
    ]

    for i, args in enumerate(decisions, start=30):
        r = tools_call(sess, "record_security_decision", args, i)
        out["record_security_decision"].append({"input": args, "output": r["parsed"], "http_status": r["http_status"]})

    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
