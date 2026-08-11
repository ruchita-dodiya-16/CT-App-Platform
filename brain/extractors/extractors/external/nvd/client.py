from __future__ import annotations

from typing import Any, Optional

from .._common import (
    ExternalHttpClient,
    ExternalInvalidResponseError,
    FeedHttpConfig,
    FeedObservabilityHooks,
    PageResult,
    ensure_dict,
    ensure_list,
    normalize_https_base_url,
)
from .config import NvdSettings


class NvdClient:
    """Typed wrapper around the NVD CVE JSON 2.0 feed."""

    FEED_ID = "nvd"

    def __init__(
        self,
        settings: Optional[NvdSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or NvdSettings()
        headers: dict[str, str] = {}
        if self._settings.api_key:
            headers["apiKey"] = self._settings.api_key
        self._http = http or ExternalHttpClient(
            FeedHttpConfig(
                base_url=normalize_https_base_url(
                    self._settings.base_url,
                    context="BRAIN_NVD_BASE_URL",
                ),
                timeout_seconds=self._settings.timeout_seconds,
                default_headers=headers,
                max_retries=self._settings.max_retries,
            ),
            hooks=hooks,
            feed_id=self.FEED_ID,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_cve_page(self, *, start_index: int) -> PageResult[dict[str, Any]]:
        params: dict[str, Any] = {
            "startIndex": start_index,
            "resultsPerPage": self._settings.results_per_page,
        }
        payload = ensure_dict(
            self._http.get_json("rest/json/cves/2.0", params=params),
            context="nvd.root",
        )
        vulns = ensure_list(payload.get("vulnerabilities"), context="nvd.vulnerabilities")
        total = int(payload.get("totalResults", 0))
        page_size = int(payload.get("resultsPerPage", len(vulns)))
        start = int(payload.get("startIndex", start_index))
        next_start = start + page_size if start + page_size < total else None
        rows: list[dict[str, Any]] = []
        for item in vulns:
            row = ensure_dict(item, context="nvd.vulnerabilities[]")
            cve = row.get("cve")
            if not isinstance(cve, dict):
                raise ExternalInvalidResponseError("nvd: expected cve object on vulnerability")
            cve_id = cve.get("id")
            if not isinstance(cve_id, str):
                raise ExternalInvalidResponseError("nvd: missing CVE string id")
            rows.append({"cve": cve, "nvd_meta": {k: v for k, v in row.items() if k != "cve"}})
        return PageResult(
            items=tuple(rows),
            next_cursor=str(next_start) if next_start is not None else None,
        )
