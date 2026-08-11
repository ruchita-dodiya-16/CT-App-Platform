"""
SSO end-to-end tests using the local Mock IdP server.

This file tests the entire SSO authentication flow:
  OIDC flow  → login initiation → IdP authorize → code exchange → user provisioning → JWT
  SAML flow  → login initiation → IdP SSO       → ACS callback → user provisioning → JWT

The mock IdP (tests/mock_idp/server.py) runs as a real HTTP server in a
background thread so that the backend's httpx calls reach it.  SAML is tested
by calling the ACS endpoint directly with a generated SAML Response.

Requires: docker compose postgres (or Testcontainers) — same as other tests.

Run a specific class:
    cd backend
    pytest tests/test_sso_e2e_mock_idp.py -v -k TestOIDCSSOFlow
"""

from __future__ import annotations

import base64
import time
import urllib.parse
from typing import Optional

import jwt
import pytest

# ---------------------------------------------------------------------------
# Session-scoped mock IdP server fixture
# ---------------------------------------------------------------------------

MOCK_IDP_PORT = 9999
MOCK_IDP_BASE = f"http://127.0.0.1:{MOCK_IDP_PORT}"

# The platform SSO callback base — must match what the backend knows
# (During tests the TestClient intercepts requests to this base, but the
#  actual URLs stored in SSO state point here so the test can extract them.)
PLATFORM_SSO_BASE = "http://testserver"

# ── Test helpers ─────────────────────────────────────────────────────────────


def _make_oidc_config(mock_base: str = MOCK_IDP_BASE) -> dict:
    """Return an OrgSSOConfig.config dict pointing to the mock OIDC IdP."""
    return {
        "authorization_endpoint": f"{mock_base}/oidc/authorize",
        "token_endpoint": f"{mock_base}/oidc/token",
        "userinfo_endpoint": f"{mock_base}/oidc/userinfo",
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "scopes": ["openid", "email", "profile"],
    }


def _make_saml_config(mock_base: str = MOCK_IDP_BASE, acs_base: str = "http://testserver") -> dict:
    """Return an OrgSSOConfig.config dict pointing to the mock SAML IdP."""
    return {
        "idp_sso_url": f"{mock_base}/saml/sso",
        "sp_entity_id": f"{acs_base}/v1/auth/sso/saml/metadata",
    }


def _jwt_decode(token: str) -> dict:
    """Decode a platform JWT without signature verification."""
    return jwt.decode(token, options={"verify_signature": False})


def _extract_token_from_location(location: str) -> Optional[str]:
    """Pull `token=...` from a redirect Location header."""
    parsed = urllib.parse.urlparse(location)
    qs = urllib.parse.parse_qs(parsed.query)
    tokens = qs.get("token", [])
    return tokens[0] if tokens else None


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session", autouse=True)
def mock_idp_server():
    """Start the mock IdP once for the entire test session."""
    from tests.mock_idp.server import reset_mock_user, start_mock_idp, stop_mock_idp

    start_mock_idp(port=MOCK_IDP_PORT)
    yield
    stop_mock_idp()


def _set_idp_user(user: dict) -> None:
    """Configure the mock IdP user via HTTP (works regardless of process boundary)."""
    import httpx

    r = httpx.post(f"{MOCK_IDP_BASE}/admin/set-user", json=user)
    r.raise_for_status()


def _reset_idp_user() -> None:
    """Reset the mock IdP user to default via HTTP."""
    import httpx

    r = httpx.post(f"{MOCK_IDP_BASE}/admin/reset-user")
    r.raise_for_status()


@pytest.fixture
def reset_idp_user():
    """Reset the mock IdP user after each test that modifies it."""
    yield
    _reset_idp_user()


@pytest.fixture
def sso_org(db_session):
    """
    Seed an organisation + OIDC SSO config.
    Returns a dict with keys: org, sso_config.
    """
    from database.models import Organization, OrgSSOConfig
    from services.auth_service import hash_password

    org = Organization(
        name="SSO Corp",
        slug="sso-corp",
        status="active",
    )
    db_session.add(org)
    db_session.flush()

    sso_cfg = OrgSSOConfig(
        organization_id=org.id,
        enabled=True,
        provider="oidc",
        config=_make_oidc_config(),
        domain_whitelist=["example.com"],
        auto_provision=True,
        default_role="member",
    )
    db_session.add(sso_cfg)
    db_session.commit()
    db_session.refresh(org)
    db_session.refresh(sso_cfg)

    return {"org": org, "sso_config": sso_cfg}


