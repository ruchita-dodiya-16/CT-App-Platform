"""Tests for Forge Invocation Token (FIT) verification."""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from unittest.mock import patch

import jwt
import pytest

from tests.fixtures.forge_payloads import FAKE_APP_ID, FAKE_INSTALLATION_ID, FAKE_SIGNING_SECRET, make_fit_claims


def _make_token(claims: dict, secret: str = FAKE_SIGNING_SECRET) -> str:
    return jwt.encode(claims, secret, algorithm="HS256")


@pytest.fixture
def verifier():
    with patch("plugins.platform.atlassian_forge.fit_verifier.get_settings") as m:
        m.return_value.FORGE_REMOTE_SIGNING_SECRET = FAKE_SIGNING_SECRET
        m.return_value.FORGE_APP_ID = FAKE_APP_ID
        from plugins.platform.atlassian_forge.fit_verifier import ForgeInvocationVerifier

        yield ForgeInvocationVerifier()


@pytest.mark.asyncio
async def test_valid_fit_token(verifier):
    claims = make_fit_claims()
    token = _make_token(claims)
    result = await verifier.verify(token)
    assert result.installation_id == FAKE_INSTALLATION_ID
    assert result.app_id == FAKE_APP_ID


@pytest.mark.asyncio
async def test_expired_fit_token(verifier):
    from plugins.platform.atlassian_forge.fit_verifier import FITVerificationError

    claims = make_fit_claims()
    claims["exp"] = int(time.time()) - 600  # expired 10 min ago
    token = _make_token(claims)
    with pytest.raises(FITVerificationError, match="token_expired"):
        await verifier.verify(token)


@pytest.mark.asyncio
async def test_wrong_secret_rejected(verifier):
    from plugins.platform.atlassian_forge.fit_verifier import FITVerificationError

    claims = make_fit_claims()
    token = _make_token(claims, secret="wrong-secret")
    with pytest.raises(FITVerificationError, match="invalid_token"):
        await verifier.verify(token)


@pytest.mark.asyncio
async def test_missing_secret_raises():
    from plugins.platform.atlassian_forge.fit_verifier import FITVerificationError, ForgeInvocationVerifier

    with patch("plugins.platform.atlassian_forge.fit_verifier.get_settings") as m:
        m.return_value.FORGE_REMOTE_SIGNING_SECRET = ""
        m.return_value.FORGE_APP_ID = ""
        verifier = ForgeInvocationVerifier()
        with pytest.raises(FITVerificationError, match="not configured"):
            await verifier.verify("some.token.here")


@pytest.mark.asyncio
async def test_invalid_issuer_rejected(verifier):
    from plugins.platform.atlassian_forge.fit_verifier import FITVerificationError

    claims = make_fit_claims()
    claims["iss"] = "some-other-issuer"
    token = _make_token(claims)
    with pytest.raises(FITVerificationError, match="invalid_issuer"):
        await verifier.verify(token)
