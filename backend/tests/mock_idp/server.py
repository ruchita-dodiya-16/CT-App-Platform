"""
Mock Identity Provider (IdP) for SSO end-to-end testing.

Implements both OIDC and SAML 2.0 protocols so the platform backend can be
tested against realistic SSO flows without depending on Okta, Azure AD, etc.

OIDC endpoints (prefix: /oidc)
  GET  /.well-known/openid-configuration   discovery document
  GET  /authorize                          auto-approves; redirects to callback
  POST /token                              issues id_token + access_token
  GET  /userinfo                           returns profile for the active session

SAML endpoints (prefix: /saml)
  GET  /sso                                accepts SAMLRequest; returns HTML
                                           auto-submit form that POSTs to ACS URL
  GET  /sso/response                       returns raw base64 SAML response for
                                           tests that want to call ACS directly

Usage (standalone):
    python -m tests.mock_idp.server           # starts on http://localhost:9999

Usage inside pytest fixtures:
    from tests.mock_idp.server import start_mock_idp, stop_mock_idp
"""

from __future__ import annotations

import base64
import threading
import time
import urllib.parse
import zlib
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

import jwt
import uvicorn
from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

# ---------------------------------------------------------------------------
# Server state — shared mutable config so tests can customise users/behaviour
# ---------------------------------------------------------------------------

MOCK_IDP_HOST = "127.0.0.1"
MOCK_IDP_PORT = 9999
MOCK_IDP_BASE = f"http://{MOCK_IDP_HOST}:{MOCK_IDP_PORT}"

# JWT signing key used only for test tokens (HS256)
_SIGNING_KEY = "mock-idp-test-secret-key-do-not-use-in-prod"
_SIGNING_ALG = "HS256"

# Active user sessions: code → user dict
_sessions: Dict[str, dict] = {}

# Default user returned when none is explicitly configured
_default_user: dict = {
    "sub": "mock-user-001",
    "email": "sso.user@example.com",
    "name": "SSO Test User",
    "given_name": "SSO",
    "family_name": "User",
    "email_verified": True,
    "groups": ["engineers"],
}

# ---------------------------------------------------------------------------
# Public helpers — call these from fixtures / test code
# ---------------------------------------------------------------------------


def set_mock_user(user: dict) -> None:
    """Override the user returned by the mock IdP for subsequent auth requests."""
    global _default_user
    _default_user = user


def reset_mock_user() -> None:
    """Restore the default mock user."""
    global _default_user
    _default_user = {
        "sub": "mock-user-001",
        "email": "sso.user@example.com",
        "name": "SSO Test User",
        "given_name": "SSO",
        "family_name": "User",
        "email_verified": True,
        "groups": ["engineers"],
    }


def build_saml_response(
    acs_url: str,
    email: Optional[str] = None,
    name: Optional[str] = None,
    attributes: Optional[dict] = None,
) -> str:
    """
    Build a minimal (unsigned) base64-encoded SAML Response.

    Returns the base64 string — POST it to the ACS URL as ``SAMLResponse``.
    """
    user = _default_user.copy()
    if email:
        user["email"] = email
    if name:
        user["name"] = name

    attr_xml = ""
    extra_attrs = attributes or {}
    if user.get("name"):
        extra_attrs.setdefault("displayName", user["name"])
    if user.get("given_name"):
        extra_attrs.setdefault("firstName", user["given_name"])
    if user.get("family_name"):
        extra_attrs.setdefault("lastName", user["family_name"])
    if user.get("groups"):
        groups = user["groups"] if isinstance(user["groups"], list) else [user["groups"]]
        extra_attrs.setdefault("groups", groups[0] if len(groups) == 1 else groups)

    for attr_name, attr_val in extra_attrs.items():
        if isinstance(attr_val, list):
            values_xml = "".join(f"<saml:AttributeValue>{v}</saml:AttributeValue>" for v in attr_val)
        else:
            values_xml = f"<saml:AttributeValue>{attr_val}</saml:AttributeValue>"
        attr_xml += f'<saml:Attribute Name="{attr_name}">{values_xml}</saml:Attribute>'

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<samlp:Response
    xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
    xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    ID="_mock{int(time.time())}"
    Version="2.0"
    IssueInstant="{now}"
    Destination="{acs_url}">
  <samlp:Status>
    <samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/>
  </samlp:Status>
  <saml:Assertion ID="_assert{int(time.time())}" Version="2.0" IssueInstant="{now}">
    <saml:Issuer>{MOCK_IDP_BASE}/saml</saml:Issuer>
    <saml:Subject>
      <saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">{user["email"]}</saml:NameID>
    </saml:Subject>
    <saml:AttributeStatement>
      {attr_xml}
    </saml:AttributeStatement>
  </saml:Assertion>
