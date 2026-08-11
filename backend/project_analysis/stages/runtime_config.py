"""
Stage-1 runtime-configuration cache.

Cache key = sha256(lockfile_hash + file_tree_hash) from the codebase manifest.
TTL = 7 days. Cache-busted by manifest schema version bump.

Stores the RuntimeSummary text from a previous run so repeat analyses of the
same commit don't re-run the LLM stage.  The cache is a simple JSON file store
under the project's analysis workspace.

Usage::

    from project_analysis.stages.runtime_config import RuntimeConfigCache

    cache = RuntimeConfigCache(project_id=37, org_id=1)
    hit = cache.get(manifest)
    if hit:
        return hit
    # ... run LLM stage ...
    cache.put(manifest, result_text)
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS: float = float(os.environ.get("RUNTIME_CONFIG_CACHE_TTL_SECONDS", 7 * 24 * 3600))

# Bump this if the manifest schema changes; all existing cache entries become stale.
_MANIFEST_SCHEMA_VERSION = "v1"


def _manifest_cache_key(manifest: dict[str, Any]) -> str:
    """Derive a stable cache key from the manifest content.

    Uses total_files count + repos list + schema version. For VFS manifests the
    cache key also includes the vfs_mode flag so local and VFS manifests don't
    share cache entries.
    """
    summary = manifest.get("_summary", {})
    key_parts = {
        "schema_version": _MANIFEST_SCHEMA_VERSION,
        "total_files": summary.get("total_files", 0),
        "repos": sorted(summary.get("repos", [])),
        "vfs_mode": bool(summary.get("vfs_mode", False)),
        "by_category": {k: v for k, v in sorted((summary.get("by_category") or {}).items())},
    }
    raw = json.dumps(key_parts, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class RuntimeConfigCache:
    """File-system backed cache for Stage-1 runtime-configuration results.

    Each cache entry is a JSON file stored in:
        <analysis_root>/runtime_config_cache/<cache_key>.json

    Cache entries expire after _CACHE_TTL_SECONDS (default: 7 days).
    """

    def __init__(self, project_id: int, org_id: int | None = None) -> None:
        from project_analysis.workspace import analysis_root as _analysis_root

        self._cache_dir: Path = _analysis_root(project_id, org_id=org_id) / "runtime_config_cache"
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    def _entry_path(self, cache_key: str) -> Path:
        return self._cache_dir / f"{cache_key}.json"

    def get(self, manifest: dict[str, Any]) -> str | None:
        """Return cached runtime config summary or None on miss / stale / error."""
        cache_key = _manifest_cache_key(manifest)
        entry_path = self._entry_path(cache_key)

        if not entry_path.is_file():
            logger.debug("RuntimeConfigCache: miss (key=%s)", cache_key[:8])
            return None

        try:
            entry = json.loads(entry_path.read_text(encoding="utf-8"))
            age_seconds = time.time() - entry.get("created_at", 0)
            if age_seconds > _CACHE_TTL_SECONDS:
                logger.info(
                    "RuntimeConfigCache: stale entry (key=%s, age=%.0fs > ttl=%.0fs)",
                    cache_key[:8],
                    age_seconds,
                    _CACHE_TTL_SECONDS,
                )
                entry_path.unlink(missing_ok=True)
                return None

            result = entry.get("result_text", "")
            logger.info(
                "RuntimeConfigCache: HIT (key=%s, age=%.0fs, result_len=%d)",
                cache_key[:8],
                age_seconds,
                len(result),
            )
            return result

        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("RuntimeConfigCache: read error (key=%s): %s", cache_key[:8], exc)
            return None

    def put(self, manifest: dict[str, Any], result_text: str) -> None:
        """Store a runtime config result. Silently ignores write errors."""
        if not result_text.strip():
            return
        cache_key = _manifest_cache_key(manifest)
        entry_path = self._entry_path(cache_key)
        try:
            entry = {
                "schema_version": _MANIFEST_SCHEMA_VERSION,
                "cache_key": cache_key,
                "created_at": time.time(),
                "result_text": result_text,
            }
            entry_path.write_text(json.dumps(entry, indent=2), encoding="utf-8")
            logger.info(
                "RuntimeConfigCache: stored (key=%s, result_len=%d)",
                cache_key[:8],
                len(result_text),
            )
        except OSError as exc:
            logger.warning("RuntimeConfigCache: write error (key=%s): %s", cache_key[:8], exc)

    def invalidate_all(self) -> int:
        """Remove all cache entries. Returns count removed."""
        removed = 0
        for p in self._cache_dir.glob("*.json"):
            try:
                p.unlink()
                removed += 1
            except OSError:
                pass
        logger.info("RuntimeConfigCache: invalidated %d entries", removed)
        return removed
