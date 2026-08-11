"""
Ephemeral PostgreSQL for pytest (Testcontainers).

Start/stop is tied to the test process: container comes up before the FastAPI app
imports ``database.db`` (so ``DATABASE_URL`` must be set first), and is removed on
exit via ``atexit``.

Control with environment variables:

- ``PYTEST_EPHEMERAL_POSTGRES`` — ``1``/``true`` (default) try Testcontainers;
  ``0``/``false`` skip and use ``TEST_DATABASE_URL`` / ``DATABASE_URL`` / localhost default.
- ``PYTEST_USE_EXTERNAL_DB`` — if ``1``, never start a container (use your own DB URL).
"""

from __future__ import annotations

import atexit
import os
import warnings
from typing import Callable, Optional

_CONTAINER = None
_STOP_REGISTERED = False


def _stop_container() -> None:
    global _CONTAINER
    if _CONTAINER is None:
        return
    try:
        _CONTAINER.stop()
    except Exception:
        pass
    _CONTAINER = None


def _ephemeral_enabled() -> bool:
    if os.getenv("PYTEST_USE_EXTERNAL_DB", "").strip().lower() in (
        "1",
        "true",
        "yes",
    ):
        return False
    flag = os.getenv("PYTEST_EPHEMERAL_POSTGRES", "1").strip().lower()
    return flag not in ("0", "false", "no", "off")


def try_start_ephemeral_postgres() -> Optional[str]:
    """
    If enabled, start Postgres in Docker and return SQLAlchemy URL (psycopg3).

    On failure (no Docker, import error, etc.), return None and emit a warning.
    """
    global _CONTAINER, _STOP_REGISTERED

    if not _ephemeral_enabled():
        return None

    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:
        warnings.warn(
            "PYTEST_EPHEMERAL_POSTGRES is enabled but testcontainers is not "
            "installed. Install backend dev deps: pip install -r requirements-test.txt",
            stacklevel=2,
        )
        return None

    try:
        container = PostgresContainer("postgres:16-alpine")
        container.start()
        url = container.get_connection_url(driver="psycopg")
    except Exception as exc:
        warnings.warn(
            f"Ephemeral Postgres (Testcontainers) failed: {exc}. "
            "Falling back to TEST_DATABASE_URL / DATABASE_URL / localhost. "
            "Start Docker or set PYTEST_EPHEMERAL_POSTGRES=0.",
            stacklevel=2,
        )
        return None

    _CONTAINER = container
    if not _STOP_REGISTERED:
        atexit.register(_stop_container)
        _STOP_REGISTERED = True

    return url
