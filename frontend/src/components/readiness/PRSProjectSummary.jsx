import React from "react";

function SummaryCard({ label, value, hint }) {
  return (
    <div className="rounded-md border border-border bg-surface p-4">
      <div className="text-xs font-semibold uppercase tracking-wider text-text-3">{label}</div>
      <div className="mt-2 text-2xl font-semibold text-text">{value}</div>
      {hint ? <div className="mt-1 text-xs text-text-3">{hint}</div> : null}
    </div>
  );
}

function formatScore(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "--";
  return Number(value).toFixed(1);
}

export default function PRSProjectSummary({ summary }) {
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <SummaryCard label="Current PRS" value={formatScore(summary?.project_score)} />
      <SummaryCard label="Open PR Exposure" value={formatScore(summary?.open_pr_exposure)} />
      <SummaryCard label="Worst If-Merged" value={formatScore(summary?.worst_if_merged)} />
    </div>
  );
}
