from __future__ import annotations

import io
import zipfile
from typing import Any, Optional

from defusedxml.ElementTree import fromstring

from .._common import ExternalHttpClient, FeedHttpConfig, FeedObservabilityHooks, split_absolute_https_url
from .config import MitreCweSettings


class MitreCweClient:
    FEED_ID = "mitre_cwe"

    def __init__(
        self,
        settings: Optional[MitreCweSettings] = None,
        *,
        hooks: Optional[FeedObservabilityHooks] = None,
        http: ExternalHttpClient | None = None,
    ) -> None:
        self._settings = settings or MitreCweSettings()
        origin, self._path = split_absolute_https_url(
            self._settings.cwec_zip_url,
            context="BRAIN_MITRE_CWE_CWEC_ZIP_URL",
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

    def fetch_zip_bytes(self) -> bytes:
        return self._http.get_bytes(self._path)

    def load_weakness_dicts(self, zip_bytes: bytes) -> list[dict[str, Any]]:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
            if not names:
                raise ValueError("CWE zip does not contain an XML entry")
            raw = zf.read(names[0])
        root = fromstring(raw)
        weaknesses: list[dict[str, Any]] = []
        for el in root.iter():
            if not el.tag.endswith("Weakness"):
                continue
            wid = el.get("ID")
            name = el.get("Name")
            abstraction = el.get("Abstraction")
            structure = el.get("Structure")
            status = el.get("Status")
            weaknesses.append(
                {
                    "id": f"CWE-{wid}" if wid and not str(wid).upper().startswith("CWE") else str(wid),
                    "cwe_id": wid,
                    "name": name,
                    "abstraction": abstraction,
                    "structure": structure,
                    "status": status,
                }
            )
        return weaknesses
