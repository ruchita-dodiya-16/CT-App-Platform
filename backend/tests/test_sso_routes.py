"""
Mocked tests for SSO routes — login initiation, SAML callback, SP metadata, status, discover.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

from api.app import app

client = TestClient(app)


class TestSSOLogin:
    @patch("api.v1.routes.auth.SSOService")
    def test_initiate_sso_login_redirect(self, mock_svc):
        mock_svc.initiate_sso.return_value = ("https://idp.example.com/sso", "state-abc")
        r = client.get("/v1/auth/sso/login/testorg", follow_redirects=False)
        assert r.status_code == 302
        assert "idp.example.com" in r.headers["location"]

    @patch("api.v1.routes.auth.SSOService")
    def test_initiate_sso_login_bad_org(self, mock_svc):
        mock_svc.initiate_sso.side_effect = ValueError("SSO not configured")
        r = client.get("/v1/auth/sso/login/badorg")
        assert r.status_code == 400
        assert "not configured" in r.json()["detail"].lower()


class TestSAMLCallback:
    @patch("api.v1.routes.auth.SSOService")
    def test_saml_callback_success(self, mock_svc):
        mock_svc.handle_saml_callback = AsyncMock(return_value=({"id": 1}, "jwt-token-saml", None))
        r = client.post(
            "/v1/auth/sso/saml/callback",
            data={"SAMLResponse": "base64-saml-data", "RelayState": ""},
            follow_redirects=False,
        )
        assert r.status_code == 302
        assert "token=jwt-token-saml" in r.headers["location"]

    @patch("api.v1.routes.auth.SSOService")
    def test_saml_callback_error(self, mock_svc):
        mock_svc.handle_saml_callback = AsyncMock(side_effect=ValueError("Invalid SAML assertion"))
        r = client.post(
            "/v1/auth/sso/saml/callback",
            data={"SAMLResponse": "bad-data", "RelayState": ""},
            follow_redirects=False,
        )
        assert r.status_code == 302
        assert "error" in r.headers["location"]


class TestSSOStatus:
    @patch("api.v1.routes.auth.SSOService")
    def test_sso_status_enabled(self, mock_svc):
        mock_svc.get_org_by_slug.return_value = MagicMock(id=42)
        mock_svc.get_sso_config.return_value = MagicMock(
            enabled=True,
            provider="saml",
        )
        r = client.get("/v1/auth/sso/status/testorg")
        assert r.status_code == 200
        assert r.json()["enabled"] is True
        assert r.json()["provider"] == "saml"

    @patch("api.v1.routes.auth.SSOService")
    def test_sso_status_not_found(self, mock_svc):
        mock_svc.get_org_by_slug.return_value = None
        r = client.get("/v1/auth/sso/status/noorg")
        assert r.status_code == 404


class TestSPMetadata:
    @patch("api.v1.routes.auth.SAMLService")
    @patch("api.v1.routes.auth.SSOService")
    def test_sp_metadata(self, mock_sso, mock_saml):
        mock_sso.get_org_by_slug.return_value = MagicMock(id=42)
        mock_sso.get_sso_config.return_value = MagicMock(
            provider="saml",
            config={"sp_entity_id": "urn:test"},
        )
        mock_saml.generate_sp_metadata.return_value = "<xml>metadata</xml>"
        r = client.get("/v1/auth/sso/testorg/metadata")
        assert r.status_code == 200
        assert "xml" in r.headers["content-type"]
