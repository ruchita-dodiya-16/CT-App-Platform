import React from "react";

const STATUS_STYLES = {
  pending:          "bg-surface-3 text-text-3 border-border",
  pending_baseline: "bg-amber/10 text-amber border-amber/25",
  in_progress:      "bg-cyan/10 text-cyan border-cyan/25",
  completed:        "bg-emerald/10 text-emerald border-emerald/25",
  completed_with_warnings: "bg-amber/10 text-amber border-amber/25",
  failed:           "bg-rose/10 text-rose border-rose/25",
  outdated:         "bg-amber/10 text-amber border-amber/25",
  not_run:          "bg-surface-3 text-text-3 border-border",
};

const STATUS_LABELS = {
  pending:          "Pending",
  pending_baseline: "Awaiting Baseline",
  in_progress:      "Running",
  completed:        "Completed",
  completed_with_warnings: "Needs Review",
  failed:           "Failed",
  outdated:         "Outdated",
  not_run:          "Not Run",
};

/** Convert any raw snake_case/kebab-case status into a readable label fallback. */
function humanize(raw) {
  return raw.replace(/[-_]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * Compact status chip for run rows.
 *
 * @param {{ status: string, analysisQuality?: string, artifactPresent?: boolean, className?: string }} props
 */
export function RunStatusBadge({ status, analysisQuality, artifactPresent, className = "" }) {
  const needsReview =
    analysisQuality === "degraded"
    || status === "completed_with_warnings"
    || (status === "completed" && artifactPresent === false);
  if (needsReview) {
    return (
      <span
        className={`inline-flex items-center rounded-sm border px-2 py-0.5 text-[11px] font-medium leading-tight bg-amber/10 text-amber border-amber/25 ${className}`}
      >
        Needs Review
      </span>
    );
  }
  const key = (status || "").toLowerCase().replace(/-/g, "_");
  const style = STATUS_STYLES[key] || STATUS_STYLES.pending;
  const label = STATUS_LABELS[key] || humanize(status || "unknown");
  return (
    <span
      className={`inline-flex items-center rounded-sm border px-2 py-0.5 text-[11px] font-medium leading-tight ${style} ${className}`}
    >
      {label}
    </span>
  );
}

export default RunStatusBadge;
