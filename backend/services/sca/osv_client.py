from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Literal

import httpx

from services.sca.errors import SCAOSVSourceError

_CACHE_TTL_SECONDS = int(os.getenv("SCA_CACHE_TTL_SECONDS", "86400"))
_CVE_PATTERN = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
_MAX_ALIASES = 32


@dataclass(frozen=True)
class OSVAdvisory:
    id: str
    severity: Literal["low", "medium", "high", "critical", "unknown"]
    summary: str
    fixed_versions: list[str]
    affected_ranges: list[str]
    url: str
    is_malicious: bool
    reason_code: Literal["known_vulnerability", "malicious_package", "yanked_or_withdrawn"]
    aliases: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class OSVAdvisorySet:
    advisories: list[OSVAdvisory]
    from_cache: bool


def _timeout_s() -> float:
    return int(os.getenv("SCA_OSV_TIMEOUT_MS", "2000")) / 1000


def _ecosystem_name(ecosystem: Literal["npm", "pypi"]) -> str:
    return "npm" if ecosystem == "npm" else "PyPI"


def _severity(payload: dict) -> Literal["low", "medium", "high", "critical", "unknown"]:
    database_specific = payload.get("database_specific") or {}
    value = str(database_specific.get("severity") or "").lower()
    if value in {"low", "medium", "high", "critical"}:
        return value  # type: ignore[return-value]
    severities = payload.get("severity") or []
    if severities:
        score = str(severities[0].get("score") or "").lower()
        if "critical" in score:
            return "critical"
        if "high" in score:
            return "high"
        if "medium" in score:
            return "medium"
        if "low" in score:
            return "low"
    return "unknown"


def _fixed_versions(payload: dict) -> list[str]:
    fixed: list[str] = []
    for affected in payload.get("affected") or []:
        for range_payload in affected.get("ranges") or []:
            for event in range_payload.get("events") or []:
                if event.get("fixed"):
                    fixed.append(str(event["fixed"]))
    return list(dict.fromkeys(fixed))


def _affected_ranges(payload: dict) -> list[str]:
    ranges: list[str] = []
    for affected in payload.get("affected") or []:
        for range_payload in affected.get("ranges") or []:
            range_type = range_payload.get("type") or ""
            events = ",".join(f"{k}:{v}" for event in range_payload.get("events") or [] for k, v in event.items())
            if range_type or events:
                ranges.append(f"{range_type}:{events}")
    return ranges


def _advisory_from_payload(payload: dict) -> OSVAdvisory:
    advisory_id = str(payload.get("id") or "")
    raw_aliases = [str(item) for item in payload.get("aliases") or []]
    lower_aliases = [alias.lower() for alias in raw_aliases]
    summary = str(payload.get("summary") or "")
    is_malicious = advisory_id.lower().startswith("mal-") or any(
        alias.startswith("mal-") for alias in lower_aliases
    )
    reason_code: Literal["known_vulnerability", "malicious_package", "yanked_or_withdrawn"] = (
        "malicious_package" if is_malicious else "known_vulnerability"
    )
    aliases_in_order: list[str] = []
    seen: set[str] = set()
    if _CVE_PATTERN.fullmatch(advisory_id or ""):
        upper = advisory_id.upper()
        if upper not in seen:
            seen.add(upper)
            aliases_in_order.append(upper)
    for alias in raw_aliases:
        upper = alias.upper() if _CVE_PATTERN.fullmatch(alias) else alias
        if upper in seen:
            continue
        seen.add(upper)
        aliases_in_order.append(upper)
        if len(aliases_in_order) >= _MAX_ALIASES:
            break
    return OSVAdvisory(
        id=advisory_id,
        severity=_severity(payload),
        summary=summary[:512],
        fixed_versions=_fixed_versions(payload),
        affected_ranges=_affected_ranges(payload),
        url=f"https://osv.dev/vulnerability/{advisory_id}" if advisory_id else "",
        is_malicious=is_malicious,
        reason_code=reason_code,
        aliases=aliases_in_order,
    )


class OSVClient:
    def __init__(
        self,
        *,
        redis_client: "redis.Redis | None" = None,
        timeout_s: float = 2.0,
        http_session: httpx.Client | None = None,
    ) -> None:
        self.redis_client = redis_client
        self.timeout_s = timeout_s or _timeout_s()
        self.http_session = http_session

    def query(
        self,
        *,
        ecosystem: Literal["npm", "pypi"],
        name: str,
        version: str | None,
    ) -> OSVAdvisorySet:
        cache_key = f"sca:osv:{ecosystem}:{name}:{version or ''}"
        cached = self.redis_client.get(cache_key) if self.redis_client is not None else None
        if cached is not None:
            payload = json.loads(cached)
            return OSVAdvisorySet(
                advisories=[OSVAdvisory(**entry) for entry in payload.get("advisories", [])],
                from_cache=True,
            )
        close_client = self.http_session is None
        client = self.http_session or httpx.Client(timeout=self.timeout_s)
        try:
            request_payload: dict[str, object] = {"package": {"name": name, "ecosystem": _ecosystem_name(ecosystem)}}
            if version:
                request_payload["version"] = version
            response = client.post("https://api.osv.dev/v1/query", json=request_payload)
            response.raise_for_status()
            advisories = [_advisory_from_payload(item) for item in response.json().get("vulns", []) or []]
            result = OSVAdvisorySet(advisories=advisories, from_cache=False)
            if self.redis_client is not None:
                self.redis_client.set(
                    cache_key,
                    json.dumps({"advisories": [asdict(item) for item in advisories]}, sort_keys=True),
                    ex=_CACHE_TTL_SECONDS,
                )
            return result
        except Exception as exc:
            raise SCAOSVSourceError(exc.__class__.__name__) from exc
        finally:
            if close_client:
                client.close()
