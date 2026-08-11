-- 0006_readiness_score_cleanup.sql — normalize stale PRS readiness rows

BEGIN;

-- Keep the persisted score contract canonical: score is 0-100 and
-- score_unit is its 0-1 representation. Rows should already satisfy the
-- table check constraints, but this also repairs rows inserted before the
-- constraints were present or restored from older dumps.
UPDATE readiness_timeseries
SET
    score = LEAST(100, GREATEST(0, score)),
    score_unit = LEAST(1.0, GREATEST(0.0, LEAST(100, GREATEST(0, score)) / 100.0))
WHERE
    score <> LEAST(100, GREATEST(0, score))
    OR score_unit <> LEAST(1.0, GREATEST(0.0, LEAST(100, GREATEST(0, score)) / 100.0));

-- Realign stale score/band mismatches with the default scorer thresholds.
-- Policy-blocked rows stay blocked even with a high numeric score.
UPDATE readiness_timeseries
SET band = CASE
    WHEN is_policy_blocked THEN 'blocked'
    WHEN score >= 80 THEN 'ready'
    WHEN score >= 60 THEN 'warn'
    ELSE 'blocked'
END
WHERE band <> CASE
    WHEN is_policy_blocked THEN 'blocked'
    WHEN score >= 80 THEN 'ready'
    WHEN score >= 60 THEN 'warn'
    ELSE 'blocked'
END;

-- A blocked row must have a user-visible explanation. If historical rows have
-- neither scorer reasons nor missing signals, add a deterministic blocker.
UPDATE readiness_timeseries
SET missing_signals_json = jsonb_build_array(
    CASE
        WHEN is_policy_blocked THEN 'policy_blocked'
        WHEN score < 60 THEN 'score_below_warn_threshold'
        ELSE 'blocked_reason_missing'
    END
)
WHERE
    band = 'blocked'
    AND jsonb_array_length(COALESCE(reasons_json, '[]'::jsonb)) = 0
    AND jsonb_array_length(COALESCE(missing_signals_json, '[]'::jsonb)) = 0;

COMMIT;
