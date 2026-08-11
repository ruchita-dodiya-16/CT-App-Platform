"""Atomic file-write primitive shared by mcp_security stores."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional


def atomic_write_text(path: Path, content: str, *, mode: Optional[int] = None) -> None:
    """Write ``content`` to ``path`` atomically via a same-directory tempfile.

    The file at ``path`` is replaced with a freshly-written tempfile through
    ``os.replace`` so readers never observe a partial write. When ``mode`` is
    given (e.g. ``0o600``), it is applied to the tempfile before the rename and
    re-applied (best-effort) after the rename to handle filesystems that reset
    permissions on replace.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=str(path.parent),
        prefix=f"{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as handle:
        handle.write(content)
        handle.flush()
        temp_path = Path(handle.name)
    if mode is not None:
        try:
            os.chmod(temp_path, mode)
        except OSError:
            pass
    os.replace(temp_path, path)
    if mode is not None:
        try:
            os.chmod(path, mode)
        except OSError:
            pass
