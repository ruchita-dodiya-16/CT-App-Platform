from __future__ import annotations

from typing import Optional

from .._common import ExternalHttpClient, FeedHttpConfig, FeedObservabilityHooks, split_absolute_https_url
from .config import MitreAtlasSettings


class MitreAtlasClient:
    FEED_ID = "mitre_atlas"

    def __init__(
        self,
        settings: Optional[MitreAtlasSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or MitreAtlasSettings()
        origin, self._path = split_absolute_https_url(
            self._settings.atlas_yaml_url,
            context="BRAIN_MITRE_ATLAS_ATLAS_YAML_URL",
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

    def fetch_atlas_yaml(self) -> str:
        return self._http.get_text(self._path)
