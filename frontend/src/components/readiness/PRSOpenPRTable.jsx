import React from "react";
import { Button, DataTable } from "../ui/index.js";

function VerdictChip({ value }) {
  const normalized = value === "READY" ? "Ready" : value === "NOT_READY" ? "Not Ready" : "Needs Review";
  const cls =
    normalized === "Ready"
      ? "bg-emerald-500/15 text-emerald-400"
      : normalized === "Not Ready"
        ? "bg-rose-500/15 text-rose-400"
        : "bg-amber-500/15 text-amber-400";
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${cls}`}>{normalized}</span>;
}

function formatList(items = []) {
  if (!items.length) return "--";
  return items.slice(0, 3).join(", ");
}

export default function PRSOpenPRTable({ items = [], loading = false, onWhy }) {
  const columns = [
    {
      key: "pull_request",
      label: "Pull Request",
      render: (row) => row.pr_number ? `PR #${row.pr_number}` : (row.branch || "Open change"),
    },
    { key: "change_score", label: "Change PRS", render: (row) => `${row.change_score}` },
    { key: "impact_weight", label: "Impact", render: (row) => Number(row.impact_weight || 0).toFixed(1) },
    {
      key: "projected_project_score",
      label: "Projected Project PRS",
      render: (row) => Number(row.projected_project_score || 0).toFixed(1),
    },
    {
      key: "gate_recommendation",
      label: "Gate Recommendation",
      render: (row) => <VerdictChip value={row.gate_recommendation} />,
    },
    { key: "top_drivers", label: "Top Drivers", render: (row) => formatList(row.top_drivers) },
    { key: "improvement_actions", label: "What To Improve", render: (row) => formatList(row.improvement_actions) },
    {
      key: "why",
      label: "",
      render: (row) => (
        <Button size="sm" variant="secondary" onClick={(event) => { event.stopPropagation(); onWhy?.(row); }}>
          Why this score
        </Button>
      ),
    },
  ];

  return (
    <DataTable
      columns={columns}
      data={items}
      loading={loading}
      emptyTitle="No PR readiness data"
      emptyMessage="Open pull requests with readiness data will appear here."
    />
  );
}
