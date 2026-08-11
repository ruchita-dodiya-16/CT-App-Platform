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
from .config import MitreAttackSettings


class MitreAttackClient:
    FEED_ID = "mitre_attack"

    def __init__(
        self,
        settings: Optional[MitreAttackSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or MitreAttackSettings()
        origin, self._path = split_absolute_https_url(
            self._settings.bundle_url,
            context="BRAIN_MITRE_ATTACK_BUNDLE_URL",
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
        self._exported = frozenset(self._settings.exported_stix_types)

    def close(self) -> None:
        self._http.close()

    def fetch_bundle(self) -> dict[str, Any]:
        return ensure_dict(self._http.get_json(self._path), context="mitre_attack.bundle")

    def iter_exported_objects(self, bundle: dict[str, Any]) -> list[dict[str, Any]]:
        objs = bundle.get("objects")
        if objs is None:
            return []
        out: list[dict[str, Any]] = []
        for obj in ensure_list(objs, context="mitre_attack.objects"):
            if not isinstance(obj, dict):
                raise ExternalInvalidResponseError("mitre_attack: object must be object")
            typ = obj.get("type")
            if typ in self._exported:
                out.append(obj)
        return out
