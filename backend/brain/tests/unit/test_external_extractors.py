from __future__ import annotations

from extractors.external._common import PageResult
from extractors.external.cisa_kev.extractor import CisaKevPollingExtractor
from extractors.external.epss.extractor import EpssPollingExtractor
from extractors.external.ghsa.extractor import GhsaPollingExtractor
from extractors.external.mitre_atlas.extractor import MitreAtlasPollingExtractor
from extractors.external.mitre_attack.extractor import MitreAttackPollingExtractor
from extractors.external.mitre_capec.extractor import MitreCapecPollingExtractor
from extractors.external.mitre_cwe.extractor import MitreCwePollingExtractor
from extractors.external.mitre_d3fend.extractor import MitreD3fendPollingExtractor
from extractors.external.nist_cis.extractor import NistCisPollingExtractor
from extractors.external.nvd.extractor import NvdPollingExtractor
from extractors.external.osv.config import OsvSettings
from extractors.external.osv.extractor import OsvPollingExtractor
from extractors.external.owasp.extractor import OwaspPollingExtractor


class _Closable:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class StubNvdClient(_Closable):
    def fetch_cve_page(self, *, start_index: int) -> PageResult[dict[str, object]]:
        assert start_index == 3
        return PageResult(items=({"cve": {"id": "CVE-2026-0001"}},), next_cursor="4")


class StubGhsaClient(_Closable):
    def fetch_advisories_page(self, *, after: str | None) -> PageResult[dict[str, object]]:
        assert after == "cursor-1"
        return PageResult(items=({"ghsa_id": "GHSA-0001"},), next_cursor="cursor-2")


class StubOsvClient(_Closable):
    def query(self, body: dict[str, object]) -> dict[str, object]:
        assert body == {"package": {"name": "django", "ecosystem": "PyPI"}}
        return {"vulns": [{"id": "GHSA-osv-1"}]}

    def normalize_query_vulns(self, query_response: dict[str, object]) -> list[dict[str, object]]:
        return list(query_response["vulns"])  # type: ignore[arg-type]

    def get_vuln(self, vuln_id: str) -> dict[str, object]:
        return {"id": vuln_id, "summary": "details"}


class StubEpssClient(_Closable):
    def fetch_scores_page(
        self, *, offset: int, cve: str | None = None, score_date: str | None = None
    ) -> PageResult[dict[str, object]]:
        assert offset == 2
        return PageResult(items=({"cve": "CVE-2026-0002", "epss": "0.8"},), next_cursor="3")


class StubCisaClient(_Closable):
    def fetch_catalog(self) -> dict[str, object]:
        return {
            "title": "kev",
            "dateReleased": "2026-05-12",
            "vulnerabilities": [{"cveID": "CVE-2026-0003"}],
        }

    def iter_vulnerabilities(self, catalog: dict[str, object]) -> list[dict[str, object]]:
        return list(catalog["vulnerabilities"])  # type: ignore[arg-type]


class StubAttackClient(_Closable):
    def fetch_bundle(self) -> dict[str, object]:
        return {"id": "bundle-1"}

    def iter_exported_objects(self, bundle: dict[str, object]) -> list[dict[str, object]]:
        return [{"id": "attack-pattern--1", "type": "attack-pattern"}]


class StubCapecClient(_Closable):
    def fetch_bundle(self) -> dict[str, object]:
        return {"id": "capec-bundle"}

    def iter_exported_objects(self, bundle: dict[str, object]) -> list[dict[str, object]]:
        return [{"id": "capec-1", "type": "attack-pattern"}]


class StubCweClient(_Closable):
    def fetch_zip_bytes(self) -> bytes:
        return b"<zip>"

    def load_weakness_dicts(self, zip_bytes: bytes) -> list[dict[str, object]]:
        assert zip_bytes == b"<zip>"
        return [{"id": "CWE-79"}]


class StubAtlasClient(_Closable):
    def fetch_atlas_yaml(self) -> str:
        return "techniques: []"


class StubD3fendClient(_Closable):
    def fetch_ontology_bytes(self) -> tuple[bytes, str]:
        return b"{}", "application/ld+json"


class StubNistCisClient(_Closable):
    has_cis_reference = True

    def fetch_nist_catalog(self) -> dict[str, object]:
        return {"catalog": {"id": "nist-1"}}

    def fetch_cis_reference(self) -> dict[str, object] | str:
        return {"benchmark": "cis-1"}


class StubOwaspClient(_Closable):
    def fetch_catalog_document(self) -> dict[str, object]:
        return {"document": "owasp"}


