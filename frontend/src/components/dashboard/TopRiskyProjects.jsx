import React from "react";
import { useNavigate } from "react-router-dom";
import { Flame } from "lucide-react";
import { SeverityChipRow } from "../ui/SeverityBadge.jsx";

/**
 * Tier-3 widget: Top 5 projects ranked by weighted risk score.
 *
 * @param {{ data: object[] | null }} props
 */
export function TopRiskyProjects({ data }) {
  const nav = useNavigate();
  const projects = data || [];

  return (
    <div className="flex flex-col rounded-md border border-border bg-surface">
      <div className="flex items-center justify-between border-b border-border px-5 py-4">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-rose/10 text-rose">
            <Flame size={14} />
          </div>
          <span className="font-display text-sm font-semibold text-text">Top Risky Projects</span>
        </div>
        <span className="text-xs text-text-3">By weighted severity score</span>
      </div>

      {projects.length === 0 ? (
        <div className="py-10 text-center text-xs text-text-3">No risk data available.</div>
      ) : (
        <div className="divide-y divide-border/50">
          {projects.map((p, i) => (
            <button
              key={p.project_id || i}
              onClick={() => nav(`/projects/${p.project_id}?tab=runs`)}
              className="flex w-full items-center gap-4 px-5 py-3 text-left transition-colors hover:bg-surface-2/40"
            >
              <span className="w-5 text-xs font-bold text-text-3">{i + 1}</span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-text">{p.name}</div>
                <div className="mt-0.5">
                  <SeverityChipRow counts={p.severity_counts} />
                </div>
              </div>
              <span className="shrink-0 text-lg font-bold text-rose">{p.score}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default TopRiskyProjects;