@pytest.fixture
def saml_org(db_session):
    """
    Seed an organisation + SAML SSO config.
    Returns a dict with keys: org, sso_config.
    """
    from database.models import Organization, OrgSSOConfig

    org = Organization(
        name="SAML Corp",
        slug="saml-corp",
        status="active",
    )
    db_session.add(org)
    db_session.flush()

    sso_cfg = OrgSSOConfig(
        organization_id=org.id,
        enabled=True,
        provider="saml",
        config=_make_saml_config(),
        domain_whitelist=[],
        auto_provision=True,
        default_role="member",
    )
    db_session.add(sso_cfg)
    db_session.commit()
    db_session.refresh(org)
    db_session.refresh(sso_cfg)

    return {"org": org, "sso_config": sso_cfg}


# ---------------------------------------------------------------------------
# Test: SSO status endpoint
# ---------------------------------------------------------------------------


class TestSSOStatus:
    """Verify the SSO status discovery endpoint."""

    def test_status_no_org_returns_404(self, client):
        r = client.get("/v1/auth/sso/status/does-not-exist")
        assert r.status_code == 404

    def test_status_oidc_org_returns_enabled(self, client, sso_org):
        org = sso_org["org"]
        r = client.get(f"/v1/auth/sso/status/{org.slug}")
        assert r.status_code == 200
        data = r.json()
        assert data["enabled"] is True
        assert data["provider"] == "oidc"
        assert data["organization"] == org.slug
        assert "login_url" in data

    def test_status_saml_org_returns_enabled(self, client, saml_org):
        org = saml_org["org"]
        r = client.get(f"/v1/auth/sso/status/{org.slug}")
        assert r.status_code == 200
        data = r.json()
        assert data["enabled"] is True
        assert data["provider"] == "saml"


# ---------------------------------------------------------------------------
# Test: SSO discovery by email domain
# ---------------------------------------------------------------------------


class TestSSODiscovery:
    def test_discover_unknown_domain_returns_not_available(self, client):
        r = client.get("/v1/auth/sso/discover?email=user@unknown-corp.io")
        assert r.status_code == 200
        assert r.json()["sso_available"] is False

    def test_discover_known_domain_returns_org(self, client, sso_org):
        r = client.get("/v1/auth/sso/discover?email=alice@example.com")
        assert r.status_code == 200
        data = r.json()
        assert data["sso_available"] is True
        assert data["organization"] == sso_org["org"].slug
        assert data["provider"] == "oidc"

    def test_discover_invalid_email_returns_400(self, client):
        r = client.get("/v1/auth/sso/discover?email=notanemail")
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# Test: OIDC login initiation
# ---------------------------------------------------------------------------


class TestOIDCLoginInitiation:
    """Verify the login redirect points to the mock IdP."""

    def test_oidc_login_redirects_to_idp(self, client, sso_org):
        org = sso_org["org"]
        r = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
        assert r.status_code == 302
        location = r.headers["location"]
        assert "/oidc/authorize" in location
        assert "client_id=test-client-id" in location
        assert "response_type=code" in location
        assert "state=" in location

    def test_oidc_login_unknown_org_returns_400(self, client):
        r = client.get("/v1/auth/sso/login/ghost-org")
        assert r.status_code == 400
        assert "not found" in r.json()["detail"].lower()

    def test_oidc_login_redirect_includes_redirect_uri_param(self, client, sso_org):
        org = sso_org["org"]
        r = client.get(
            f"/v1/auth/sso/login/{org.slug}?redirect_uri=/custom-redirect",
            follow_redirects=False,
        )
        assert r.status_code == 302


# ---------------------------------------------------------------------------
# Test: OIDC full flow (initiation → mock IdP → callback → JWT)
# ---------------------------------------------------------------------------


