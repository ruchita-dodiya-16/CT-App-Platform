from __future__ import annotations

from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit, urlparse

from .._common import (
    ExternalHttpClient,
    ExternalConfigurationError,
    ExternalInvalidResponseError,
    FeedHttpConfig,
    FeedObservabilityHooks,
    PageResult,
    ensure_list,
    normalize_https_base_url,
    parse_github_link_next_url,
    parse_json_response,
)
from .config import GhsaSettings


class GhsaClient:
    FEED_ID = "ghsa"

    def __init__(
        self,
        settings: Optional[GhsaSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or GhsaSettings()
        headers: dict[str, str] = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._settings.github_token:
            headers["Authorization"] = f"Bearer {self._settings.github_token}"
        base_url = normalize_https_base_url(
            self._settings.base_url,
            context="BRAIN_GHSA_BASE_URL",
        )
        if self._settings.github_token and urlsplit(base_url).hostname != "api.github.com":
            raise ExternalConfigurationError(
                "BRAIN_GHSA_BASE_URL must remain on api.github.com when github_token is configured."
            )
        self._http = http or ExternalHttpClient(
            FeedHttpConfig(
                base_url=base_url,
                timeout_seconds=self._settings.timeout_seconds,
                default_headers=headers,
                max_retries=self._settings.max_retries,
            ),
            hooks=hooks,
            feed_id=self.FEED_ID,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_advisories_page(self, *, after: str | None) -> PageResult[dict[str, Any]]:
        params: dict[str, Any] = {"per_page": self._settings.per_page}
        if after:
            params["after"] = after
        resp = self._http.request("GET", "advisories", params=params, expect_json=True)
        resp.raise_for_status()
        body = parse_json_response(resp)
        items = ensure_list(body, context="ghsa.advisories")
        rows: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                raise ExternalInvalidResponseError("ghsa: advisory entry must be object")
            rows.append(item)
        next_url = parse_github_link_next_url(resp.headers.get("link"))
        next_after: str | None = None
        if next_url:
            parsed = urlparse(next_url)
            q = parse_qs(parsed.query)
            vals = q.get("after")
            if vals and vals[0]:
                next_after = vals[0]
        return PageResult(items=tuple(rows), next_cursor=next_after)
