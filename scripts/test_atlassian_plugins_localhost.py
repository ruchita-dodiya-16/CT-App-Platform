#!/usr/bin/env python3
"""
Smoke-test Jira/Confluence plugin integration on localhost.

Usage:
  python scripts/test_atlassian_plugins_localhost.py
  API_BASE=https://localhost/api ORG_ID=2 python scripts/test_atlassian_plugins_localhost.py

Requires JWT_SECRET in env (reads from .env if present).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"


def _load_dotenv() -> None:
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


def _make_token() -> str:
    import jwt

    secret = os.environ.get("JWT_SECRET", "dev_secret_change_me")
    algo = os.environ.get("JWT_ALG") or os.environ.get("JWT_ALGORITHM", "HS256")
    org_id = int(os.environ.get("ORG_ID", "2"))
    user_id = int(os.environ.get("USER_ID", "2"))
    return jwt.encode(
        {
            "sub": str(user_id),
            "email": os.environ.get("TEST_USER_EMAIL", "admin@cognitivtrust.com"),
            "user_name": "Local Test",
            "roles": ["Admin"],
            "org_id": org_id,
            "org_role": "owner",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        secret,
        algorithm=algo,
    )


def _ok(msg: str) -> None:
    print(f"  OK  {msg}")


def _fail(msg: str, detail: str = "") -> None:
    print(f"  FAIL  {msg}")
    if detail:
        print(f"        {detail}")


def main() -> int:
    _load_dotenv()
    api_base = os.environ.get("API_BASE", "https://localhost/api").rstrip("/")
    org_id = os.environ.get("ORG_ID", "2")
    verify = os.environ.get("CURL_INSECURE", "1") == "0"

    print(f"\nAtlassian plugin localhost smoke test")
    print(f"API_BASE={api_base}  ORG_ID={org_id}\n")

    token = _make_token()
    headers = {"Authorization": f"Bearer {token}"}
    failures = 0

    with httpx.Client(verify=verify, timeout=30.0) as client:
        # 1. Health
        try:
            r = client.get(f"{api_base}/health")
            if r.status_code == 200:
                _ok(f"Backend health ({r.status_code})")
            else:
                failures += 1
                _fail(f"Backend health ({r.status_code})", r.text[:200])
        except Exception as exc:
            failures += 1
            _fail("Backend health unreachable", str(exc))
            return 1

        # 2. Plugin list
        r = client.get(f"{api_base}/v1/plugins", headers=headers)
        if r.status_code != 200:
            failures += 1
            _fail("GET /v1/plugins", f"{r.status_code} {r.text[:200]}")
            return 1

        payload = r.json()
        plugin_list = payload.get("plugins", payload if isinstance(payload, list) else [])
        plugins = {(p.get("plugin_id") or p.get("id")): p for p in plugin_list}
        for pid in ("jira", "confluence"):
            p = plugins.get(pid)
            if not p:
                failures += 1
                _fail(f"Plugin {pid} not in registry")
                continue
            conn = p.get("connection") or p.get("config") or {}
            status = conn.get("status", "unknown")
            ident = conn.get("integration_identifier") or "-"
            print(f"  -- {pid}: status={status} site={ident}")

        # 3. OAuth install URLs (callback URI check)
        expected_callbacks = {
            "jira": f"{api_base}/v1/auth/oauth/jira/callback",
            "confluence": f"{api_base}/v1/auth/oauth/confluence/callback",
        }
        for pid in ("jira", "confluence"):
            r = client.get(
                f"{api_base}/v1/plugins/{pid}/oauth/install",
                headers=headers,
                params={"org_id": org_id, "redirect_uri": f"{api_base}/settings/integrations"},
            )
            if r.status_code != 200:
                failures += 1
                _fail(f"GET /v1/plugins/{pid}/oauth/install", f"{r.status_code} {r.text[:200]}")
                continue
            url = r.json().get("url", "")
            qs = parse_qs(urlparse(url).query)
            redirect_uri = qs.get("redirect_uri", [""])[0]
            expected = expected_callbacks[pid]
            if redirect_uri == expected:
                _ok(f"{pid} OAuth redirect_uri matches: {expected}")
            else:
                failures += 1
                _fail(f"{pid} OAuth redirect_uri mismatch", f"got {redirect_uri!r}, expected {expected!r}")

        # 4. Jira health check (live API call if connected)
        jira_conn = (plugins.get("jira") or {}).get("connection") or {}
        if jira_conn.get("status") == "connected":
            r = client.post(f"{api_base}/v1/plugins/jira/test", headers=headers)
            if r.status_code == 200:
                body = r.json()
                if body.get("healthy"):
                    _ok(f"Jira live health_check: {json.dumps(body)}")
                else:
                    failures += 1
                    _fail("Jira health_check returned unhealthy", json.dumps(body))
            else:
                failures += 1
                _fail("POST /v1/plugins/jira/test", f"{r.status_code} {r.text[:200]}")

            r = client.get(f"{api_base}/v1/plugins/jira/checklist", headers=headers)
            if r.status_code == 200:
                checklist = r.json()
                passed = sum(1 for i in checklist.get("items", []) if i.get("passed"))
                total = len(checklist.get("items", []))
                _ok(f"Jira checklist: {passed}/{total} checks passed")
            else:
                _fail("GET /v1/plugins/jira/checklist", f"{r.status_code} {r.text[:200]}")
        else:
            print("  -- Jira not connected; skipping live API test")

        # 5. Confluence guidance
        print("\nConfluence connect fix (Atlassian Developer Console):")
        print(f"  Add this Authorized callback URL to your OAuth 2.0 app:")
        print(f"    {expected_callbacks['confluence']}")
        print("  Jira likely works because only the Jira callback was registered:")
        print(f"    {expected_callbacks['jira']}")

    print()
    if failures:
        print(f"Result: {failures} check(s) failed")
        return 1
    print("Result: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