def test_nvd_polling_extractor_uses_checkpoint() -> None:
    client = StubNvdClient()
    extractor = NvdPollingExtractor(client=client)
    batch = extractor.poll_raw({"start_index": "3"})
    extractor.close()
    assert batch.records[0].record_id == "CVE-2026-0001"
    assert batch.next_checkpoint == {"start_index": "4"}
    assert client.closed is True


def test_ghsa_polling_extractor_wraps_advisory() -> None:
    extractor = GhsaPollingExtractor(client=StubGhsaClient())
    batch = extractor.poll_raw({"after": "cursor-1"})
    assert batch.records[0].body == {"advisory": {"ghsa_id": "GHSA-0001"}}
    assert batch.next_checkpoint == {"after": "cursor-2"}


def test_osv_polling_extractor_rotates_queries() -> None:
    settings = OsvSettings(package_queries=[{"package": {"name": "django", "ecosystem": "PyPI"}}])
    extractor = OsvPollingExtractor(settings=settings, client=StubOsvClient())
    batch = extractor.poll_raw({"query_index": "0"})
    assert batch.records[0].record_id == "GHSA-osv-1"
    assert batch.records[0].body["query"] == {"package": {"name": "django", "ecosystem": "PyPI"}}
    assert batch.next_checkpoint == {"query_index": "0"}


def test_epss_polling_extractor_advances_offset() -> None:
    extractor = EpssPollingExtractor(client=StubEpssClient())
    batch = extractor.poll_raw({"offset": "2"})
    assert batch.records[0].record_id == "CVE-2026-0002"
    assert batch.next_checkpoint == {"offset": "3"}


def test_cisa_kev_polling_extractor_emits_rows() -> None:
    extractor = CisaKevPollingExtractor(client=StubCisaClient())
    batch = extractor.poll_raw(None)
    assert batch.records[0].record_id == "CVE-2026-0003"
    assert batch.next_checkpoint == {"last_released": "2026-05-12"}


def test_mitre_attack_polling_extractor_emits_bundle_objects() -> None:
    extractor = MitreAttackPollingExtractor(client=StubAttackClient())
    batch = extractor.poll_raw(None)
    assert batch.records[0].body == {
        "stix_object": {"id": "attack-pattern--1", "type": "attack-pattern"},
        "bundle_id": "bundle-1",
    }
    assert batch.next_checkpoint == {"bundle_id": "bundle-1"}


def test_mitre_capec_polling_extractor_emits_bundle_objects() -> None:
    extractor = MitreCapecPollingExtractor(client=StubCapecClient())
    batch = extractor.poll_raw(None)
    assert batch.records[0].record_id == "capec-1"
    assert batch.next_checkpoint == {"bundle_id": "capec-bundle"}


def test_mitre_cwe_polling_extractor_emits_weakness_rows() -> None:
    extractor = MitreCwePollingExtractor(client=StubCweClient())
    batch = extractor.poll_raw(None)
    assert batch.records[0].body == {"weakness": {"id": "CWE-79"}}
    assert batch.next_checkpoint == {"zip_bytes": "5"}


def test_mitre_atlas_polling_extractor_wraps_yaml_document() -> None:
    extractor = MitreAtlasPollingExtractor(client=StubAtlasClient())
    batch = extractor.poll_raw(None)
    assert batch.records[0].content_type == "text/yaml"
    assert batch.next_checkpoint == {"bytes": "14"}


def test_mitre_d3fend_polling_extractor_base64_encodes_payload() -> None:
    extractor = MitreD3fendPollingExtractor(
        settings=None,
        client=StubD3fendClient(),
    )
    batch = extractor.poll_raw(None)
    assert batch.records[0].body == {
        "content_base64": "e30=",
        "upstream_content_type": "application/ld+json",
    }
    assert batch.next_checkpoint == {"bytes": "2", "content_type": "application/ld+json"}


def test_nist_cis_polling_extractor_emits_both_sources() -> None:
    extractor = NistCisPollingExtractor(client=StubNistCisClient())
    batch = extractor.poll_raw(None)
    assert len(batch.records) == 2
    assert batch.records[0].record_id == "nist_oscal_catalog"
    assert batch.records[1].record_id == "cis_reference_manifest"


def test_owasp_polling_extractor_wraps_document() -> None:
    extractor = OwaspPollingExtractor(client=StubOwaspClient())
    batch = extractor.poll_raw(None)
    assert batch.records[0].body == {"document": {"document": "owasp"}}
    assert batch.next_checkpoint == {}
