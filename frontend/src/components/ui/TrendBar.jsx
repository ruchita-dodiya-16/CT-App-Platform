import React from "react";

/**
 * Proportional CSS segment bar — no external chart library required.
 * Pattern derived from VerdictBar in GovernancePage.jsx.
 *
 * Usage:
 *   <TrendBar segments={[
 *     { label: "critical", value: 12, color: "bg-rose" },
 *     { label: "high",     value: 8,  color: "bg-amber" },
 *     { label: "medium",   value: 20, color: "bg-yellow-400" },
 *     { label: "low",      value: 5,  color: "bg-cyan" },
 *   ]} />
 *
 * @param {{
 *   segments: Array<{ label: string, value: number, color: string }>,
 *   height?: string,
 *   showLegend?: boolean,
 *   className?: string,
 * }} props
 */
export function TrendBar({ segments = [], height = "h-3", showLegend = false, className = "" }) {
  const total = segments.reduce((sum, s) => sum + (s.value || 0), 0);
  if (total === 0) {
    return (
      <div className={`flex ${height} w-full rounded-full bg-surface-3 ${className}`} />
    );
  }

  return (
    <div className={`space-y-1.5 ${className}`}>
      <div className={`flex w-full overflow-hidden rounded-full ${height}`}>
        {segments.map((seg) => {
          if (!seg.value) return null;
          const pct = ((seg.value / total) * 100).toFixed(1);
          return (
            <div
              key={seg.label}
              title={`${seg.label}: ${seg.value}`}
              className={`${seg.color} transition-all`}
              style={{ width: `${pct}%` }}
            />
          );
        })}
      </div>
      {showLegend && (
        <div className="flex flex-wrap gap-x-3 gap-y-1">
          {segments.map((seg) => (
            <span key={seg.label} className="inline-flex items-center gap-1 text-[11px] text-text-3">
              <span className={`inline-block h-2 w-2 rounded-full ${seg.color}`} />
              {seg.label} ({seg.value})
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Day-column bar for trend charts (grouped by date).
 * Renders a stack of proportional segments vertically.
 *
 * @param {{
 *   segments: Array<{ label: string, value: number, color: string }>,
 *   maxTotal: number,
 *   label?: string,
 *   height?: number,
 * }} props
 */
export function TrendColumn({ segments = [], maxTotal = 1, label, height = 48 }) {
  const total = segments.reduce((sum, s) => sum + (s.value || 0), 0);
  const scaledHeight = maxTotal > 0 ? Math.round((total / maxTotal) * height) : 0;

  return (
    <div className="flex flex-col items-center gap-1">
      <div
        className="flex w-4 flex-col-reverse overflow-hidden rounded-sm"
        style={{ height: `${height}px` }}
        title={`Total: ${total}`}
      >
        <div
          className="flex w-full flex-col-reverse overflow-hidden"
          style={{ height: `${scaledHeight}px` }}
        >
          {segments.map((seg) => {
            if (!seg.value) return null;
            const segH = total > 0 ? Math.round((seg.value / total) * scaledHeight) : 0;
            return (
              <div
                key={seg.label}
                title={`${seg.label}: ${seg.value}`}
                className={`w-full ${seg.color}`}
                style={{ height: `${segH}px` }}
              />
            );
          })}
        </div>
      </div>
      {label && (
        <span className="text-[9px] text-text-3">{label}</span>
      )}
    </div>
  );
}

export default TrendBar;
