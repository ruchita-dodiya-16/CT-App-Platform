"""Alternative — Platt scaling (sigmoid) fit, opt-in per org."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import numpy as np
from sklearn.linear_model import LogisticRegression

from learning._db import pg

log = logging.getLogger(__name__)
_LOOKBACK_DAYS = 30


async def fit_platt() -> int:
    pool = await pg()
    cutoff = datetime.now(UTC) - timedelta(days=_LOOKBACK_DAYS)
    rows = await pool.fetch(
        """
        SELECT org_id, target_atom_type AS atom_type,
               predicted_confidence AS p, observed_correctness AS y
        FROM feedback
        WHERE created_at >= $1
          AND predicted_confidence IS NOT NULL
          AND observed_correctness IS NOT NULL
        """,
        cutoff,
    )
    grouped: dict[tuple[int, str], list[tuple[float, float]]] = {}
    for r in rows:
        grouped.setdefault((r["org_id"], r["atom_type"]), []).append(
            (float(r["p"]), float(r["y"]))
        )
    updated = 0
    for (org_id, atom_type), pairs in grouped.items():
        if len(pairs) < 50:
            continue
        X = np.array([[p] for p, _ in pairs])
        y = np.array([yy for _, yy in pairs])
        model = LogisticRegression(max_iter=200)
        model.fit(X, y)
        a = float(model.coef_[0][0])
        b = float(model.intercept_[0])
        await pool.execute(
            """
            INSERT INTO calibration (org_id, atom_type, method, a, b, fit_at, n_samples)
            VALUES ($1, $2, 'platt', $3, $4, now(), $5)
            ON CONFLICT (org_id, atom_type, method) DO UPDATE
            SET a = EXCLUDED.a, b = EXCLUDED.b, fit_at = EXCLUDED.fit_at, n_samples = EXCLUDED.n_samples
            """,
            org_id,
            atom_type,
            a,
            b,
            len(pairs),
        )
        updated += 1
    return updated
