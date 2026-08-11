import React from "react";
import { Search, X } from "lucide-react";

const CATEGORIES = [
  { id: "all",      label: "All" },
  { id: "pr",       label: "PR Analyses" },
  { id: "baseline", label: "Baselines" },
];

const STATUSES = ["completed", "in_progress", "merged", "failed", "outdated", "pending"];

const STATUS_LABELS = {
  completed:   "Completed",
  in_progress: "In Progress",
  merged:      "Merged",
  failed:      "Failed",
  outdated:    "Outdated",
  pending:     "Pending",
};

/**
 * Search input + category toggle + status filter for the Runs tab.
 *
 * @param {{
 *   q: string,
 *   onQChange: (val: string) => void,
 *   category: string,
 *   onCategoryChange: (cat: string) => void,
 *   selectedStatuses: string[],
 *   onStatusToggle: (status: string) => void,
 *   onClear: () => void,
 * }} props
 */
export function RunsToolbar({
  q,
  onQChange,
  category,
  onCategoryChange,
  selectedStatuses,
  onStatusToggle,
  onClear,
}) {
  const hasFilters = q || selectedStatuses.length > 0;

  return (
    <div className="flex flex-col gap-3 border-b border-border px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
      {/* Category toggle */}
      <div className="flex items-center gap-1 rounded-md border border-border bg-surface-2/50 p-0.5">
        {CATEGORIES.map((cat) => (
          <button
            key={cat.id}
            onClick={() => onCategoryChange(cat.id)}
            className={`rounded px-3 py-1 text-xs font-medium transition-colors ${
              category === cat.id
                ? "bg-surface text-text shadow-sm"
                : "text-text-3 hover:text-text-2"
            }`}
          >
            {cat.label}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {/* Search */}
        <div className="relative">
          <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-text-3" />
          <input
            type="text"
            value={q}
            onChange={(e) => onQChange(e.target.value)}
            placeholder="Search PR, repo, branch…"
            className="h-8 w-48 rounded-md border border-border bg-surface pl-7 pr-3 text-xs text-text placeholder-text-3 focus:outline-none focus:ring-1 focus:ring-accent/50"
          />
        </div>

        {/* Status chips */}
        {STATUSES.map((s) => (
          <button
            key={s}
            onClick={() => onStatusToggle(s)}
            className={`h-7 rounded-sm border px-2.5 text-[11px] font-medium transition-colors ${
              selectedStatuses.includes(s)
                ? s === "merged"
                  ? "border-emerald/40 bg-emerald/10 text-emerald"
                  : s === "failed"
                  ? "border-rose/40 bg-rose/10 text-rose"
                  : "border-accent/40 bg-accent/10 text-accent-2"
                : "border-border bg-surface text-text-3 hover:text-text-2"
            }`}
          >
            {STATUS_LABELS[s] || s}
          </button>
        ))}

        {/* Clear */}
        {hasFilters && (
          <button
            onClick={onClear}
            className="flex h-7 items-center gap-1 rounded-sm border border-border px-2 text-[11px] text-text-3 hover:text-text-2"
          >
            <X size={11} />
            Clear
          </button>
        )}
      </div>
    </div>
  );
}

export default RunsToolbar;
