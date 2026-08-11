"""Email, URL, and basic schema validation helpers."""

from __future__ import annotations

import re
from typing import Any, Sequence

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*$")
_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)

# Maximum length for a git ref. Git itself has no hard limit, but most servers
# and filesystems cap component/path length; 255 is a safe, generous bound.
_GIT_REF_MAX_LEN = 255
# Control characters and the small set of characters git's check-ref-format
# explicitly forbids, plus shell/URL-dangerous characters.
_GIT_REF_FORBIDDEN_CHARS = set(' \t\n\r\x7f~^:?*[\\') | {chr(c) for c in range(0, 0x20)}


def is_valid_email(email: str) -> bool:
    """Return ``True`` if *email* looks like a valid address."""
    return bool(_EMAIL_RE.match(email))


def is_valid_git_ref(ref: str) -> bool:
    """Return ``True`` if *ref* is a safe git ref / branch name.

    Mirrors the relevant rules of ``git check-ref-format`` so that
    user-supplied branch names cannot be used to break out of GitHub API URL
    paths, git CLI arguments, or filesystem paths. Notably rejects:

    - empty / over-length values
    - leading or trailing ``/`` or ``.`` and the ``..`` sequence
    - the ``@{`` sequence and a bare ``@``
    - control characters, whitespace, and ``~^:?*[\\`` (git-forbidden)
    - ``.lock`` suffix on any path component
    - a leading ``-`` (would be parsed as a git CLI option)
    """
    if not isinstance(ref, str):
        return False
    ref = ref.strip()
    if not ref or len(ref) > _GIT_REF_MAX_LEN:
        return False
    if ref in ("@",) or ref.startswith("-"):
        return False
    if ref.startswith("/") or ref.endswith("/") or "//" in ref:
        return False
    if ref.startswith(".") or ref.endswith(".") or ".." in ref:
        return False
    if ref.endswith(".lock") or "@{" in ref:
        return False
    if any(ch in _GIT_REF_FORBIDDEN_CHARS for ch in ref):
        return False
    for component in ref.split("/"):
        if not component or component.startswith(".") or component.endswith(".lock"):
            return False
    return True


def is_valid_url(url: str) -> bool:
    """Return ``True`` if *url* looks like a valid HTTP(S) URL."""
    return bool(_URL_RE.match(url))


def require_fields(data: dict, fields: Sequence[str]) -> list[str]:
    """Return a list of missing field names from *data*."""
    return [f for f in fields if f not in data or data[f] is None]


def clamp(value: int | float, lo: int | float, hi: int | float) -> int | float:
    """Clamp *value* between *lo* and *hi*."""
    return max(lo, min(hi, value))


def is_non_empty_string(value: Any) -> bool:
    """Return ``True`` if *value* is a non-empty string."""
    return isinstance(value, str) and len(value.strip()) > 0
