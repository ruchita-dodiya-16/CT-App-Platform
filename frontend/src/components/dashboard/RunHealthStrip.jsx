import React from "react";
import { useNavigate } from "react-router-dom";
import { Activity } from "lucide-react";

/**
 * Tier-3 widget: Analysis system health KPIs.
 *
 * @param {{ data: { success_rate: number, median_runtime_s: number, failed: number, outdated: number, total_runs: number } | null }} props
 */
export function RunHealthStrip({ data }) {
  const nav = useNavigate();
  if (!data) return null;

  const { success_rate = 100, median_runtime_s = 0, failed = 0, outdated = 0, total_runs = 0 } = data;

  const rateColor =
    success_rate < 70 ? "text-rose"
    : success_rate < 90 ? "text-amber"
    : "text-emerald";

  const kpis = [
    { label: "Success rate",    value: `${success_rate}%`,             color: rateColor },
    { label: "Median runtime",  value: `${median_runtime_s}s`,         color: "text-text" },
    { label: "Failed",          value: failed,                          color: failed > 0 ? "text-rose"  : "text-text-3" },
    { label: "Outdated",        value: outdated,                        color: outdated > 0 ? "text-amber" : "text-text-3" },
    { label: "Total runs",      value: total_runs,                      color: "text-text" },
  ];

  return (
    <div className="flex flex-col rounded-md border border-border bg-surface p-5">
      <div className="flex items-center justify-between">
        <div className="flex h-9 w-9 items-center justify-center rounded-md bg-cyan/10 text-cyan">
          <Activity size={18} />
        </div>
        <button
          onClick={() => nav("/projects")}
          className="text-xs text-accent-2 hover:underline"
        >
          View projects →
        </button>
      </div>

      <div className="mt-3 text-sm font-medium text-text">Run Health</div>

      <div className="mt-3 grid grid-cols-3 gap-3 sm:grid-cols-5">
        {kpis.map((kpi) => (
          <div key={kpi.label} className="flex flex-col">
            <span className={`text-xl font-bold ${kpi.color}`}>{kpi.value}</span>
            <span className="text-[10px] text-text-3">{kpi.label}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export default RunHealthStrip;
