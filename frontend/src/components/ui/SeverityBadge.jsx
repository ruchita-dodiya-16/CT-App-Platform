import React from "react";

/**
 * Standardized severity color map for consistent rendering across
 * the dashboard, project runs tab, and any other severity-aware surface.
 *
 * Usage:
 *   <SeverityBadge severity="critical" count={3} />
 *   <SeverityBadge severity="high">High</SeverityBadge>
 */

export const SEVERITY_STYLES = {
  critical: "bg-rose/15 text-rose border-rose/25",
  high:     "bg-amber/15 text-amber border-amber/25",
  medium:   "bg-yellow-400/15 text-yellow-400 border-yellow-400/25",
  low:      "bg-cyan/15 text-cyan border-cyan/25",
  info:     "bg-cyan/10 text-cyan border-cyan/20",
};

export const SEVERITY_DOT_COLORS = {
  critical: "bg-rose",
  high:     "bg-amber",
  medium:   "bg-yellow-400",
  low:      "bg-cyan",
};

const SEVERITY_ORDER = ["critical", "high", "medium", "low"];

/**
 * @param {{ severity: string, count?: number, children?: React.ReactNode, className?: string }} props
 */
export function SeverityBadge({ severity, count, children, className = "" }) {
  const key = (severity || "").toLowerCase();
  const style = SEVERITY_STYLES[key] || "bg-surface-2 text-text-2 border-border";
  const label = children ?? (count !== undefined ? count : severity);

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm border px-2 py-0.5 text-[11px] font-medium leading-tight ${style} ${className}`}
    >
      {label}
    </span>
  );
}

/**
 * Compact severity chip row — renders one chip per severity level.
 * Only renders chips with count > 0 unless `showZero` is true.
 *
 * @param {{ counts: {critical?:number,high?:number,medium?:number,low?:number}, showZero?: boolean }} props
 */
export function SeverityChipRow({ counts = {}, showZero = false }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {SEVERITY_ORDER.map((sev) => {
        const n = counts[sev] ?? 0;
        if (!showZero && n === 0) return null;
        return (
          <SeverityBadge key={sev} severity={sev} count={n} />
        );
      })}
    </div>
  );
}

export default SeverityBadge;
