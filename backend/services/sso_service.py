"""
SSO Service - Single Sign-On authentication for organizations.

Supports:
- SAML 2.0 (Okta, Azure AD, OneLogin, etc.)
- OIDC (OpenID Connect)
- OAuth 2.0

This service handles:
- SSO configuration management
- Authentication flow initiation
- Response/token validation
- User provisioning from SSO
"""

import base64
import secrets
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

import defusedxml.ElementTree as ET
import httpx
import jwt

from core.config import get_settings
from database.db import SessionLocal
from database.models import Organization, OrgMember, OrgSSOConfig, User

# ========== Configuration ==========

_settings = get_settings()
SSO_CALLBACK_BASE = _settings.SSO_CALLBACK_BASE
JWT_SECRET = _settings.JWT_SECRET
JWT_ALGORITHM = _settings.JWT_ALGORITHM


# ========== Data Classes ==========


@dataclass
class SSOUser:
    """User information extracted from SSO response."""

    email: str
    name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    groups: Optional[list] = None
    attributes: Optional[Dict[str, Any]] = None


@dataclass
class SSOState:
    """State for SSO flow (stored in session/cache)."""

    org_id: int
    provider: str
    nonce: str
    redirect_uri: Optional[str] = None
    created_at: datetime = None

    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.utcnow()


# ========== SSO State Storage (In-Memory for now) ==========
# In production, use Redis or database

_sso_states: Dict[str, SSOState] = {}


def store_sso_state(state_id: str, state: SSOState):
    """Store SSO state for callback validation."""
    _sso_states[state_id] = state
    # Clean old states (older than 10 minutes)
    cutoff = datetime.utcnow() - timedelta(minutes=10)
    expired = [k for k, v in _sso_states.items() if v.created_at < cutoff]
    for k in expired:
        del _sso_states[k]


def get_sso_state(state_id: str) -> Optional[SSOState]:
    """Retrieve and remove SSO state."""
    return _sso_states.pop(state_id, None)


# ========== SAML Service ==========


