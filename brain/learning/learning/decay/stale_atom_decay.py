"""Nightly: decay atoms older than configurable thresholds.

Half-life formula: confidence *= 0.5 ** (age_days / half_life_days), clamped
at minimum 0.05.
"""

from __future__ import annotations

import logging

from learning._db import neo
from learning.config import get_settings

log = logging.getLogger(__name__)

_HALF_LIFE_BY_TYPE = {
    "external_intel": 30.0,
    "exploitability": 14.0,
    "known_exploited": 60.0,
    "ide_prompt": 14.0,
    "discussion": 30.0,
    "feedback": 60.0,
    "threat": 45.0,
    "code": 90.0,
    "decision": 365.0,
    "change": 365.0,
    "incident": 365.0,
}


async def apply_stale_decay() -> int:
    driver = await neo()
    s = get_settings()
    default_half_life = s.DECAY_HALF_LIFE_DAYS
    n_total = 0
    for atype, half_life in _HALF_LIFE_BY_TYPE.items():
        async with driver.session() as session:
            result = await session.run(
                """
                MATCH (a:Atom {type: $type})
                WHERE coalesce(a.confidence, 1.0) > 0.05
                WITH a, duration.between(a.event_time, datetime()).days AS age
                WHERE age > 0
                WITH a, age,
                     a.confidence * (0.5 ^ (toFloat(age) / $half_life)) AS new_conf
                SET a.confidence = CASE WHEN new_conf < 0.05 THEN 0.05 ELSE new_conf END
                RETURN count(a) AS n
                """,
                {"type": atype, "half_life": half_life or default_half_life},
            )
            row = await result.single()
            n = int(row["n"]) if row else 0
            n_total += n
    log.info("decay.stale", extra={"n": n_total})
    return n_total
