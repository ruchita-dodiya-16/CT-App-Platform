"""Security utilities: webhook verification, field encryption, API key scoping."""

from __future__ import annotations

import hashlib
import hmac
import logging
from functools import lru_cache

logger = logging.getLogger(__name__)


# ──────────── Webhook Signature Verification ────────────


def verify_github_webhook(payload_body: bytes, signature_header: str, secret: str) -> bool:
    """Verify GitHub webhook HMAC-SHA256 signature."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), payload_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def verify_slack_webhook(payload_body: bytes, timestamp: str, signature: str, secret: str) -> bool:
    """Verify Slack request signature (v0)."""
    if not timestamp or not signature:
        return False
    sig_basestring = f"v0:{timestamp}:{payload_body.decode('utf-8')}"
    expected = "v0=" + hmac.new(secret.encode(), sig_basestring.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_azure_devops_webhook(payload_body: bytes, auth_header: str, secret: str) -> bool:
    """Verify Azure DevOps webhook Basic auth (username:password base64)."""
    import base64

    if not auth_header or not auth_header.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(auth_header[6:]).decode()
        _, password = decoded.split(":", 1)
        return hmac.compare_digest(password, secret)
    except Exception:
        return False


# ──────────── Field-Level Encryption ────────────


@lru_cache(maxsize=1)
def _get_fernet():
    """Get a cached Fernet instance using the ENCRYPTION_KEY setting."""
    from cryptography.fernet import Fernet

    from core.config import get_settings

    key = get_settings().ENCRYPTION_KEY
    if not key:
        raise RuntimeError("ENCRYPTION_KEY environment variable is required for credential encryption")
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_field(plaintext: str) -> str:
    """Encrypt a string value for database storage. Returns base64-encoded ciphertext."""
    if not plaintext:
        return plaintext
    f = _get_fernet()
    return f.encrypt(plaintext.encode()).decode()


def decrypt_field(ciphertext: str) -> str:
    """Decrypt a base64-encoded ciphertext from the database."""
    if not ciphertext:
        return ciphertext
    f = _get_fernet()
    return f.decrypt(ciphertext.encode()).decode()


# ──────────── API Key Scoping ────────────

API_KEY_SCOPES = {
    # ── Full access ──────────────────────────────────────────────────────────
    "full": "Full access — all API endpoints",
    # ── Threat Modelling (TAA) ───────────────────────────────────────────────
    "taa:read": "Read threat models and analysis results",
    "taa:write": "Create and update threat models",
    "taa:run": "Execute threat modelling analysis",
    # ── PR / Code Analysis (CAA) ─────────────────────────────────────────────
    "caa:read": "Read PR and code analysis results",
    "caa:write": "Manage code analysis configurations",
    "caa:run": "Trigger PR and code analysis runs",
    # ── Project Analysis (consume aggregated results) ────────────────────────
    "project_analysis:read": "Read project-level analysis results",
    "project_analysis:run": "Run project-level analysis",
    # ── MCP (Model Context Protocol) ────────────────────────────────────────
    # MCP endpoints require governance:analyze (intent / diff / graph checks)
    # and governance:write (decision recording). Use mcp:connect for both.
    "mcp:connect": "Connect and invoke MCP security endpoints",
    # ── Governance ───────────────────────────────────────────────────────────
    "governance:read": "Read governance policies and traces",
    "governance:write": "Manage governance policies",
    "governance:analyze": "Submit payloads for governance analysis",
    # ── Repositories & Integrations ──────────────────────────────────────────
    "repositories:read": "List and view repositories",
    "plugins:read": "List and view plugin configurations",
    "plugins:write": "Connect and manage plugins",
    # ── IDE ───────────────────────────────────────────────────────────────────
    "ide:write": "IDE extension setup and session management",
}


# Maps composite scope aliases to the underlying resource:action pairs they cover.
# When a scope alias is granted, all mapped scopes are considered satisfied.
_SCOPE_ALIASES: dict[str, list[str]] = {
    "mcp:connect": ["governance:analyze", "governance:write", "governance:read"],
}


def validate_api_key_scope(required_scope: str, granted_scopes: list[str]) -> bool:
    """Check if the required scope is satisfied by the granted scopes.

    Supports:
    - Exact match: 'taa:read' in granted
    - Wildcard:    'taa:*' in granted covers any 'taa:...'
    - 'full':      grants everything
    - Aliases:     'mcp:connect' covers governance:analyze / write / read
    """
    if "full" in granted_scopes:
        return True
    if required_scope in granted_scopes:
        return True
    resource = required_scope.split(":")[0] if ":" in required_scope else ""
    if f"{resource}:*" in granted_scopes:
        return True
    # Check if any granted alias covers the required scope
    for alias in granted_scopes:
        for covered in _SCOPE_ALIASES.get(alias, []):
            if covered == required_scope:
                return True
            alias_resource = covered.split(":")[0] if ":" in covered else ""
            if f"{alias_resource}:*" in granted_scopes:
                return True
    return False
