import React from "react";
import {
  Box,
  Card,
  CardContent,
  Chip,
  LinearProgress,
  Stack,
  Tooltip,
  Typography,
} from "@mui/material";

/**
 * BrainTrustScorePanel — Phase 2D (plan §4.3 #6).
 *
 * A compact summary of the Brain Trust Score header that the PR-comment
 * renderer emits. We render the same 4-component breakdown
 * (plan_checks 40%, risk 25%, human_review 20%, precedent 15%) so the
 * dashboard and the GitHub PR comment stay in lockstep.
 *
 * The panel hides gracefully when no readiness data is available so a
 * change that has not been analysed yet doesn't show a confusing
 * "score: —" tile.
 */

const BAND_COLOR = {
  green: "success",
  yellow: "warning",
  red: "error",
};

const COMPONENT_DEFS = [
  ["plan_check_pass_rate", "Plan checks", 0.40],
  ["risk_score", "Risk", 0.25],
  ["human_review_coverage", "Human review", 0.20],
  ["precedent_safety", "Precedent", 0.15],
];

function asPct(value) {
  if (value == null) return null;
  if (value <= 1) return Math.round(value * 100);
  return Math.round(value);
}

function bandFromScore(score) {
  if (score == null) return "unknown";
  if (score >= 80) return "green";
  if (score >= 60) return "yellow";
  return "red";
}

export default function BrainTrustScorePanel({ readiness, change }) {
  const payload = change?.payload ?? change ?? {};
  const score =
    readiness?.score != null
      ? readiness.score
      : payload.readiness_score != null
      ? payload.readiness_score
      : null;
  const components =
    readiness?.components ?? payload.readiness_components ?? null;
  if (score == null && !components) return null;
  const scorePct = asPct(score);
  const band = (readiness?.band ?? payload.readiness_band ?? bandFromScore(scorePct)).toLowerCase();

  return (
    <Card variant="outlined" sx={{ mb: 2 }}>
      <CardContent>
        <Stack direction="row" alignItems="center" spacing={2}>
          <Box>
            <Typography variant="overline" color="text.secondary">
              Brain Trust Score
            </Typography>
            <Stack direction="row" alignItems="baseline" spacing={1}>
              <Typography variant="h4" sx={{ fontWeight: 700 }}>
                {scorePct != null ? scorePct : "—"}
              </Typography>
              <Tooltip title="Bands: green ≥ 80, yellow ≥ 60, otherwise red.">
                <Chip
                  size="small"
                  color={BAND_COLOR[band] || "default"}
                  label={band.toUpperCase()}
                />
              </Tooltip>
            </Stack>
          </Box>
          <Box sx={{ flex: 1 }}>
            <Stack spacing={0.5}>
              {COMPONENT_DEFS.map(([key, label, weight]) => {
                const raw =
                  components && typeof components === "object"
                    ? components[key]
                    : null;
                const val = asPct(raw);
                return (
                  <Tooltip
                    key={key}
                    title={`${label}: ${val != null ? `${val}%` : "—"} · weight ${Math.round(
                      weight * 100,
                    )}%`}
                  >
                    <Box>
                      <Stack direction="row" justifyContent="space-between">
                        <Typography variant="caption" color="text.secondary">
                          {label}
                        </Typography>
                        <Typography variant="caption" color="text.secondary">
                          {val != null ? `${val}%` : "—"}
                        </Typography>
                      </Stack>
                      <LinearProgress
                        variant="determinate"
                        value={Math.max(0, Math.min(100, val ?? 0))}
                        sx={{ height: 6, borderRadius: 3 }}
                      />
                    </Box>
                  </Tooltip>
                );
              })}
            </Stack>
          </Box>
        </Stack>
      </CardContent>
    </Card>
  );
}