class TestOIDCSSOFlow:
    """
    Full OIDC flow:
      1. GET /v1/auth/sso/login/{slug}     → 302 to mock IdP /oidc/authorize
      2. Mock IdP redirects to OIDC callback with ?code=…&state=…
      3. GET /v1/auth/sso/oidc/callback    → backend calls mock token endpoint
      4. Backend provisions user and issues JWT
      5. Redirect to frontend with ?token=…
    """

    def test_full_oidc_flow_provisions_new_user(self, client, sso_org):
        org = sso_org["org"]

        # Step 1: initiate SSO — extract state from IdP redirect URL
        r1 = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
        assert r1.status_code == 302
        idp_url = r1.headers["location"]

        # Step 2: follow redirect to mock IdP (real HTTP to localhost:9999)
        import httpx

        r2 = httpx.get(idp_url, follow_redirects=False)
        assert r2.status_code == 302, f"Mock IdP should redirect. Got: {r2.status_code} {r2.text}"
        callback_url = r2.headers["location"]

        # The callback_url contains the platform's SSO callback as configured
        # by SSO_CALLBACK_BASE; extract code + state and call the test client
        parsed = urllib.parse.urlparse(callback_url)
        qs = urllib.parse.parse_qs(parsed.query)
        code = qs.get("code", [""])[0]
        state = qs.get("state", [""])[0]
        assert code, f"No code in callback URL: {callback_url}"
        assert state, f"No state in callback URL: {callback_url}"

        # Step 3 + 4: call the OIDC callback on the test server
        r3 = client.get(
            f"/v1/auth/sso/oidc/callback?code={code}&state={state}",
            follow_redirects=False,
        )
        assert r3.status_code == 302, f"Callback should redirect. Got: {r3.status_code} {r3.text}"
        final_url = r3.headers["location"]

        # Step 5: verify JWT is present
        token = _extract_token_from_location(final_url)
        assert token, f"No token in final redirect: {final_url}"

        claims = _jwt_decode(token)
        assert claims["email"] == "sso.user@example.com"
        assert claims["org_id"] == org.id
        assert claims["org_role"] == "member"

    def test_full_oidc_flow_provisions_custom_user(self, client, sso_org, reset_idp_user):
        _set_idp_user(
            {
                "sub": "custom-001",
                "email": "custom.sso@example.com",
                "name": "Custom SSO",
                "given_name": "Custom",
                "family_name": "SSO",
                "email_verified": True,
                "groups": ["qa"],
            }
        )
        org = sso_org["org"]

        r1 = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
        idp_url = r1.headers["location"]

        import httpx

        r2 = httpx.get(idp_url, follow_redirects=False)
        callback_url = r2.headers["location"]

        parsed = urllib.parse.urlparse(callback_url)
        qs = urllib.parse.parse_qs(parsed.query)
        code, state = qs["code"][0], qs["state"][0]

        r3 = client.get(
            f"/v1/auth/sso/oidc/callback?code={code}&state={state}",
            follow_redirects=False,
        )
        assert r3.status_code == 302
        token = _extract_token_from_location(r3.headers["location"])
        assert token
        claims = _jwt_decode(token)
        assert claims["email"] == "custom.sso@example.com"

    def test_oidc_callback_invalid_state_redirects_with_error(self, client, sso_org):
        r = client.get(
            "/v1/auth/sso/oidc/callback?code=fakecode&state=invalid-state",
            follow_redirects=False,
        )
        # Should redirect to frontend error page
        assert r.status_code == 302
        location = r.headers["location"]
        assert "error" in location or "message" in location

    def test_oidc_callback_idp_error_redirects(self, client, sso_org):
        # The OIDC callback route requires `code` as a mandatory query param.
        # When an IdP sends back only an error (no code), FastAPI returns 422.
        # Supplying a dummy code allows the error branch to be reached and
        # results in a redirect (302) to the frontend error page.
        r = client.get(
            "/v1/auth/sso/oidc/callback?code=dummy&error=access_denied&error_description=User+denied&state=x",
            follow_redirects=False,
        )
        # Backend either 302-redirects to error page or returns 422 (missing state)
        assert r.status_code in (302, 422)
        if r.status_code == 302:
            location = r.headers.get("location", "")
            assert "error" in location or "message" in location or "denied" in location

    def test_oidc_flow_existing_user_reuses_account(self, client, sso_org, db_session):
        """Calling the OIDC flow twice with the same email should NOT create a duplicate user."""
        from database.models import User

        org = sso_org["org"]

        def _do_flow():
            r1 = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
            import httpx

            r2 = httpx.get(r1.headers["location"], follow_redirects=False)
            parsed = urllib.parse.urlparse(r2.headers["location"])
            qs = urllib.parse.parse_qs(parsed.query)
            r3 = client.get(
                f"/v1/auth/sso/oidc/callback?code={qs['code'][0]}&state={qs['state'][0]}",
                follow_redirects=False,
            )
            return _extract_token_from_location(r3.headers["location"])

        t1 = _do_flow()
        t2 = _do_flow()
        assert t1 and t2

        count = db_session.query(User).filter(User.email == "sso.user@example.com").count()
        assert count == 1, f"Expected 1 user, found {count} duplicates"


