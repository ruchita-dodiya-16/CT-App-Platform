"""Extended SSO service tests: SAML response parsing, OIDC token parsing,
OIDCService helpers, and SAMLService.generate_sp_metadata.
All network calls are mocked.
"""

from __future__ import annotations

import base64
import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.sso_service import OIDCService, SAMLService, SSOUser

# ---------------------------------------------------------------------------
# Helpers to build SAML XML
# ---------------------------------------------------------------------------

_SAML_TEMPLATE = """\
<?xml version="1.0" encoding="UTF-8"?>
<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
                xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion">
  <samlp:Status>
    <samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/>
  </samlp:Status>
  <saml:Assertion>
    <saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">{email}</saml:NameID>
    <saml:AttributeStatement>
      {attrs}
    </saml:AttributeStatement>
  </saml:Assertion>
</samlp:Response>"""

_SAML_ATTR = '<saml:Attribute Name="{name}"><saml:AttributeValue>{val}</saml:AttributeValue></saml:Attribute>'

_SAML_FAILED = """\
<?xml version="1.0" encoding="UTF-8"?>
<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol">
  <samlp:Status>
    <samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Responder"/>
  </samlp:Status>
</samlp:Response>"""


def _encode(xml: str) -> str:
    return base64.b64encode(xml.encode()).decode()


# ---------------------------------------------------------------------------
# SAMLService.parse_saml_response
# ---------------------------------------------------------------------------


class TestParseSamlResponse:
    def test_basic_email_extraction(self):
        xml = _SAML_TEMPLATE.format(email="Alice@Example.COM", attrs="")
        user = SAMLService.parse_saml_response(_encode(xml), config={})
        assert user.email == "alice@example.com"

    def test_raises_on_invalid_base64(self):
        with pytest.raises(ValueError, match="Invalid SAML response encoding"):
            SAMLService.parse_saml_response("not-base64-!!!", config={})

    def test_raises_on_invalid_xml(self):
        bad = base64.b64encode(b"<not valid xml>>>").decode()
        with pytest.raises(ValueError, match="Invalid SAML XML"):
            SAMLService.parse_saml_response(bad, config={})

    def test_raises_when_status_not_success(self):
        with pytest.raises(ValueError, match="SAML authentication failed"):
            SAMLService.parse_saml_response(_encode(_SAML_FAILED), config={})

    def test_raises_when_no_assertion(self):
        xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol">
  <samlp:Status>
    <samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/>
  </samlp:Status>
</samlp:Response>"""
        with pytest.raises(ValueError, match="No assertion found"):
            SAMLService.parse_saml_response(_encode(xml), config={})

    def test_raises_when_no_name_id(self):
        xml = """\
<?xml version="1.0" encoding="UTF-8"?>
<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
                xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion">
  <samlp:Status>
    <samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/>
  </samlp:Status>
  <saml:Assertion/>
