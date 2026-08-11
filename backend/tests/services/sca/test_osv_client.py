import json

import httpx
import pytest

from services.sca.errors import SCAOSVSourceError
from services.sca.osv_client import OSVClient


def test_osv_client_cache_hit(mock_redis):
    """TC-SEC-06: cached payload should round-trip and signal from_cache."""
    client = OSVClient(redis_client=mock_redis)
    payload = json.dumps({"advisories": []}, sort_keys=True)
    mock_redis.set("sca:osv:npm:lodash:1.0.0", payload)
    res = client.query(ecosystem="npm", name="lodash", version="1.0.0")
    assert res.from_cache is True, "cache-hit payloads must report from_cache=True"
    assert res.advisories == [], "advisories must round-trip exactly"


def test_osv_client_network_error_raises_scaosvsourceerror():
    """OSV client wraps transport errors as SCAOSVSourceError (typed)."""

    def _raise(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down")

    transport = httpx.MockTransport(_raise)
    http_client = httpx.Client(transport=transport)
    client = OSVClient(http_session=http_client)
    with pytest.raises(SCAOSVSourceError):
        client.query(ecosystem="npm", name="lodash", version="1.0.0")