</samlp:Response>"""

    return base64.b64encode(xml.encode("utf-8")).decode("utf-8")


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------

app = FastAPI(title="Mock SSO IdP", docs_url=None, redoc_url=None)


# ── OIDC ─────────────────────────────────────────────────────────────────────


@app.get("/oidc/.well-known/openid-configuration")
def oidc_discovery():
    """OIDC discovery document."""
    base = f"{MOCK_IDP_BASE}/oidc"
    return JSONResponse(
        {
            "issuer": base,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
            "userinfo_endpoint": f"{base}/userinfo",
            "jwks_uri": f"{base}/jwks",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": [_SIGNING_ALG],
            "scopes_supported": ["openid", "email", "profile"],
            "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic"],
            "claims_supported": ["sub", "email", "name", "given_name", "family_name", "groups"],
        }
    )


@app.get("/oidc/authorize")
def oidc_authorize(
    response_type: str = Query("code"),
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    scope: str = Query("openid email profile"),
    state: str = Query(""),
    nonce: Optional[str] = Query(None),
):
    """
    Auto-approve the auth request; redirect back to the RP with a code.
    In a real IdP this would show a login page.
    """
    import secrets

    code = secrets.token_urlsafe(16)
    _sessions[code] = {
        **_default_user.copy(),
        "_nonce": nonce,
        "_client_id": client_id,
        "_redirect_uri": redirect_uri,
    }

    params = {"code": code, "state": state}
    sep = "&" if "?" in redirect_uri else "?"
    location = f"{redirect_uri}{sep}{urllib.parse.urlencode(params)}"
    return RedirectResponse(url=location, status_code=302)


@app.post("/oidc/token")
async def oidc_token(request: Request):
    """Exchange an authorization code for access + id tokens."""
    # Accept both form-encoded and JSON bodies
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        body = await request.json()
    else:
        form = await request.form()
        body = dict(form)

    code = body.get("code", "")
    session = _sessions.pop(code, None)

    if session is None:
        return JSONResponse(
            {"error": "invalid_grant", "error_description": "Unknown code"},
            status_code=400,
        )

    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=1)

    id_claims = {
        "iss": f"{MOCK_IDP_BASE}/oidc",
        "sub": session.get("sub", "mock-user"),
        "aud": session.get("_client_id", "test-client"),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "email": session["email"],
        "name": session.get("name"),
        "given_name": session.get("given_name"),
        "family_name": session.get("family_name"),
        "groups": session.get("groups"),
        "email_verified": session.get("email_verified", True),
    }
    if session.get("_nonce"):
        id_claims["nonce"] = session["_nonce"]

    id_token = jwt.encode(id_claims, _SIGNING_KEY, algorithm=_SIGNING_ALG)

    access_claims = {
        "iss": f"{MOCK_IDP_BASE}/oidc",
        "sub": session.get("sub", "mock-user"),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    access_token = jwt.encode(access_claims, _SIGNING_KEY, algorithm=_SIGNING_ALG)

    # Store for /userinfo lookup
    _sessions[f"at:{access_token}"] = session

    return JSONResponse(
        {
            "access_token": access_token,
            "id_token": id_token,
            "token_type": "Bearer",
            "expires_in": 3600,
        }
    )


@app.get("/oidc/userinfo")
def oidc_userinfo(request: Request):
    """Return profile for a valid access token."""
    auth_header = request.headers.get("authorization", "")
    token = auth_header.removeprefix("Bearer ").strip()
    session = _sessions.get(f"at:{token}")
    if not session:
        return JSONResponse({"error": "invalid_token"}, status_code=401)
    return JSONResponse(
        {
            "sub": session.get("sub"),
            "email": session["email"],
            "name": session.get("name"),
            "given_name": session.get("given_name"),
            "family_name": session.get("family_name"),
            "groups": session.get("groups"),
        }
    )


@app.get("/oidc/jwks")
def oidc_jwks():
    """Stub JWKS endpoint (HS256 keys are symmetric and not exposed this way)."""
    return JSONResponse({"keys": []})


# ── SAML ─────────────────────────────────────────────────────────────────────


def _parse_saml_request(saml_request: str) -> str:
    """Decode a deflate+base64-encoded SAMLRequest; return raw XML (best-effort)."""
    try:
        decoded = base64.b64decode(saml_request + "==")
        try:
            return zlib.decompress(decoded, -15).decode("utf-8")
        except Exception:
            return decoded.decode("utf-8")
    except Exception:
        return ""


@app.get("/saml/sso")
def saml_sso(
    SAMLRequest: Optional[str] = Query(None),
    RelayState: str = Query(""),
):
    """
    Mock SAML SSO endpoint.

    Returns an HTML page with a hidden auto-submit form that POSTs the
    SAML Response back to the SP's ACS URL — exactly like a real IdP would.
    """
    # ACS URL is embedded in the SAMLRequest XML; extract it with a simple pattern
    acs_url = ""
    if SAMLRequest:
        xml_str = _parse_saml_request(SAMLRequest)
        import re

        m = re.search(r'AssertionConsumerServiceURL="([^"]+)"', xml_str)
        if m:
            acs_url = m.group(1)

    if not acs_url:
        return PlainTextResponse("SAMLRequest missing AssertionConsumerServiceURL", status_code=400)

    saml_response = build_saml_response(acs_url)

    # HTML page that auto-submits the SAML Response to the ACS URL
    html = f"""<!DOCTYPE html>
