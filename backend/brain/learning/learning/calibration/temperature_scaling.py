"""Weekly cron: fit a scalar T per (org_id, atom_type) so that
calibrated_p = sigmoid(logit(p) / T) matches observed correctness from
FeedbackAtom over the last 30 days.

Stored in `calibration` table; consumed at read-time by the assembler reranker.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta

import numpy as np
from scipy import optimize

from learning._db import pg

log = logging.getLogger(__name__)

_LOOKBACK_DAYS = 30


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _calibrate_T(probs: np.ndarray, labels: np.ndarray) -> float:
    """Find T > 0 minimizing NLL of sigmoid(logit(p) / T)."""
    if probs.size == 0:
        return 1.0

    def nll(T_arr: np.ndarray) -> float:
        T = max(float(T_arr[0]), 1e-3)
        scaled = 1.0 / (1.0 + np.exp(-np.log(probs / (1 - probs)) / T))
        scaled = np.clip(scaled, 1e-6, 1 - 1e-6)
        return -np.mean(labels * np.log(scaled) + (1 - labels) * np.log(1 - scaled))

    res = optimize.minimize(nll, x0=[1.0], method="Nelder-Mead")
    return max(float(res.x[0]), 1e-3)


async def fit_calibration() -> int:
    """Fit one T per (org_id, atom_type). Returns number of (org, type) pairs updated."""
    pool = await pg()
    cutoff = datetime.now(UTC) - timedelta(days=_LOOKBACK_DAYS)
    rows = await pool.fetch(
        """
        SELECT org_id, target_atom_type AS atom_type,
               predicted_confidence AS p, observed_correctness AS y
        FROM feedback
        WHERE created_at >= $1
          AND target_atom_type IS NOT NULL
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
        if len(pairs) < 25:
            continue
        probs = np.array([p for p, _ in pairs])
        labels = np.array([y for _, y in pairs])
        T = _calibrate_T(probs, labels)
        await pool.execute(
            """
            INSERT INTO calibration (org_id, atom_type, method, t, fit_at, n_samples)
            VALUES ($1, $2, 'temperature', $3, now(), $4)
            ON CONFLICT (org_id, atom_type, method) DO UPDATE
            SET t = EXCLUDED.t, fit_at = EXCLUDED.fit_at, n_samples = EXCLUDED.n_samples
            """,
            org_id,
            atom_type,
            T,
            len(pairs),
        )
        updated += 1
        log.info(
            "calibration.fit",
            extra={"org_id": org_id, "atom_type": atom_type, "T": T, "n": len(pairs)},
        )
    return updated
