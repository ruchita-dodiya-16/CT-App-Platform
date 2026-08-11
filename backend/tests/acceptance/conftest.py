"""Acceptance-suite conftest.

Set up the sys.path so the Brain core / assembler / extractors live
packages are importable, and pin a couple of env vars the brain
bridge reads at import time. We deliberately do NOT inherit from the
parent ``backend/tests/conftest.py`` (which boots Testcontainers
Postgres) — run pytest with ``--confcutdir=tests/acceptance`` to make
that explicit.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _ensure_sys_path() -> None:
    candidates = [
        _BACKEND_ROOT,
        _BACKEND_ROOT / "brain" / "core",
        _BACKEND_ROOT / "brain" / "assembler",
        _BACKEND_ROOT / "brain" / "api",
        _BACKEND_ROOT / "brain" / "extractors",
    ]
    for path in candidates:
        s = str(path)
        if s not in sys.path:
            sys.path.insert(0, s)


_ensure_sys_path()

# Pin defaults so importing the brain bridge / fastapi schemas does
# not blow up looking for a JWT secret etc.
os.environ.setdefault("JWT_SECRET", "acceptance-test-secret")
os.environ.setdefault("JWT_ALGORITHM", "HS256")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
os.environ.setdefault("DB_HOST", "")
os.environ.setdefault(
    "ENCRYPTION_KEY",
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
)