<html>
<head><title>Mock IdP — Auto Submit</title></head>
<body onload="document.forms[0].submit()">
  <form method="POST" action="{acs_url}">
    <input type="hidden" name="SAMLResponse" value="{saml_response}" />
    <input type="hidden" name="RelayState" value="{RelayState}" />
    <button type="submit">Continue</button>
  </form>
</body>
</html>"""
    return HTMLResponse(content=html)


@app.get("/saml/sso/response")
def saml_sso_response(
    acs_url: str = Query(...),
    relay_state: str = Query(""),
    email: Optional[str] = Query(None),
    name: Optional[str] = Query(None),
):
    """
    Helper endpoint for API tests that need the raw base64 SAML Response
    without going through a full browser redirect.

    Returns JSON: { "saml_response": "<base64>", "relay_state": "<relay_state>" }
    """
    saml_response = build_saml_response(acs_url, email=email, name=name)
    return JSONResponse({"saml_response": saml_response, "relay_state": relay_state})


# ── Admin ─────────────────────────────────────────────────────────────────────
# These endpoints allow test code to configure the mock server even when it
# runs as a separate process (set_mock_user / reset_mock_user only work when
# the server runs in the same Python process).


@app.post("/admin/set-user")
async def admin_set_user(request: Request):
    """Set the user that will be returned by subsequent auth requests."""
    global _default_user
    _default_user = await request.json()
    return {"ok": True, "email": _default_user.get("email")}


@app.post("/admin/reset-user")
def admin_reset_user():
    """Reset the user to the default SSO test user."""
    reset_mock_user()
    return {"ok": True, "email": _default_user.get("email")}


@app.get("/admin/current-user")
def admin_current_user():
    """Return the currently configured user (for debugging)."""
    return {"user": _default_user}


# ── Health ────────────────────────────────────────────────────────────────────


@app.get("/health")
def health():
    return {"status": "ok", "service": "mock-idp"}


# ---------------------------------------------------------------------------
# Server lifecycle helpers (used by pytest fixtures)
# ---------------------------------------------------------------------------

_server_thread: Optional[threading.Thread] = None
_uvicorn_server: Optional[uvicorn.Server] = None


def start_mock_idp(host: str = MOCK_IDP_HOST, port: int = MOCK_IDP_PORT, timeout: float = 5.0) -> None:
    """Start the mock IdP in a background daemon thread and block until ready."""
    global _server_thread, _uvicorn_server

    config = uvicorn.Config(app, host=host, port=port, log_level="warning", access_log=False)
    _uvicorn_server = uvicorn.Server(config)

    def _run():
        import asyncio

        asyncio.run(_uvicorn_server.serve())

    _server_thread = threading.Thread(target=_run, daemon=True, name="mock-idp")
    _server_thread.start()

    # Wait until the server is accepting connections
    import socket

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)
    else:
        raise RuntimeError(f"Mock IdP did not start on {host}:{port} within {timeout}s")


def stop_mock_idp() -> None:
    """Signal the mock IdP to stop."""
    global _uvicorn_server
    if _uvicorn_server:
        _uvicorn_server.should_exit = True


if __name__ == "__main__":
    uvicorn.run(app, host=MOCK_IDP_HOST, port=MOCK_IDP_PORT, log_level="info")
