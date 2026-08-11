from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal

_POPULAR_PACKAGES: dict[Literal["npm", "pypi"], list[str]] | None = None
_POPULAR_PACKAGES_PATH: Path | None = None
_POPULAR_PACKAGES_SIGNATURE: tuple[int, int] | None = None
_logger = logging.getLogger(__name__)


def load_popular_packages(path: Path | None = None) -> dict[Literal["npm", "pypi"], list[str]]:
    global _POPULAR_PACKAGES, _POPULAR_PACKAGES_PATH, _POPULAR_PACKAGES_SIGNATURE
    resolved = path or (Path(__file__).parent / "data" / "popular_packages.json")
    resolved = resolved.resolve()
    stat = resolved.stat()
    signature = (stat.st_mtime_ns, stat.st_size)
    if (
        path is None
        and _POPULAR_PACKAGES is not None
        and _POPULAR_PACKAGES_PATH == resolved
        and _POPULAR_PACKAGES_SIGNATURE == signature
    ):
        return _POPULAR_PACKAGES
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    result = {
        "npm": [str(item).strip().lower() for item in payload.get("npm", []) if str(item).strip()],
        "pypi": [str(item).strip().lower() for item in payload.get("pypi", []) if str(item).strip()],
    }
    _logger.info(
        "sca.popular_packages.loaded path=%s npm_count=%s pypi_count=%s signature=%s",
        resolved,
        len(result["npm"]),
        len(result["pypi"]),
        signature,
    )
    if path is None:
        _POPULAR_PACKAGES = result
        _POPULAR_PACKAGES_PATH = resolved
        _POPULAR_PACKAGES_SIGNATURE = signature
    return result
