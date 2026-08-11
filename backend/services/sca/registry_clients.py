from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import quote

import httpx

from services.sca.errors import SCARegistrySourceError

_CACHE_TTL_SECONDS = int(os.getenv("SCA_CACHE_TTL_SECONDS", "86400"))


@dataclass(frozen=True)
class PackageRegistryMetadata:
    exists: bool
    latest_version: str | None
    versions: list[str]
    release_dates: dict[str, datetime]
    yanked_versions: set[str]
    deprecated: bool
    deprecated_reason: str | None
    replacement_name: str | None
    maintainer_count: int | None
    repository_url: str | None
    homepage_url: str | None
    license: str | None
    source: Literal["npm_registry", "pypi_registry"]
    from_cache: bool
    created_at: datetime | None = None


def _timeout_s() -> float:
    return int(os.getenv("SCA_REGISTRY_TIMEOUT_MS", "2000")) / 1000


def _metadata_to_json(metadata: PackageRegistryMetadata) -> str:
    payload = asdict(metadata)
    payload["release_dates"] = {k: v.isoformat() for k, v in metadata.release_dates.items()}
    payload["created_at"] = metadata.created_at.isoformat() if metadata.created_at else None
    payload["yanked_versions"] = sorted(metadata.yanked_versions)
    return json.dumps(payload, sort_keys=True)


def _metadata_from_json(raw: str, source: Literal["npm_registry", "pypi_registry"]) -> PackageRegistryMetadata:
    payload = json.loads(raw)
    return PackageRegistryMetadata(
        exists=bool(payload.get("exists")),
        latest_version=payload.get("latest_version"),
        versions=list(payload.get("versions") or []),
        release_dates={str(k): datetime.fromisoformat(str(v)) for k, v in (payload.get("release_dates") or {}).items()},
        created_at=_parse_datetime(payload.get("created_at")),
        yanked_versions=set(payload.get("yanked_versions") or []),
        deprecated=bool(payload.get("deprecated")),
        deprecated_reason=payload.get("deprecated_reason"),
        replacement_name=payload.get("replacement_name"),
        maintainer_count=payload.get("maintainer_count"),
        repository_url=payload.get("repository_url"),
        homepage_url=payload.get("homepage_url"),
        license=payload.get("license"),
        source=source,
        from_cache=True,
    )


def _encoded_package_path_segment(name: str) -> str:
    """Percent-encode the package name for a single URL path segment (npm / PyPI)."""
    return quote(name, safe="")


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class NpmRegistryClient:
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

    def get_package_metadata(self, name: str) -> PackageRegistryMetadata | None:
        cache_key = f"sca:registry:npm:{name}"
        cached = self.redis_client.get(cache_key) if self.redis_client is not None else None
        if cached is not None:
            return _metadata_from_json(cached, "npm_registry")
        close_client = self.http_session is None
        client = self.http_session or httpx.Client(timeout=self.timeout_s)
        try:
            response = client.get(f"https://registry.npmjs.org/{_encoded_package_path_segment(name)}")
            if response.status_code == 404:
                return None
            response.raise_for_status()
            payload = response.json()
            versions_payload = payload.get("versions") or {}
            versions = sorted(versions_payload.keys())
            latest = (payload.get("dist-tags") or {}).get("latest")
            release_dates = {
                version: parsed
                for version, published in (payload.get("time") or {}).items()
                if version in versions and (parsed := _parse_datetime(str(published)))
            }
            created_at = _parse_datetime((payload.get("time") or {}).get("created"))
            latest_payload = versions_payload.get(latest or "", {}) if latest else {}
            deprecated_reason = latest_payload.get("deprecated") or None
            metadata = PackageRegistryMetadata(
                exists=True,
                latest_version=latest,
                versions=versions,
                release_dates=release_dates,
                created_at=created_at.astimezone(timezone.utc) if created_at else None,
                yanked_versions=set(),
                deprecated=bool(deprecated_reason),
                deprecated_reason=deprecated_reason,
                replacement_name=None,
                maintainer_count=len(payload.get("maintainers") or [])
                if payload.get("maintainers") is not None
                else None,
                repository_url=(payload.get("repository") or {}).get("url")
                if isinstance(payload.get("repository"), dict)
                else payload.get("repository"),
                homepage_url=payload.get("homepage"),
                license=payload.get("license") or latest_payload.get("license"),
                source="npm_registry",
                from_cache=False,
            )
            if self.redis_client is not None:
                self.redis_client.set(cache_key, _metadata_to_json(metadata), ex=_CACHE_TTL_SECONDS)
            return metadata
        except Exception as exc:
            raise SCARegistrySourceError(exc.__class__.__name__) from exc
        finally:
            if close_client:
                client.close()


class PyPIRegistryClient:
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

    def get_package_metadata(self, name: str) -> PackageRegistryMetadata | None:
        cache_key = f"sca:registry:pypi:{name}"
        cached = self.redis_client.get(cache_key) if self.redis_client is not None else None
        if cached is not None:
            return _metadata_from_json(cached, "pypi_registry")
        close_client = self.http_session is None
        client = self.http_session or httpx.Client(timeout=self.timeout_s)
        try:
            response = client.get(f"https://pypi.org/pypi/{_encoded_package_path_segment(name)}/json")
            if response.status_code == 404:
                return None
            response.raise_for_status()
            payload = response.json()
            info = payload.get("info") or {}
            releases = payload.get("releases") or {}
            versions = sorted(releases.keys())
            release_dates: dict[str, datetime] = {}
            yanked_versions: set[str] = set()
            for version, files in releases.items():
                uploaded_at: list[datetime] = []
                for file_payload in files or []:
                    if file_payload.get("yanked"):
                        yanked_versions.add(version)
                    parsed = _parse_datetime(file_payload.get("upload_time_iso_8601"))
                    if parsed is not None:
                        uploaded_at.append(parsed.astimezone(timezone.utc))
                if uploaded_at:
                    release_dates[version] = min(uploaded_at)
            metadata = PackageRegistryMetadata(
                exists=True,
                latest_version=info.get("version"),
                versions=versions,
                release_dates=release_dates,
                created_at=min(release_dates.values()) if release_dates else None,
                yanked_versions=yanked_versions,
                deprecated=False,
                deprecated_reason=None,
                replacement_name=None,
                maintainer_count=None,
                repository_url=(info.get("project_urls") or {}).get("Repository"),
                homepage_url=info.get("home_page"),
                license=info.get("license"),
                source="pypi_registry",
                from_cache=False,
            )
            if self.redis_client is not None:
                self.redis_client.set(cache_key, _metadata_to_json(metadata), ex=_CACHE_TTL_SECONDS)
            return metadata
        except Exception as exc:
            raise SCARegistrySourceError(exc.__class__.__name__) from exc
        finally:
            if close_client:
                client.close()
