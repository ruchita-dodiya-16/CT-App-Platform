from __future__ import annotations

from typing import Optional

from .._common import (
    ExternalConfigurationError,
    ExternalHttpClient,
    FeedHttpConfig,
    FeedObservabilityHooks,
    split_absolute_https_url,
)
from .config import MitreD3fendSettings


class MitreD3fendClient:
    FEED_ID = "mitre_d3fend"

    def __init__(
        self,
        settings: Optional[MitreD3fendSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or MitreD3fendSettings()
        if not (self._settings.artifact_url or "").strip():
            raise ExternalConfigurationError(
                "BRAIN_MITRE_D3FEND_ARTIFACT_URL must be set to a pinned ontology download URL."
            )
        origin, self._path = split_absolute_https_url(
            self._settings.artifact_url,
            context="BRAIN_MITRE_D3FEND_ARTIFACT_URL",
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

    def fetch_ontology_bytes(self) -> tuple[bytes, str]:
        resp = self._http.request("GET", self._path, expect_json=False)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "application/octet-stream").split(";")[0].strip()
        return resp.content, ctype
