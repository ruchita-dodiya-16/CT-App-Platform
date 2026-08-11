import React from "react";
import {
  Alert,
  Box,
  Card,
  CardContent,
  Chip,
  LinearProgress,
  Stack,
  Tooltip,
  Typography,
} from "@mui/material";

import { fmtReadinessScore } from "../../../../utils/formatters.js";

const BAND_COLORS = {
  ready: "success",
  warn: "warning",
  blocked: "error",
};

const COMPONENT_LABELS = [
  ["plan_check_pass_rate", "Plan-checks", "n_plan_checks"],
  ["risk_score", "Risk", "n_risks"],
  ["human_review_coverage", "Human review", "n_actions"],
  ["precedent_safety", "Precedent safety", "n_precedents"],
];

const WEIGHT_TOOLTIP =
  "score = 0.40 × plan_check_pass_rate + 0.25 × risk_score + 0.20 × human_review_coverage + 0.15 × precedent_safety";

function formatPct(n) {
  return `${Math.round((n ?? 0) * 100)}%`;
}

function asTextList(value) {
  if (!value) return [];
  if (typeof value === "string") return [value].filter(Boolean);
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => {
      if (typeof item === "string") return item;
      return item?.description || item?.message || item?.code || item?.reason;
    })
    .filter(Boolean);
}

function whyBlocked(payload, components, samples, lowConfidence) {
  const missing = asTextList(
    payload.readiness_missing_signals ||
      payload.missing_signals ||
      components.missing_signals,
  );
  const reasons = asTextList(
    payload.readiness_reasons ||
      payload.reasons ||
      components.reasons,
  );
  const details = [];
  if (payload.readiness_has_critical_risk || payload.has_critical_risk || payload.critical_risk) {
    details.push("Critical risk detected");
  }
  if (payload.readiness_blocker || payload.top_blocker || payload.readiness_top_blocker) {
    details.push(payload.readiness_blocker || payload.top_blocker || payload.readiness_top_blocker);
  }
  if (reasons.length) details.push(reasons[0]);
  if (missing.length) details.push(`Missing signals: ${missing.slice(0, 3).join(", ")}`);
  if (lowConfidence) {
    const sampleDetails = [
      `plan-checks n=${samples.n_plan_checks ?? 0}`,
      `human review n=${samples.n_actions ?? 0}`,
    ];
    details.push(`Low confidence: ${sampleDetails.join(", ")}`);
  }
  if (typeof payload.readiness_confidence === "number") {
    details.push(`Confidence ${Math.round(payload.readiness_confidence * 100)}%`);
  }
  return details.length ? details.join(" · ") : "";
}

function ComponentBar({ label, value, sample, tooltipExtra }) {
  return (
    <Tooltip title={`${label}: ${formatPct(value)}${tooltipExtra ? ` · ${tooltipExtra}` : ""}`}>
      <Box>
        <Stack direction="row" justifyContent="space-between">
          <Typography variant="caption" color="text.secondary">
            {label}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {formatPct(value)}{sample != null ? ` · n=${sample}` : ""}
          </Typography>
        </Stack>
        <LinearProgress
          variant="determinate"
          value={Math.max(0, Math.min(100, (value ?? 0) * 100))}
          sx={{ height: 6, borderRadius: 3 }}
        />
      </Box>
    </Tooltip>
  );
}

export default function ReadinessTile({ change }) {
  if (!change) return null;
  const payload = change.payload ?? change;
  const score = payload.readiness_score ?? 0;
  const band = payload.readiness_band ?? "warn";
  const components = payload.readiness_components ?? {};
  const samples = components.sample_sizes || {};
  const computedAt = payload.readiness_computed_at;
  const lowConfidence =
    (samples.n_plan_checks ?? 0) < 3 || (samples.n_actions ?? 0) < 2;
  const blocker = whyBlocked(payload, components, samples, lowConfidence);

  return (
    <Card variant="outlined" sx={{ mb: 2 }}>
      <CardContent>
        <Stack direction={{ xs: "column", md: "row" }} spacing={3} alignItems="stretch">
          <Box sx={{ minWidth: 180 }}>
            <Stack direction="row" alignItems="baseline" spacing={1}>
              <Typography variant="h3" component="div" sx={{ fontWeight: 700 }}>
                {fmtReadinessScore(score)}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                / 100
              </Typography>
            </Stack>
            <Tooltip title={WEIGHT_TOOLTIP}>
              <Chip
                color={BAND_COLORS[band] || "default"}
                label={band.toUpperCase()}
                sx={{ mt: 1, fontWeight: 600 }}
              />
            </Tooltip>
            {lowConfidence && (
              <Typography variant="caption" sx={{ display: "block", mt: 1 }} color="text.secondary">
                Low-confidence (few samples)
              </Typography>
            )}
            {computedAt && (
              <Typography variant="caption" sx={{ display: "block", mt: 0.5 }} color="text.secondary">
                Updated {new Date(computedAt).toLocaleString()}
              </Typography>
            )}
          </Box>
          <Box sx={{ flex: 1 }}>
            <Stack spacing={1.25}>
              {(band === "blocked" || band === "warn") && (
                <Alert severity={band === "blocked" ? "error" : "warning"} variant="outlined">
                  <Typography variant="subtitle2">Why {band}</Typography>
                  <Typography variant="body2">
                    {blocker || `${band === "blocked" ? "Blocked" : "Warning"}, reason not yet available`}
                  </Typography>
                </Alert>
              )}
              {COMPONENT_LABELS.map(([key, label, sampleKey]) => (
                <ComponentBar
                  key={key}
                  label={label}
                  value={components[key]}
                  sample={samples[sampleKey]}
                />
              ))}
            </Stack>
          </Box>
        </Stack>
      </CardContent>
    </Card>
  );
}
