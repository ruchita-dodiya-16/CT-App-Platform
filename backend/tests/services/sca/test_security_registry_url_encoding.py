"""Security: registry HTTP URLs must percent-encode package names (no raw path/query injection)."""

from __future__ import annotations

import httpx

from services.sca.registry_clients import NpmRegistryClient, PyPIRegistryClient


def test_npm_registry_get_url_encodes_scope_delimiter() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(404)

    client = NpmRegistryClient(http_session=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.get_package_metadata("@acme/widget") is None
    assert len(seen) == 1
    assert "%40acme%2Fwidget" in seen[0]
    assert "/@acme/" not in seen[0]


def test_pypi_registry_get_url_encodes_reserved_path_chars() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(404)

    client = PyPIRegistryClient(http_session=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.get_package_metadata("requests?foo=1#frag") is None
    assert len(seen) == 1
    assert seen[0].startswith("https://pypi.org/pypi/")
    assert "%3Ffoo%3D1%23frag" in seen[0]
    assert seen[0].endswith("/json")