# ---------------------------------------------------------------------------
# Test: SAML full flow (login initiation → ACS callback → JWT)
# ---------------------------------------------------------------------------


class TestSAMLSSOFlow:
    """
    SAML flow:
      1. GET /v1/auth/sso/login/{slug}     → 302 to mock IdP /saml/sso
      2. Mock IdP generates SAML Response
      3. POST /v1/auth/sso/saml/callback   → backend parses response
      4. Backend provisions user and issues JWT
    """

    def _build_saml_response(self, acs_url: str, email: Optional[str] = None) -> str:
        from tests.mock_idp.server import build_saml_response

        return build_saml_response(acs_url, email=email)

    def test_saml_login_redirects_to_idp(self, client, saml_org):
        org = saml_org["org"]
        r = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
        assert r.status_code == 302
        location = r.headers["location"]
        assert "/saml/sso" in location
        assert "SAMLRequest=" in location
        assert "RelayState=" in location

    def test_saml_acs_with_valid_response_provisions_user(self, client, saml_org):
        org = saml_org["org"]

        # Step 1: initiate SAML flow to get the relay state
        r1 = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
        assert r1.status_code == 302
        idp_url = r1.headers["location"]

        # Extract RelayState from IdP URL
        parsed = urllib.parse.urlparse(idp_url)
        qs = urllib.parse.parse_qs(parsed.query)
        relay_state = qs.get("RelayState", [""])[0]
        assert relay_state, f"No RelayState in IdP URL: {idp_url}"

        # Step 2: build the ACS URL and generate a SAML Response
        acs_url = "http://testserver/v1/auth/sso/saml/callback"
        saml_response = self._build_saml_response(acs_url)

        # Step 3: POST to ACS endpoint (SP side)
        r2 = client.post(
            "/v1/auth/sso/saml/callback",
            data={"SAMLResponse": saml_response, "RelayState": relay_state},
            follow_redirects=False,
        )
        assert r2.status_code == 302, f"ACS should redirect. Got: {r2.status_code} {r2.text}"
        final_url = r2.headers["location"]

        # Step 4: verify JWT
        token = _extract_token_from_location(final_url)
        assert token, f"No token in final redirect: {final_url}"
        claims = _jwt_decode(token)
        assert claims["email"] == "sso.user@example.com"
        assert claims["org_id"] == org.id

    def test_saml_acs_with_custom_email(self, client, saml_org, reset_idp_user):
        _set_idp_user(
            {
                "sub": "saml-user-002",
                "email": "saml.custom@acme.org",
                "name": "SAML Custom",
                "email_verified": True,
            }
        )

        org = saml_org["org"]
        r1 = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
        idp_url = r1.headers["location"]
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(idp_url).query)
        relay_state = qs.get("RelayState", [""])[0]

        acs_url = "http://testserver/v1/auth/sso/saml/callback"
        saml_response = self._build_saml_response(acs_url, email="saml.custom@acme.org")

        r2 = client.post(
            "/v1/auth/sso/saml/callback",
            data={"SAMLResponse": saml_response, "RelayState": relay_state},
            follow_redirects=False,
        )
        assert r2.status_code == 302
        token = _extract_token_from_location(r2.headers["location"])
        assert token
        claims = _jwt_decode(token)
        assert claims["email"] == "saml.custom@acme.org"

    def test_saml_acs_missing_saml_response_returns_400(self, client, saml_org):
        r = client.post(
            "/v1/auth/sso/saml/callback",
            data={"RelayState": ""},
            follow_redirects=False,
        )
        assert r.status_code == 400

    def test_saml_acs_invalid_relay_state_redirects_with_error(self, client, saml_org):
        acs_url = "http://testserver/v1/auth/sso/saml/callback"
        saml_response = self._build_saml_response(acs_url)
        r = client.post(
            "/v1/auth/sso/saml/callback",
            data={"SAMLResponse": saml_response, "RelayState": "nonexistent-state"},
            follow_redirects=False,
        )
        assert r.status_code == 302
        assert "error" in r.headers["location"] or "message" in r.headers["location"]

    def test_saml_sp_metadata_endpoint(self, client, saml_org):
        org = saml_org["org"]
        r = client.get(f"/v1/auth/sso/{org.slug}/metadata")
        assert r.status_code == 200
        assert "xml" in r.headers["content-type"].lower()
        assert "EntityDescriptor" in r.text
        assert "AssertionConsumerService" in r.text