class SAMLService:
    """SAML 2.0 authentication service."""

    @staticmethod
    def generate_authn_request(
        org_id: int, config: Dict[str, Any], relay_state: Optional[str] = None
    ) -> Tuple[str, str]:
        """
        Generate SAML AuthnRequest and return (redirect_url, state_id).
        """
        sp_entity_id = config.get("sp_entity_id", f"{SSO_CALLBACK_BASE}/v1/auth/sso/saml/metadata")
        acs_url = f"{SSO_CALLBACK_BASE}/v1/auth/sso/saml/callback"
        idp_sso_url = config.get("idp_sso_url")

        if not idp_sso_url:
            raise ValueError("IdP SSO URL not configured")

        # Generate request ID and state
        request_id = f"_{''.join(secrets.token_hex(16))}"
        state_id = secrets.token_urlsafe(32)

        # Store state for callback
        store_sso_state(
            state_id,
            SSOState(
                org_id=org_id,
                provider="saml",
                nonce=request_id,
                redirect_uri=relay_state,
            ),
        )

        # Build SAML AuthnRequest
        issue_instant = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

        authn_request = f'''<?xml version="1.0" encoding="UTF-8"?>
<samlp:AuthnRequest
    xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"
    xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
    ID="{request_id}"
    Version="2.0"
    IssueInstant="{issue_instant}"
    Destination="{idp_sso_url}"
    AssertionConsumerServiceURL="{acs_url}"
    ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">
    <saml:Issuer>{sp_entity_id}</saml:Issuer>
    <samlp:NameIDPolicy
        Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
        AllowCreate="true"/>
</samlp:AuthnRequest>'''

        # Encode request
        import zlib

        compressed = zlib.compress(authn_request.encode("utf-8"))[2:-4]
        encoded = base64.b64encode(compressed).decode("utf-8")
        url_encoded = urllib.parse.quote(encoded, safe="")

        # Build redirect URL
        redirect_url = f"{idp_sso_url}?SAMLRequest={url_encoded}"
        if relay_state:
            redirect_url += f"&RelayState={urllib.parse.quote(state_id)}"
        else:
            redirect_url += f"&RelayState={state_id}"

        return redirect_url, state_id

    @staticmethod
    def parse_saml_response(saml_response: str, config: Dict[str, Any]) -> SSOUser:
        """
        Parse and validate SAML response, extract user info.
        """
        # Decode response
        try:
            decoded = base64.b64decode(saml_response)
            xml_str = decoded.decode("utf-8")
        except Exception as e:
            raise ValueError(f"Invalid SAML response encoding: {e}")

        # Parse XML
        try:
            root = ET.fromstring(xml_str)
        except ET.ParseError as e:
            raise ValueError(f"Invalid SAML XML: {e}")

        # Define namespaces
        ns = {
            "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
            "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
        }

        # Check status
        status = root.find(".//samlp:StatusCode", ns)
        if status is not None:
            status_value = status.get("Value", "")
            if "Success" not in status_value:
                raise ValueError(f"SAML authentication failed: {status_value}")

        # Extract assertion
        assertion = root.find(".//saml:Assertion", ns)
        if assertion is None:
            raise ValueError("No assertion found in SAML response")

        # Extract NameID (email)
        name_id = assertion.find(".//saml:NameID", ns)
        if name_id is None or not name_id.text:
            raise ValueError("No NameID found in SAML assertion")

        email = name_id.text.strip().lower()

        # Extract attributes
        attributes = {}
        attr_statement = assertion.find(".//saml:AttributeStatement", ns)
        if attr_statement is not None:
            for attr in attr_statement.findall("saml:Attribute", ns):
                attr_name = attr.get("Name", "")
                values = [v.text for v in attr.findall("saml:AttributeValue", ns) if v.text]
                if values:
                    attributes[attr_name] = values[0] if len(values) == 1 else values

        # Map attributes to user fields
        attr_mapping = config.get("attribute_mapping", {})

        name = None
        first_name = None
        last_name = None
        groups = None

        # Try to get name from attributes
        for attr_key in ["name", "displayName", "cn"]:
            mapped_key = attr_mapping.get(attr_key, attr_key)
            if mapped_key in attributes:
                name = attributes[mapped_key]
                break

        # Try first/last name
        for attr_key in ["firstName", "givenName"]:
            mapped_key = attr_mapping.get(attr_key, attr_key)
            if mapped_key in attributes:
                first_name = attributes[mapped_key]
                break

        for attr_key in ["lastName", "sn", "surname"]:
            mapped_key = attr_mapping.get(attr_key, attr_key)
            if mapped_key in attributes:
                last_name = attributes[mapped_key]
                break

        # Try groups
        for attr_key in ["groups", "memberOf", "Group"]:
            mapped_key = attr_mapping.get(attr_key, attr_key)
            if mapped_key in attributes:
                groups_val = attributes[mapped_key]
                groups = groups_val if isinstance(groups_val, list) else [groups_val]
                break

        # Build name if not found
        if not name and (first_name or last_name):
            name = f"{first_name or ''} {last_name or ''}".strip()

        return SSOUser(
            email=email,
            name=name,
            first_name=first_name,
            last_name=last_name,
            groups=groups,
            attributes=attributes,
        )

    @staticmethod
    def generate_sp_metadata(org_slug: str, config: Dict[str, Any]) -> str:
        """Generate Service Provider metadata XML."""
        sp_entity_id = config.get("sp_entity_id", f"{SSO_CALLBACK_BASE}/v1/auth/sso/{org_slug}/metadata")
        acs_url = f"{SSO_CALLBACK_BASE}/v1/auth/sso/saml/callback"

        metadata = f'''<?xml version="1.0" encoding="UTF-8"?>
<md:EntityDescriptor
    xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata"
    entityID="{sp_entity_id}">
    <md:SPSSODescriptor
        AuthnRequestsSigned="false"
        WantAssertionsSigned="true"
        protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
        <md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>
        <md:AssertionConsumerService
            Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
            Location="{acs_url}"
            index="0"
            isDefault="true"/>
    </md:SPSSODescriptor>
</md:EntityDescriptor>'''

        return metadata


# ========== OIDC Service ==========


