"""materialized_view_builder — Celery beat nightly refresh of the 6 views.

Reads the cypher from `brain/infra/neo4j/materialized_views.cypher`, splits on
`;`, and runs each statement.
"""

from __future__ import annotations

import logging
from pathlib import Path

from linkers.metrics import LINKER_ERRORS
from linkers.neo4j_client import neo

log = logging.getLogger(__name__)

_DEFAULT_CYPHER = (
    Path(__file__).resolve().parent.parent
    / "infra"
    / "neo4j"
    / "materialized_views.cypher"
)


async def refresh_views(cypher_path: Path = _DEFAULT_CYPHER) -> int:
    if not cypher_path.exists():
        log.warning("materialized_views.cypher not found at %s", cypher_path)
        return 0
    text = cypher_path.read_text("utf-8")
    statements = [
        s.strip()
        for s in text.split(";")
        if s.strip() and not s.strip().startswith("//")
    ]
    n_ok = 0
    for stmt in statements:
        try:
            await neo.run(stmt)
            n_ok += 1
        except Exception as exc:
            LINKER_ERRORS.labels("materialized_view_builder", type(exc).__name__).inc()
            log.exception("mv.refresh_failed: %s", exc)
    return n_ok