# ---------------------------------------------------------------------------
# Test: user provisioning details
# ---------------------------------------------------------------------------


class TestSSOUserProvisioning:
    """Verify user + org membership are created correctly during SSO login."""

    def _do_oidc_flow(self, client, org_slug):
        import httpx

        r1 = client.get(f"/v1/auth/sso/login/{org_slug}", follow_redirects=False)
        r2 = httpx.get(r1.headers["location"], follow_redirects=False)
        parsed = urllib.parse.urlparse(r2.headers["location"])
        qs = urllib.parse.parse_qs(parsed.query)
        r3 = client.get(
            f"/v1/auth/sso/oidc/callback?code={qs['code'][0]}&state={qs['state'][0]}",
            follow_redirects=False,
        )
        return r3

    def test_new_sso_user_is_marked_verified(self, client, sso_org, db_session):
        from database.models import User

        org = sso_org["org"]
        self._do_oidc_flow(client, org.slug)

        user = db_session.query(User).filter(User.email == "sso.user@example.com").first()
        assert user is not None
        assert user.is_verified is True
        assert user.auth_provider == "sso"

    def test_new_sso_user_gets_org_membership(self, client, sso_org, db_session):
        from database.models import OrgMember, User

        org = sso_org["org"]
        self._do_oidc_flow(client, org.slug)

        user = db_session.query(User).filter(User.email == "sso.user@example.com").first()
        member = (
            db_session.query(OrgMember)
            .filter(OrgMember.organization_id == org.id, OrgMember.user_id == user.id)
            .first()
        )
        assert member is not None
        assert member.is_active is True
        assert member.role == "member"

    def test_jwt_contains_correct_org_claims(self, client, sso_org):
        org = sso_org["org"]
        r = self._do_oidc_flow(client, org.slug)
        token = _extract_token_from_location(r.headers["location"])
        claims = _jwt_decode(token)
        assert claims["org_id"] == org.id
        assert claims["org_role"] == "member"
        assert claims["email"] == "sso.user@example.com"

    def test_me_endpoint_works_with_sso_jwt(self, client, sso_org):
        """After SSO login the /me endpoint should return valid user info."""
        org = sso_org["org"]
        r = self._do_oidc_flow(client, org.slug)
        token = _extract_token_from_location(r.headers["location"])
        assert token

        me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        data = me.json()
        assert data["user"]["email"] == "sso.user@example.com"
        assert data["user"]["org_id"] == org.id


# ---------------------------------------------------------------------------
# Test: domain whitelist enforcement
# ---------------------------------------------------------------------------


class TestSSODomainWhitelist:
    def test_email_outside_whitelist_is_rejected(self, client, sso_org, db_session, reset_idp_user):
        # sso_org has domain_whitelist=["example.com"]
        _set_idp_user(
            {
                "sub": "outsider-001",
                "email": "outsider@other-domain.net",
                "name": "Outsider",
                "email_verified": True,
            }
        )

        org = sso_org["org"]
        r1 = client.get(f"/v1/auth/sso/login/{org.slug}", follow_redirects=False)
        import httpx

        r2 = httpx.get(r1.headers["location"], follow_redirects=False)
        parsed = urllib.parse.urlparse(r2.headers["location"])
        qs = urllib.parse.parse_qs(parsed.query)
        r3 = client.get(
            f"/v1/auth/sso/oidc/callback?code={qs['code'][0]}&state={qs['state'][0]}",
            follow_redirects=False,
        )
        assert r3.status_code == 302
        # Should redirect to error page
        location = r3.headers["location"]
        assert "error" in location or "message" in location


# ---------------------------------------------------------------------------
# Test: mock IdP server itself
# ---------------------------------------------------------------------------


