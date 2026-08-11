from __future__ import annotations

from typing import Any, Mapping, Optional

from .._common import (
    ExternalHttpClient,
    ExternalInvalidResponseError,
    FeedHttpConfig,
    FeedObservabilityHooks,
    encode_url_path_segment,
    ensure_dict,
    ensure_list,
    normalize_https_base_url,
)
from .config import OsvSettings


class OsvClient:
    FEED_ID = "osv"

    def __init__(
        self,
        settings: Optional[OsvSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or OsvSettings()
        self._http = http or ExternalHttpClient(
            FeedHttpConfig(
                base_url=normalize_https_base_url(
                    self._settings.base_url,
                    context="BRAIN_OSV_BASE_URL",
                ),
                timeout_seconds=self._settings.timeout_seconds,
                max_retries=self._settings.max_retries,
            ),
            hooks=hooks,
            feed_id=self.FEED_ID,
        )

    def close(self) -> None:
        self._http.close()

    def query(self, body: dict[str, Any]) -> dict[str, Any]:
        return ensure_dict(
            self._http.post_json("v1/query", json_body=body),
            context="osv.query",
        )

    def get_vuln(self, vuln_id: str) -> dict[str, Any]:
        safe = encode_url_path_segment(vuln_id, context="vuln_id")
        return ensure_dict(self._http.get_json(f"v1/vulns/{safe}"), context="osv.vuln")

    def query_batch(self, queries: list[dict[str, Any]]) -> dict[str, Any]:
        body = {"queries": queries}
        return ensure_dict(
            self._http.post_json("v1/querybatch", json_body=body),
            context="osv.querybatch",
        )

    def normalize_query_vulns(self, query_response: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Return stub objects from a ``/v1/query`` response (typically ``{\"id\": ...}``)."""
        root = ensure_dict(dict(query_response), context="osv.query")
        vulns = root.get("vulns")
        if vulns is None:
            return []
        out: list[dict[str, Any]] = []
        for stub in ensure_list(vulns, context="osv.query.vulns"):
            if not isinstance(stub, dict):
                raise ExternalInvalidResponseError("osv: vuln stub must be object")
            out.append(stub)
        return out
