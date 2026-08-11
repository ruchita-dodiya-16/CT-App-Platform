from __future__ import annotations

import json
from typing import Any, Optional

from .._common import (
    ExternalHttpClient,
    FeedHttpConfig,
    FeedObservabilityHooks,
    ensure_dict,
    split_absolute_https_url,
)
from .config import NistCisSettings


def _split_url(url: str) -> tuple[str, str]:
    return split_absolute_https_url(url, context="NIST/CIS reference URL")


class NistCisClient:
    FEED_ID = "nist_cis"

    def __init__(
        self,
        settings: Optional[NistCisSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
    ) -> None:
        self._settings = settings or NistCisSettings()
        nist_origin, self._nist_path = _split_url(self._settings.nist_catalog_url)
        self._nist_http = ExternalHttpClient(
            FeedHttpConfig(
                base_url=nist_origin,
                timeout_seconds=self._settings.timeout_seconds,
                max_retries=self._settings.max_retries,
            ),
            hooks=hooks,
            feed_id=self.FEED_ID,
        )
        self._cis_http: ExternalHttpClient | None = None
        self._cis_path: str | None = None
        if self._settings.cis_reference_url:
            cis_origin, self._cis_path = _split_url(self._settings.cis_reference_url)
            if cis_origin == nist_origin:
                self._cis_http = self._nist_http
            else:
                self._cis_http = ExternalHttpClient(
                    FeedHttpConfig(
                        base_url=cis_origin,
                        timeout_seconds=self._settings.timeout_seconds,
                        max_retries=self._settings.max_retries,
                    ),
                    hooks=hooks,
                    feed_id=self.FEED_ID,
                )

    @property
    def has_cis_reference(self) -> bool:
        return bool(self._settings.cis_reference_url)

    def close(self) -> None:
        self._nist_http.close()
        if self._cis_http is not None and self._cis_http is not self._nist_http:
            self._cis_http.close()

    def fetch_nist_catalog(self) -> dict[str, Any]:
        return ensure_dict(
            self._nist_http.get_json(self._nist_path),
            context="nist_cis.nist",
        )

    def fetch_cis_reference(self) -> dict[str, Any] | str:
        if not self._cis_path or self._cis_http is None:
            raise ValueError("cis_reference_url is not configured")
        text = self._cis_http.get_text(self._cis_path)
        try:
            return ensure_dict(json.loads(text), context="nist_cis.cis")
        except json.JSONDecodeError:
            return text