class OIDCService:
    """OpenID Connect authentication service."""

    @staticmethod
    async def get_discovery_document(issuer: str) -> Dict[str, Any]:
        """Fetch OIDC discovery document."""
        discovery_url = f"{issuer.rstrip('/')}/.well-known/openid-configuration"
        async with httpx.AsyncClient() as client:
            response = await client.get(discovery_url, timeout=10)
            response.raise_for_status()
            return response.json()

    @staticmethod
    def generate_auth_url(org_id: int, config: Dict[str, Any], redirect_uri: Optional[str] = None) -> Tuple[str, str]:
        """
        Generate OIDC authorization URL and return (auth_url, state_id).
        """
        auth_endpoint = config.get("authorization_endpoint")
        client_id = config.get("client_id")
        scopes = config.get("scopes", ["openid", "email", "profile"])

        if not auth_endpoint or not client_id:
            raise ValueError("OIDC authorization_endpoint and client_id required")

        # Generate state and nonce
        state_id = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)

        # Store state
        store_sso_state(
            state_id,
            SSOState(
                org_id=org_id,
                provider="oidc",
                nonce=nonce,
                redirect_uri=redirect_uri,
            ),
        )

        # Build callback URL
        callback_url = f"{SSO_CALLBACK_BASE}/v1/auth/sso/oidc/callback"

        # Build auth URL
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": callback_url,
            "scope": " ".join(scopes),
            "state": state_id,
            "nonce": nonce,
        }

        auth_url = f"{auth_endpoint}?{urllib.parse.urlencode(params)}"
        return auth_url, state_id

    @staticmethod
    async def exchange_code(code: str, config: Dict[str, Any]) -> Dict[str, Any]:
        """Exchange authorization code for tokens."""
        token_endpoint = config.get("token_endpoint")
        client_id = config.get("client_id")
        client_secret = config.get("client_secret")

        if not all([token_endpoint, client_id, client_secret]):
            raise ValueError("OIDC token_endpoint, client_id, client_secret required")

        callback_url = f"{SSO_CALLBACK_BASE}/v1/auth/sso/oidc/callback"

        async with httpx.AsyncClient() as client:
            response = await client.post(
                token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": callback_url,
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                timeout=10,
            )
            response.raise_for_status()
            return response.json()

    @staticmethod
    def parse_id_token(id_token: str, config: Dict[str, Any], nonce: Optional[str] = None) -> SSOUser:
        """Parse and validate ID token, extract user info."""
        # Decode without verification first to get header
        try:
            jwt.get_unverified_header(id_token)
            claims = jwt.decode(id_token, options={"verify_signature": False})
        except jwt.InvalidTokenError as e:
            raise ValueError(f"Invalid ID token: {e}")

        # Validate nonce if provided
        if nonce and claims.get("nonce") != nonce:
            raise ValueError("Invalid nonce in ID token")

        # Extract user info
        email = claims.get("email")
        if not email:
            raise ValueError("No email in ID token")

        return SSOUser(
            email=email.lower(),
            name=claims.get("name"),
            first_name=claims.get("given_name"),
            last_name=claims.get("family_name"),
            groups=claims.get("groups"),
            attributes=claims,
        )

    @staticmethod
    async def get_userinfo(access_token: str, config: Dict[str, Any]) -> Dict[str, Any]:
        """Fetch user info from userinfo endpoint."""
        userinfo_endpoint = config.get("userinfo_endpoint")
        if not userinfo_endpoint:
            return {}

        async with httpx.AsyncClient() as client:
            response = await client.get(
                userinfo_endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
            )
            response.raise_for_status()
            return response.json()


# ========== Main SSO Service ==========


