from __future__ import annotations

from typing import Any, Optional

from .._common import (
    ExternalHttpClient,
    ExternalInvalidResponseError,
    FeedHttpConfig,
    FeedObservabilityHooks,
    ensure_dict,
    ensure_list,
    split_absolute_https_url,
)
from .config import CisaKevSettings


class CisaKevClient:
    FEED_ID = "cisa_kev"

    def __init__(
        self,
        settings: Optional[CisaKevSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or CisaKevSettings()
        origin, self._json_path = split_absolute_https_url(
            self._settings.catalog_url,
            context="BRAIN_CISA_KEV_CATALOG_URL",
        )
        self._http = http or ExternalHttpClient(
            FeedHttpConfig(
                base_url=origin,
                timeout_seconds=self._settings.timeout_seconds,
                max_retries=self._settings.max_retries,
            ),
            hooks=hooks,
            feed_id=self.FEED_ID,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_catalog(self) -> dict[str, Any]:
        return ensure_dict(
            self._http.get_json(self._json_path),
            context="cisa_kev.root",
        )

    def iter_vulnerabilities(self, catalog: dict[str, Any]) -> list[dict[str, Any]]:
        vulns = catalog.get("vulnerabilities")
        if vulns is None:
            return []
        out: list[dict[str, Any]] = []
        for row in ensure_list(vulns, context="cisa_kev.vulnerabilities"):
            if not isinstance(row, dict):
                raise ExternalInvalidResponseError("cisa_kev: row must be object")
            out.append(row)
        return out
