import React from "react";
import { TrendColumn } from "../../ui/TrendBar.jsx";
import { SeverityBadge } from "../../ui/SeverityBadge.jsx";
import { Spinner } from "../../Skeleton.jsx";

const SEV_COLORS = {
  critical: "bg-rose",
  high:     "bg-amber",
  medium:   "bg-yellow-400",
  low:      "bg-cyan",
};

/**
 * Summary strip above the runs table: total severity counts + 7-day mini
 * bar chart.
 *
 * @param {{
 *   summary: object | null,
 *   loading: boolean,
 * }} props
 */
export function RunsSummaryStrip({ summary, loading }) {
  if (loading) {
    return (
      <div className="flex items-center gap-3 border-b border-border px-5 py-3">
        <Spinner size="sm" />
        <span className="text-xs text-text-3">Loading summary…</span>
      </div>
    );
  }

  if (!summary) return null;

  const { severity_totals = {}, by_category = {}, trend_7d = [] } = summary;

  const hasFindings = Object.values(severity_totals).some((v) => v > 0);
  const maxTotal = trend_7d.reduce((m, d) => {
    const t = (d.critical || 0) + (d.high || 0) + (d.medium || 0) + (d.low || 0);
    return Math.max(m, t);
  }, 0);

  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-b border-border bg-surface-2/30 px-5 py-3">
      {/* Category counts */}
      <div className="flex items-center gap-3 text-xs text-text-2">
        <span>
          <span className="font-semibold text-text">{by_category.pr ?? 0}</span> PR runs
        </span>
        <span className="text-border">|</span>
        <span>
          <span className="font-semibold text-text">{by_category.baseline ?? 0}</span> Baseline runs
        </span>
      </div>

      {/* Severity chips */}
      {hasFindings ? (
        <div className="flex flex-wrap items-center gap-1.5">
          {["critical", "high", "medium", "low"].map((sev) => {
            const n = severity_totals[sev] ?? 0;
            if (!n) return null;
            return <SeverityBadge key={sev} severity={sev} count={n} />;
          })}
        </div>
      ) : (
        <span className="text-xs text-emerald">No findings in period</span>
      )}

      {/* 7-day mini bar chart */}
      {trend_7d.length > 0 && (
        <div className="ml-auto flex items-end gap-0.5" title="7-day severity trend">
          {trend_7d.map((day, i) => (
            <TrendColumn
              key={day.date || i}
              segments={[
                { label: "critical", value: day.critical || 0, color: SEV_COLORS.critical },
                { label: "high",     value: day.high     || 0, color: SEV_COLORS.high },
                { label: "medium",   value: day.medium   || 0, color: SEV_COLORS.medium },
                { label: "low",      value: day.low      || 0, color: SEV_COLORS.low },
              ]}
              maxTotal={maxTotal}
              label={day.date ? day.date.slice(5) : ""}
              height={40}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export default RunsSummaryStrip;
