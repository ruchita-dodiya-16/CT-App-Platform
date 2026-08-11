from __future__ import annotations

import httpx
import pytest

from extractors.external._common import ExternalConfigurationError, ExternalHttpClient, FeedHttpConfig
from extractors.external.cisa_kev.client import CisaKevClient
from extractors.external.cisa_kev.config import CisaKevSettings
from extractors.external.epss.client import EpssClient
from extractors.external.epss.config import EpssSettings
from extractors.external.ghsa.client import GhsaClient
from extractors.external.ghsa.config import GhsaSettings
from extractors.external.mitre_cwe.client import MitreCweClient
from extractors.external.mitre_cwe.config import MitreCweSettings
from extractors.external.mitre_d3fend.client import MitreD3fendClient
from extractors.external.mitre_d3fend.config import MitreD3fendSettings
from extractors.external.nvd.client import NvdClient
from extractors.external.nvd.config import NvdSettings
from extractors.external.osv.client import OsvClient
from extractors.external.osv.config import OsvSettings
from extractors.external.owasp.client import OwaspClient
from extractors.external.owasp.config import OwaspSettings


def test_nvd_client_pagination_shape() -> None:
    body = {
        "resultsPerPage": 1,
        "startIndex": 0,
        "totalResults": 2,
        "vulnerabilities": [
            {"cve": {"id": "CVE-2024-0001", "metrics": {}}, "other": 1},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body, request=request)

    transport = httpx.MockTransport(handler)
    http = ExternalHttpClient(
        FeedHttpConfig(base_url="https://services.nvd.nist.gov", max_retries=1),
        client=httpx.Client(transport=transport),
    )
    client = NvdClient(NvdSettings(), http=http)
    try:
        page = client.fetch_cve_page(start_index=0)
        assert page.next_cursor == "1"
        assert len(page.items) == 1
        assert page.items[0]["cve"]["id"] == "CVE-2024-0001"
    finally:
        client.close()


def test_epss_client_pagination_without_total() -> None:
    payload = {"data": [{"cve": "CVE-2023-1", "epss": "0.1", "percentile": "0.2", "date": "2024-01-01"}]}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload, request=request)

    transport = httpx.MockTransport(handler)
    http = ExternalHttpClient(
        FeedHttpConfig(base_url="https://api.first.org/data/v1", max_retries=1),
        client=httpx.Client(transport=transport),
    )
    client = EpssClient(EpssSettings(), http=http)
    try:
        page = client.fetch_scores_page(offset=0)
        assert page.items[0]["cve"] == "CVE-2023-1"
        assert page.next_cursor is None
    finally:
        client.close()


def test_cisa_kev_client_iter_vulnerabilities() -> None:
    catalog = {
        "title": "t",
        "vulnerabilities": [{"cveID": "CVE-2021-1234", "vendorProject": "v", "product": "p"}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=catalog, request=request)

    transport = httpx.MockTransport(handler)
    http = ExternalHttpClient(
        FeedHttpConfig(base_url="https://www.cisa.gov", max_retries=1),
        client=httpx.Client(transport=transport),
    )
    settings = CisaKevSettings(catalog_url="https://www.cisa.gov/feeds/known.json")
    client = CisaKevClient(settings, http=http)
    try:
        data = client.fetch_catalog()
        rows = client.iter_vulnerabilities(data)
        assert rows[0]["cveID"] == "CVE-2021-1234"
    finally:
        client.close()


def test_mitre_d3fend_requires_artifact_url() -> None:
    with pytest.raises(ExternalConfigurationError):
        MitreD3fendClient(MitreD3fendSettings(artifact_url=""))


def test_clients_reject_http_base_urls() -> None:
    with pytest.raises(ExternalConfigurationError):
        NvdClient(NvdSettings(base_url="http://services.nvd.nist.gov"))
    with pytest.raises(ExternalConfigurationError):
        EpssClient(EpssSettings(base_url="http://api.first.org/data/v1"))
    with pytest.raises(ExternalConfigurationError):
        OsvClient(OsvSettings(base_url="http://api.osv.dev"))


def test_ghsa_rejects_token_on_non_github_host() -> None:
    with pytest.raises(ExternalConfigurationError):
        GhsaClient(
            GhsaSettings(
                base_url="https://mirror.example.test/api",
                github_token="secret-token",
            )
        )


def test_d3fend_preserves_query_string_in_artifact_url() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            200,
            content=b"{}",
            headers={"content-type": "application/ld+json"},
            request=request,
        )

    transport = httpx.MockTransport(handler)
    http = ExternalHttpClient(
        FeedHttpConfig(base_url="https://downloads.example.test", max_retries=1),
        client=httpx.Client(transport=transport),
    )
    client = MitreD3fendClient(
        MitreD3fendSettings(
            artifact_url="https://downloads.example.test/d3fend.json?sig=abc123&expires=10"
        ),
        http=http,
    )
    try:
        payload, content_type = client.fetch_ontology_bytes()
        assert payload == b"{}"
        assert content_type == "application/ld+json"
    finally:
        client.close()
    assert seen == ["https://downloads.example.test/d3fend.json?sig=abc123&expires=10"]


def test_osv_get_vuln_encodes_path_segment() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"id": "GHSA-1234/unsafe"}, request=request)

    transport = httpx.MockTransport(handler)
    http = ExternalHttpClient(
        FeedHttpConfig(base_url="https://api.osv.dev", max_retries=1),
        client=httpx.Client(transport=transport),
    )
    client = OsvClient(OsvSettings(), http=http)
    try:
        body = client.get_vuln("GHSA-1234/unsafe")
        assert body["id"] == "GHSA-1234/unsafe"
    finally:
        client.close()
    assert seen == ["https://api.osv.dev/v1/vulns/GHSA-1234%2Funsafe"]


def test_mitre_cwe_load_weakness_dicts_parses_zip() -> None:
    client = MitreCweClient(
        MitreCweSettings(cwec_zip_url="https://cwe.mitre.org/data/xml/cwec_latest.xml.zip"),
        http=ExternalHttpClient(
            FeedHttpConfig(base_url="https://cwe.mitre.org", max_retries=1),
            client=httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, request=request))),
        ),
    )
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<Weakness_Catalog>
  <Weaknesses>
    <Weakness ID="79" Name="XSS" Abstraction="Variant" Structure="Simple" Status="Stable" />
  </Weaknesses>
</Weakness_Catalog>
"""
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("cwe.xml", xml)

    try:
        rows = client.load_weakness_dicts(buffer.getvalue())
    finally:
        client.close()

    assert rows == [
        {
            "id": "CWE-79",
            "cwe_id": "79",
            "name": "XSS",
            "abstraction": "Variant",
            "structure": "Simple",
            "status": "Stable",
        }
    ]


def test_owasp_preserves_query_string_in_catalog_url() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"name": "catalog"}, request=request)

    transport = httpx.MockTransport(handler)
    http = ExternalHttpClient(
        FeedHttpConfig(base_url="https://downloads.example.test", max_retries=1),
        client=httpx.Client(transport=transport),
    )
    client = OwaspClient(
        OwaspSettings(catalog_url="https://downloads.example.test/catalog.json?version=2026-05"),
        http=http,
    )
    try:
        assert client.fetch_catalog_document() == {"name": "catalog"}
    finally:
        client.close()
    assert seen == ["https://downloads.example.test/catalog.json?version=2026-05"]
