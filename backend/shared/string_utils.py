"""Slugify, truncate, mask secrets, and case-conversion helpers."""

from __future__ import annotations

import re
import unicodedata


def slugify(text: str, separator: str = "-") -> str:
    """Convert *text* to a URL-safe slug."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text.lower())
    return re.sub(r"[-\s]+", separator, text).strip(separator)


def truncate(text: str, max_length: int = 100, suffix: str = "...") -> str:
    """Truncate *text* to *max_length*, appending *suffix* if truncated."""
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix


def mask_secret(value: str, visible: int = 4) -> str:
    """Mask all but the last *visible* characters of *value*.

    >>> mask_secret("sk-abc123xyz", 4)
    '•••••••xyz'
    """
    if len(value) <= visible:
        return "•" * len(value)
    return "•" * (len(value) - visible) + value[-visible:]


def to_camel(snake: str) -> str:
    """Convert ``snake_case`` to ``camelCase``."""
    parts = snake.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


def to_snake(camel: str) -> str:
    """Convert ``camelCase`` or ``PascalCase`` to ``snake_case``."""
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", camel)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    return s.lower()