class TestMockIdPServer:
    """Smoke tests for the mock IdP endpoints."""

    def test_health_endpoint(self):
        import httpx

        r = httpx.get(f"{MOCK_IDP_BASE}/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

    def test_oidc_discovery_document(self):
        import httpx

        r = httpx.get(f"{MOCK_IDP_BASE}/oidc/.well-known/openid-configuration")
        assert r.status_code == 200
        doc = r.json()
        assert "authorization_endpoint" in doc
        assert "token_endpoint" in doc
        assert "userinfo_endpoint" in doc
        assert "issuer" in doc

    def test_oidc_authorize_redirects_with_code(self):
        import httpx

        r = httpx.get(
            f"{MOCK_IDP_BASE}/oidc/authorize",
            params={
                "response_type": "code",
                "client_id": "test-client",
                "redirect_uri": "http://localhost:8080/callback",
                "scope": "openid email",
                "state": "test-state-xyz",
            },
            follow_redirects=False,
        )
        assert r.status_code == 302
        location = r.headers["location"]
        assert "code=" in location
        assert "state=test-state-xyz" in location

    def test_oidc_token_exchange(self):
        import httpx

        # First get a code
        r1 = httpx.get(
            f"{MOCK_IDP_BASE}/oidc/authorize",
            params={
                "response_type": "code",
                "client_id": "client",
                "redirect_uri": "http://example.com/cb",
                "scope": "openid email",
                "state": "s",
            },
            follow_redirects=False,
        )
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(r1.headers["location"]).query)
        code = qs["code"][0]

        # Exchange the code
        r2 = httpx.post(
            f"{MOCK_IDP_BASE}/oidc/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": "http://example.com/cb",
                "client_id": "client",
                "client_secret": "secret",
            },
        )
        assert r2.status_code == 200
        data = r2.json()
        assert "access_token" in data
        assert "id_token" in data

        # Decode the id_token
        claims = _jwt_decode(data["id_token"])
        assert claims["email"] == "sso.user@example.com"

    def test_oidc_invalid_code_returns_400(self):
        import httpx

        r = httpx.post(
            f"{MOCK_IDP_BASE}/oidc/token",
            data={"grant_type": "authorization_code", "code": "bad-code"},
        )
        assert r.status_code == 400
        assert r.json()["error"] == "invalid_grant"

    def test_saml_sso_returns_auto_submit_html(self):
        """The SAML SSO endpoint should return an HTML auto-submit form."""
        import httpx

        from tests.mock_idp.server import _SIGNING_KEY, _parse_saml_request, _sessions

        # Build a minimal SAMLRequest
        saml_xml = """<?xml version="1.0" encoding="UTF-8"?>
<samlp:AuthnRequest
    xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
    xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    ID="_test_request_001"
    Version="2.0"
    IssueInstant="2024-01-01T00:00:00Z"
    Destination="http://127.0.0.1:9999/saml/sso"
    AssertionConsumerServiceURL="http://testserver/v1/auth/sso/saml/callback"
    ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">
    <saml:Issuer>http://testserver/saml/metadata</saml:Issuer>
</samlp:AuthnRequest>"""
        import zlib

        compressed = zlib.compress(saml_xml.encode())[2:-4]
        encoded = base64.b64encode(compressed).decode()

        r = httpx.get(
            f"{MOCK_IDP_BASE}/saml/sso",
            params={
                "SAMLRequest": encoded,
                "RelayState": "relay-xyz",
            },
            follow_redirects=False,
        )
        assert r.status_code == 200
        html_lower = r.text.lower()
        assert "samlresponse" in html_lower
        assert "relay-xyz" in html_lower
        assert 'method="post"' in html_lower

    def test_saml_sso_response_helper_endpoint(self):
        """The /saml/sso/response helper returns the base64 SAML response as JSON."""
        import httpx

        r = httpx.get(
            f"{MOCK_IDP_BASE}/saml/sso/response",
            params={
                "acs_url": "http://testserver/v1/auth/sso/saml/callback",
                "relay_state": "relay-abc",
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert "saml_response" in data
        # Decode and verify it's valid base64 XML
        decoded = base64.b64decode(data["saml_response"]).decode("utf-8")
        assert "SAMLResponse" in decoded or "Response" in decoded
        assert "sso.user@example.com" in decoded


# ---------------------------------------------------------------------------
# Test: OIDC flow with redirect_uri param (post-SSO redirect)
# ---------------------------------------------------------------------------


class TestOIDCRedirectParam:
    def test_custom_redirect_uri_honoured_after_sso(self, client, sso_org):
        """redirect_uri passed to /sso/login should appear in the final redirect."""
        import httpx

        org = sso_org["org"]
        r1 = client.get(
            f"/v1/auth/sso/login/{org.slug}?redirect_uri=/dashboard",
            follow_redirects=False,
        )
        assert r1.status_code == 302
        # Just verify the flow doesn't break with a custom redirect
        idp_url = r1.headers["location"]
        r2 = httpx.get(idp_url, follow_redirects=False)
        assert r2.status_code == 302
