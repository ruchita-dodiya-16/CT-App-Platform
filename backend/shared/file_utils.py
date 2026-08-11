"""Safe path operations, temp-dir helpers, and file-size formatting."""

from __future__ import annotations

import tempfile
from pathlib import Path


def safe_join(base: str | Path, *parts: str) -> Path:
    """Join *parts* to *base* and verify the result stays under *base*.

    Raises ``ValueError`` on path-traversal attempts.
    """
    base_path = Path(base).resolve()
    target = base_path.joinpath(*parts).resolve()
    if not str(target).startswith(str(base_path)):
        raise ValueError(f"Path traversal detected: {target} is outside {base_path}")
    return target


def ensure_dir(path: str | Path) -> Path:
    """Create *path* (and parents) if it doesn't exist; return the Path."""
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def temp_dir(prefix: str = "ct_") -> Path:
    """Create and return a new temporary directory."""
    return Path(tempfile.mkdtemp(prefix=prefix))


def human_size(size_bytes: int) -> str:
    """Format *size_bytes* as a human-readable string (e.g., '1.5 MB')."""
    if size_bytes < 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(size_bytes) < 1024:
            return f"{size_bytes:.1f} {unit}" if unit != "B" else f"{size_bytes} {unit}"
        size_bytes /= 1024  # type: ignore[assignment]
    return f"{size_bytes:.1f} PB"


def file_exists(path: str | Path) -> bool:
    """Return ``True`` if *path* exists and is a regular file."""
    try:
        return Path(path).is_file()
    except OSError:
        return False
