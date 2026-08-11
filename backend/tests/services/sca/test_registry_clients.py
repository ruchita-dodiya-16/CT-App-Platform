from datetime import datetime, timezone

import httpx
import pytest

from services.sca.registry_clients import NpmRegistryClient, PyPIRegistryClient, SCARegistrySourceError


def test_npm_registry_client_network_error():
    def _raise(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down")

    http_client = httpx.Client(transport=httpx.MockTransport(_raise))
    client = NpmRegistryClient(http_session=http_client)
    with pytest.raises(SCARegistrySourceError):
        client.get_package_metadata("lodash")


def test_pypi_registry_client_network_error():
    def _raise(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down")

    http_client = httpx.Client(transport=httpx.MockTransport(_raise))
    client = PyPIRegistryClient(http_session=http_client)
    with pytest.raises(SCARegistrySourceError):
        client.get_package_metadata("requests")


def test_npm_registry_client_uses_package_created_time():
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "dist-tags": {"latest": "3.24.3"},
                "time": {
                    "created": "2017-01-01T12:00:00.000Z",
                    "1.0.0": "2017-01-02T12:00:00.000Z",
                    "3.24.3": "2026-04-15T12:00:00.000Z",
                },
                "versions": {"1.0.0": {}, "3.24.3": {"license": "MIT"}},
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(_handler))
    client = NpmRegistryClient(http_session=http_client)

    metadata = client.get_package_metadata("zod")

    assert metadata is not None
    assert metadata.created_at == datetime(2017, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_pypi_registry_client_uses_earliest_upload_across_releases():
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "info": {"version": "2.11.3", "license": "MIT"},
                "releases": {
                    "0.1.0": [
                        {"upload_time_iso_8601": "2017-01-02T12:00:00.000Z", "yanked": False},
                        {"upload_time_iso_8601": "2017-01-01T12:00:00.000Z", "yanked": False},
                    ],
                    "2.11.3": [{"upload_time_iso_8601": "2026-04-15T12:00:00.000Z", "yanked": False}],
                },
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(_handler))
    client = PyPIRegistryClient(http_session=http_client)

    metadata = client.get_package_metadata("pydantic")

    assert metadata is not None
    assert metadata.release_dates["0.1.0"] == datetime(2017, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    assert metadata.created_at == datetime(2017, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
