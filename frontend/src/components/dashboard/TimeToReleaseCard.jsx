import React from "react";
import { Timer } from "lucide-react";

function formatTime(median_hours) {
  if (median_hours < 1) return `${Math.round(median_hours * 60)}m`;
  return `${median_hours.toFixed(1)}h`;
}

/**
 * Tier-2 widget: Median time from finding detection to release-ready.
 *
 * @param {{
 *   data: { median_hours: number, bottleneck_phase: string, sample_count: number } | null,
 *   horizontal?: boolean,
 * }} props
 */
export function TimeToReleaseCard({ data, horizontal = false }) {
  if (!data) return null;
  const { median_hours = 0, bottleneck_phase = "—", sample_count = 0 } = data;

  const riskColor =
    median_hours > 24 ? "text-rose"
    : median_hours > 8 ? "text-amber"
    : "text-emerald";

  const timeStr = formatTime(median_hours);

  /* ── Horizontal / strip variant ────────────────────────────────── */
  if (horizontal) {
    const borderColor  = median_hours > 24 ? "border-rose/25"   : median_hours > 8 ? "border-amber/25"   : "border-violet/25";
    const accentColor  = median_hours > 24 ? "bg-rose/50"       : median_hours > 8 ? "bg-amber/50"       : "bg-violet/50";

    return (
      <div className={`relative flex items-center gap-5 overflow-hidden rounded-md border ${borderColor} bg-surface-2 px-5 py-4`}>
        {/* Left accent stripe */}
        <div className={`absolute inset-y-0 left-0 w-[3px] ${accentColor}`} />

        {/* Icon */}
        <div className="ml-1 flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-violet/10 text-violet">
          <Timer size={20} />
        </div>

        {/* Label */}
        <div className="min-w-0">
          <div className="text-sm font-semibold text-text">Median Time to Release-Ready</div>
          <div className="mt-0.5 text-[11px] text-text-3">
            Engineering velocity — detection to fix-ready
          </div>
        </div>

        <div className="flex-1" />

        {/* Meta stats */}
        <div className="flex shrink-0 flex-col items-end gap-1">
          <div className="flex items-center gap-2 text-xs">
            <span className="text-text-3">Bottleneck</span>
            <span className="font-semibold text-text capitalize">{bottleneck_phase}</span>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="text-text-3">Sample</span>
            <span className="font-semibold text-text">{sample_count} run{sample_count !== 1 ? "s" : ""}</span>
          </div>
          {sample_count === 0 && (
            <span className="text-[10px] text-text-3 italic">Not enough runs yet</span>
          )}
        </div>

        {/* Divider */}
        <div className="mx-1 h-10 w-px shrink-0 bg-border" />

        {/* Hero metric */}
        <div className={`shrink-0 text-3xl font-bold tabular-nums ${riskColor}`}>
          {timeStr}
        </div>
      </div>
    );
  }

  /* ── Default / vertical card ───────────────────────────────────── */
  return (
    <div className="flex flex-col rounded-md border border-border bg-surface p-5">
      <div className="flex h-9 w-9 items-center justify-center rounded-md bg-violet/10 text-violet">
        <Timer size={18} />
      </div>

      <div className={`mt-4 text-3xl font-bold ${riskColor}`}>{timeStr}</div>
      <div className="mt-0.5 text-xs text-text-3">Median time to release-ready</div>

      <div className="mt-3 space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="text-text-3">Bottleneck phase</span>
          <span className="font-medium text-text capitalize">{bottleneck_phase}</span>
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="text-text-3">Sample size</span>
          <span className="font-medium text-text">{sample_count} runs</span>
        </div>
      </div>

      {sample_count === 0 && (
        <div className="mt-3 text-xs text-text-3">Not enough completed runs yet.</div>
      )}
    </div>
  );
}

export default TimeToReleaseCard;