</samlp:Response>"""
        with pytest.raises(ValueError, match="No NameID found"):
            SAMLService.parse_saml_response(_encode(xml), config={})

    def test_extracts_display_name_attribute(self):
        attrs = _SAML_ATTR.format(name="displayName", val="Alice Smith")
        xml = _SAML_TEMPLATE.format(email="alice@example.com", attrs=attrs)
        user = SAMLService.parse_saml_response(_encode(xml), config={})
        assert user.name == "Alice Smith"

    def test_extracts_first_last_name(self):
        attrs = _SAML_ATTR.format(name="firstName", val="Alice") + _SAML_ATTR.format(name="lastName", val="Smith")
        xml = _SAML_TEMPLATE.format(email="alice@example.com", attrs=attrs)
        user = SAMLService.parse_saml_response(_encode(xml), config={})
        assert user.first_name == "Alice"
        assert user.last_name == "Smith"
        assert user.name == "Alice Smith"

    def test_extracts_groups(self):
        attrs = _SAML_ATTR.format(name="groups", val="admins")
        xml = _SAML_TEMPLATE.format(email="alice@example.com", attrs=attrs)
        user = SAMLService.parse_saml_response(_encode(xml), config={})
        assert user.groups == ["admins"]

    def test_attribute_mapping(self):
        attrs = _SAML_ATTR.format(name="custom_name", val="Custom User")
        xml = _SAML_TEMPLATE.format(email="alice@example.com", attrs=attrs)
        config = {"attribute_mapping": {"name": "custom_name"}}
        user = SAMLService.parse_saml_response(_encode(xml), config=config)
        assert user.name == "Custom User"

    def test_returns_sso_user_instance(self):
        xml = _SAML_TEMPLATE.format(email="bob@example.com", attrs="")
        user = SAMLService.parse_saml_response(_encode(xml), config={})
        assert isinstance(user, SSOUser)
        assert user.email == "bob@example.com"


# ---------------------------------------------------------------------------
# SAMLService.generate_sp_metadata
# ---------------------------------------------------------------------------


class TestGenerateSpMetadata:
    def test_contains_entity_id(self):
        config = {"sp_entity_id": "https://myapp.example.com/saml/metadata"}
        xml = SAMLService.generate_sp_metadata("my-org", config)
        assert "https://myapp.example.com/saml/metadata" in xml

    def test_default_entity_id_uses_org_slug(self):
        xml = SAMLService.generate_sp_metadata("test-org", {})
        assert "test-org" in xml

    def test_contains_acs_url(self):
        xml = SAMLService.generate_sp_metadata("org", {})
        assert "AssertionConsumerService" in xml

    def test_valid_xml_structure(self):
        import defusedxml.ElementTree as ET

        xml = SAMLService.generate_sp_metadata("org", {})
        # Should not raise
        root = ET.fromstring(xml)
        assert root is not None


# ---------------------------------------------------------------------------
# OIDCService.parse_id_token
# ---------------------------------------------------------------------------


class TestParseIdToken:
    def _make_token(self, claims: dict) -> str:
        import jwt

        return jwt.encode(claims, "secret", algorithm="HS256")

    def test_extracts_email(self):
        token = self._make_token({"email": "User@Example.COM", "sub": "123"})
        user = OIDCService.parse_id_token(token, config={})
        assert user.email == "user@example.com"

    def test_raises_when_no_email(self):
        token = self._make_token({"sub": "123"})
        with pytest.raises(ValueError, match="No email"):
            OIDCService.parse_id_token(token, config={})

    def test_extracts_name_fields(self):
        token = self._make_token(
            {
                "email": "alice@example.com",
                "name": "Alice Smith",
                "given_name": "Alice",
                "family_name": "Smith",
            }
        )
        user = OIDCService.parse_id_token(token, config={})
        assert user.name == "Alice Smith"
        assert user.first_name == "Alice"
        assert user.last_name == "Smith"

    def test_raises_on_invalid_token(self):
        with pytest.raises(ValueError, match="Invalid ID token"):
            OIDCService.parse_id_token("not.a.jwt", config={})

    def test_nonce_validation_passes_when_matching(self):
        token = self._make_token({"email": "a@b.com", "nonce": "abc123"})
        user = OIDCService.parse_id_token(token, config={}, nonce="abc123")
        assert user.email == "a@b.com"

    def test_nonce_validation_fails_when_mismatch(self):
        token = self._make_token({"email": "a@b.com", "nonce": "abc123"})
        with pytest.raises(ValueError, match="Invalid nonce"):
            OIDCService.parse_id_token(token, config={}, nonce="different")

    def test_extracts_groups(self):
        token = self._make_token({"email": "a@b.com", "groups": ["admin", "dev"]})
        user = OIDCService.parse_id_token(token, config={})
        assert user.groups == ["admin", "dev"]


# ---------------------------------------------------------------------------
# OIDCService.generate_auth_url
# ---------------------------------------------------------------------------


class TestOIDCGenerateAuthUrl:
    def test_includes_required_params(self):
        config = {
            "authorization_endpoint": "https://idp.example.com/auth",
            "client_id": "my-client",
            "scopes": ["openid", "email"],
        }
        url, state = OIDCService.generate_auth_url(org_id=1, config=config)
        assert "client_id=my-client" in url
        assert "openid" in url
        assert state  # non-empty

    def test_raises_when_no_authorization_endpoint(self):
        with pytest.raises(ValueError, match="authorization_endpoint"):
            OIDCService.generate_auth_url(org_id=1, config={"client_id": "x"})

    def test_raises_when_no_client_id(self):
        with pytest.raises(ValueError, match="client_id"):
            OIDCService.generate_auth_url(
                org_id=1,
                config={"authorization_endpoint": "https://idp.example.com/auth"},
            )


# ---------------------------------------------------------------------------
# OIDCService.exchange_code
# ---------------------------------------------------------------------------


class TestOIDCExchangeCode:
    @pytest.mark.asyncio
    async def test_raises_when_missing_config(self):
        with pytest.raises(ValueError, match="token_endpoint"):
            await OIDCService.exchange_code("code123", config={})

    @pytest.mark.asyncio
    async def test_calls_token_endpoint(self):
        config = {
            "token_endpoint": "https://idp.example.com/token",
            "client_id": "cid",
            "client_secret": "secret",
        }
        mock_response = MagicMock()
        mock_response.json.return_value = {"access_token": "tok", "id_token": "id"}
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response

        with patch("services.sso_service.httpx.AsyncClient") as mock_cls:
            mock_cls.return_value.__aenter__.return_value = mock_client
            result = await OIDCService.exchange_code("code123", config=config)

        assert result["access_token"] == "tok"
        mock_client.post.assert_called_once()
