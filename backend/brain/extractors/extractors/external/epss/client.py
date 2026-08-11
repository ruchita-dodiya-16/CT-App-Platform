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
from .config import EpssSettings


class EpssClient:
    FEED_ID = "epss"

    def __init__(
        self,
        settings: Optional[EpssSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or EpssSettings()
        params: dict[str, str] = {}
        if self._settings.api_key:
            params["api_key"] = self._settings.api_key
        self._http = http or ExternalHttpClient(
            FeedHttpConfig(
                base_url=normalize_https_base_url(
                    self._settings.base_url,
                    context="BRAIN_EPSS_BASE_URL",
                ),
                timeout_seconds=self._settings.timeout_seconds,
                default_query_params=params,
                max_retries=self._settings.max_retries,
            ),
            hooks=hooks,
            feed_id=self.FEED_ID,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_scores_page(
        self,
        *,
        offset: int,
        cve: str | None = None,
        score_date: str | None = None,
    ) -> PageResult[dict[str, Any]]:
        params: dict[str, Any] = {"offset": offset, "limit": self._settings.page_limit}
        if cve:
            params["cve"] = cve
        if score_date:
            params["date"] = score_date
        payload = ensure_dict(self._http.get_json("epss", params=params), context="epss.root")
        rows_raw = payload.get("data")
        data = ensure_list(rows_raw, context="epss.data") if rows_raw is not None else []
        rows: list[dict[str, Any]] = []
        for row in data:
            if not isinstance(row, dict):
                raise ExternalInvalidResponseError("epss: row must be object")
            rows.append(row)
        total_raw = payload.get("total")
        if total_raw is None:
            total = offset + len(rows)
        else:
            total = int(total_raw)
        next_offset = offset + len(rows) if offset + len(rows) < total else None
        return PageResult(items=tuple(rows), next_cursor=str(next_offset) if next_offset is not None else None)
