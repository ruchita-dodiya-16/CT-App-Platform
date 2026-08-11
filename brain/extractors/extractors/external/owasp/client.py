from __future__ import annotations

from typing import Any, Optional

from .._common import (
    ExternalHttpClient,
    FeedHttpConfig,
    FeedObservabilityHooks,
    ensure_dict,
    split_absolute_https_url,
)
from .config import OwaspSettings


class OwaspClient:
    FEED_ID = "owasp"

    def __init__(
        self,
        settings: Optional[OwaspSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or OwaspSettings()
        origin, self._path = split_absolute_https_url(
            self._settings.catalog_url,
            context="BRAIN_OWASP_CATALOG_URL",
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

    def fetch_catalog_document(self) -> dict[str, Any]:
        return ensure_dict(
            self._http.get_json(self._path),
            context="owasp.catalog",
        )
