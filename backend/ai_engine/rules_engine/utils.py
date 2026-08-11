"""
Shared utilities for the rules engine.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def file_exists_safely(path: Path) -> bool:
    """Check if a file exists without raising on permission or OS errors."""
    try:
        return path.is_file()
    except OSError as exc:
        logger.debug("Cannot stat %s: %s", path, exc)
        return False