class SSOService:
    """Main SSO service coordinating different providers."""

    @staticmethod
    def get_sso_config(org_id: int) -> Optional[OrgSSOConfig]:
        """Get SSO configuration for an organization."""
        with SessionLocal() as db:
            return (
                db.query(OrgSSOConfig)
                .filter(OrgSSOConfig.organization_id == org_id, OrgSSOConfig.enabled == True)
                .first()
            )

    @staticmethod
    def get_org_by_slug(slug: str) -> Optional[Organization]:
        """Get organization by slug."""
        with SessionLocal() as db:
            return db.query(Organization).filter(Organization.slug == slug, Organization.status == "active").first()

    @staticmethod
    def initiate_sso(org_slug: str, redirect_uri: Optional[str] = None) -> Tuple[str, str]:
        """
        Initiate SSO flow for an organization.
        Returns (redirect_url, state_id).
        """
        org = SSOService.get_org_by_slug(org_slug)
        if not org:
            raise ValueError(f"Organization '{org_slug}' not found")

        sso_config = SSOService.get_sso_config(org.id)
        if not sso_config or not sso_config.enabled:
            raise ValueError(f"SSO not enabled for '{org_slug}'")

        provider = sso_config.provider
        config = sso_config.config

        if provider == "saml":
            return SAMLService.generate_authn_request(org.id, config, redirect_uri)
        elif provider in ("oidc", "oauth2"):
            return OIDCService.generate_auth_url(org.id, config, redirect_uri)
        else:
            raise ValueError(f"Unsupported SSO provider: {provider}")

    @staticmethod
    def validate_email_domain(email: str, sso_config: OrgSSOConfig) -> bool:
        """Check if email domain is allowed."""
        domain_whitelist = sso_config.domain_whitelist or []
        if not domain_whitelist:
            return True  # No whitelist = allow all

        email_domain = email.split("@")[-1].lower()
        return email_domain in [d.lower() for d in domain_whitelist]

    @staticmethod
    def provision_user(sso_user: SSOUser, org_id: int, sso_config: OrgSSOConfig) -> Tuple[User, OrgMember, bool]:
        """
        Provision or update user from SSO.
        Returns (user, org_member, is_new_user).
        """
        with SessionLocal() as db:
            # Check domain whitelist
            if not SSOService.validate_email_domain(sso_user.email, sso_config):
                raise ValueError("Email domain not allowed for this organization")

            # Find or create user
            user = db.query(User).filter(User.email == sso_user.email).first()

            is_new_user = False

            if not user:
                if not sso_config.auto_provision:
                    raise ValueError("User not found and auto-provisioning is disabled")

                # Create new user
                user_name = (
                    sso_user.name
                    or f"{sso_user.first_name or ''} {sso_user.last_name or ''}".strip()
                    or sso_user.email.split("@")[0]
                )

                user = User(
                    email=sso_user.email,
                    user_name=user_name,
                    auth_provider="sso",
                    is_active=True,
                    is_verified=True,  # SSO users are pre-verified
                    profile_data={
                        "sso_provider": sso_config.provider,
                        "sso_attributes": sso_user.attributes or {},
                    },
                )
                db.add(user)
                db.flush()
                is_new_user = True

                # Assign free trial subscription (as fallback if org doesn't have subscription)
                try:
                    from database.models.subscription_models import SubscriptionPlan, UserSubscription

                    free_plan = db.query(SubscriptionPlan).filter(SubscriptionPlan.plan_type == "free").first()
                    if free_plan:
                        user_sub = UserSubscription(
                            user_id=user.id,
                            plan_id=free_plan.id,
                            status="active",
                            billing_cycle="monthly",
                        )
                        db.add(user_sub)
                except Exception:
                    pass  # Subscription tables may not exist yet

            # Find or create org membership
            member = (
                db.query(OrgMember).filter(OrgMember.organization_id == org_id, OrgMember.user_id == user.id).first()
            )

            if not member:
                # Check per-role seat limit before provisioning a new membership
                from services.organization_service import OrganizationService

                OrganizationService._check_seat_limit(org_id, sso_config.default_role or "member", db)
                member = OrgMember(
                    organization_id=org_id,
                    user_id=user.id,
                    role=sso_config.default_role or "member",
                    is_active=True,
                )
                db.add(member)
            elif not member.is_active:
                member.is_active = True

            db.commit()
            db.refresh(user)
            db.refresh(member)

            return user, member, is_new_user

    @staticmethod
    def generate_jwt_token(user: User, org_id: int, org_role: str = "member") -> str:
        """Generate JWT token for authenticated user with org context."""
        from services.auth_service import AuthService

        # Get user with platform roles
        user_data = AuthService.get_user_by_id(user.id)
        platform_roles = user_data.get("roles", []) if user_data else []

        payload = {
            "sub": str(user.id),
            "email": user.email,
            "user_name": user.user_name,
            "roles": platform_roles,
            "org_id": org_id,
            "org_role": org_role,
            "iat": datetime.utcnow(),
            "exp": datetime.utcnow() + timedelta(hours=24),
        }

        return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

    @staticmethod
    async def handle_saml_callback(saml_response: str, relay_state: str) -> Tuple[User, str, str]:
        """
        Handle SAML callback.
        Returns (user, jwt_token, redirect_uri).
        """
        # Get state
        state = get_sso_state(relay_state)
        if not state:
            raise ValueError("Invalid or expired SSO state")

        # Get SSO config
        sso_config = SSOService.get_sso_config(state.org_id)
        if not sso_config:
            raise ValueError("SSO configuration not found")

        # Parse SAML response
        sso_user = SAMLService.parse_saml_response(saml_response, sso_config.config)

        # Provision user
        user, member, _ = SSOService.provision_user(sso_user, state.org_id, sso_config)

        # Generate JWT with org role
        token = SSOService.generate_jwt_token(user, state.org_id, member.role)

        return user, token, state.redirect_uri

    @staticmethod
    async def handle_oidc_callback(code: str, state_id: str) -> Tuple[User, str, str]:
        """
        Handle OIDC callback.
        Returns (user, jwt_token, redirect_uri).
        """
        # Get state
        state = get_sso_state(state_id)
        if not state:
            raise ValueError("Invalid or expired SSO state")

        # Get SSO config
        sso_config = SSOService.get_sso_config(state.org_id)
        if not sso_config:
            raise ValueError("SSO configuration not found")

        config = sso_config.config

        # Exchange code for tokens
        tokens = await OIDCService.exchange_code(code, config)

        # Parse ID token
        id_token = tokens.get("id_token")
        if not id_token:
            raise ValueError("No ID token in response")

        sso_user = OIDCService.parse_id_token(id_token, config, state.nonce)

        # Optionally fetch more user info
        access_token = tokens.get("access_token")
        if access_token and config.get("userinfo_endpoint"):
            try:
                userinfo = await OIDCService.get_userinfo(access_token, config)
                if userinfo.get("groups"):
                    sso_user.groups = userinfo["groups"]
            except Exception:
                pass  # Userinfo is optional

        # Provision user
        user, member, _ = SSOService.provision_user(sso_user, state.org_id, sso_config)

        # Generate JWT with org role
        token = SSOService.generate_jwt_token(user, state.org_id, member.role)

        return user, token, state.redirect_uri
