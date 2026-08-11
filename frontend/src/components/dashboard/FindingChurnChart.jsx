import React, { useState } from "react";
import { TrendingUp, TrendingDown, Minus } from "lucide-react";

const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
function fmtDate(s) {
  if (!s) return "";
  const [, m, d] = s.split("-");
  return `${MONTHS[parseInt(m, 10) - 1]} ${parseInt(d, 10)}`;
}

function ChurnTooltip({ tooltip, days }) {
  if (!tooltip) return null;
  const day   = days[tooltip.idx];
  const added = day.new || 0;
  const fixed = day.resolved || 0;
  const net   = added - fixed;

  const tipW = 160;
  const tipH = 120; // approximate height for top-clamping
  const raw  = tooltip.x + 14;
  const left = Math.min(raw, (typeof window !== "undefined" ? window.innerWidth : 1200) - tipW - 12);
  const rawTop = tooltip.y - 16;
  const top  = Math.max(8, Math.min(rawTop, (typeof window !== "undefined" ? window.innerHeight : 800) - tipH - 8));

  return (
    <div
      style={{
        position: "fixed",
        left,
        top,
        width: tipW,
        zIndex: 9999,
        pointerEvents: "none",
      }}
      className="rounded-lg border border-border bg-bg-4 p-3 shadow-xl"
    >
      {/* Date */}
      <div className="mb-2 text-[11px] font-semibold text-text">{fmtDate(day.date)}</div>

      {/* Counts */}
      <div className="space-y-1.5">
        <div className="flex items-center gap-2">
          <span className="inline-block h-2 w-2 rounded-sm shrink-0 bg-rose/80" />
          <span className="flex-1 text-[11px] text-text-2">New findings</span>
          <span className="text-[11px] font-medium text-rose tabular-nums">+{added}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-block h-2 w-2 rounded-sm shrink-0 bg-emerald/80" />
          <span className="flex-1 text-[11px] text-text-2">Resolved</span>
          <span className="text-[11px] font-medium text-emerald tabular-nums">-{fixed}</span>
        </div>
      </div>

      {/* Net delta */}
      <div className="my-2 border-t border-border" />
      <div className="flex items-center justify-between">
        <span className="text-[11px] text-text-3">Net delta</span>
        <span
          className={`text-[11px] font-semibold tabular-nums ${
            net > 0 ? "text-rose" : net < 0 ? "text-emerald" : "text-text-3"
          }`}
        >
          {net > 0 ? "+" : ""}{net}
        </span>
      </div>

      {/* Analysis context */}
      <div className="mt-2 border-t border-border pt-2">
        <p className="text-[10px] text-text-3 leading-snug">
          {net > 0
            ? fixed === 0
              ? `${added} finding${added > 1 ? "s" : ""} introduced, none resolved — debt accumulating`
              : `More introduced than resolved — net increase of ${net}`
            : net < 0
            ? `More resolved than introduced — net reduction of ${Math.abs(net)}`
            : added === 0
            ? "No activity this day"
            : `Balanced — all ${added} introduced finding${added > 1 ? "s" : ""} resolved`}
        </p>
      </div>
    </div>
  );
}

/**
 * Tier-2 widget: Finding churn — net drift as hero metric + grouped SVG bar chart.
 * Rich HTML tooltip on hover with per-day new/resolved/net analysis.
 *
 * @param {{ data: Array<{ date: string, new: number, resolved: number }> | null }} props
 */
export function FindingChurnChart({ data }) {
  const [hover,   setHover]   = useState(null);
  const [tooltip, setTooltip] = useState(null); // { idx, x, y }

  const days = data || [];

  const totalNew      = days.reduce((s, d) => s + (d.new      || 0), 0);
  const totalResolved = days.reduce((s, d) => s + (d.resolved || 0), 0);
  const net           = totalNew - totalResolved;

  const netColor  = net > 0 ? "text-rose"    : net < 0 ? "text-emerald"    : "text-text-2";
  const iconBg    = net > 0 ? "bg-rose/10"   : net < 0 ? "bg-emerald/10"   : "bg-accent/10";
  const iconColor = net > 0 ? "text-rose"    : net < 0 ? "text-emerald"    : "text-accent-2";
  const NetIcon   = net > 0 ? TrendingUp     : net < 0 ? TrendingDown      : Minus;

  const VW = 320, VH = 100;
  const pt = 8, pr = 8, pb = 20, pl = 8;
  const PW = VW - pl - pr;
  const PH = VH - pt - pb;

  const n        = days.length;
  const maxVal   = Math.max(1, ...days.map(d => Math.max(d.new || 0, d.resolved || 0)));
  const groupW   = n <= 0 ? 36 : Math.max(16, Math.min(40, Math.floor((PW - (n - 1) * 8) / n)));
  const bw       = Math.floor((groupW - 2) / 2);
  const groupGap = n > 1 ? (PW - groupW * n) / (n - 1) : 0;

  function handleMouseMove(e, i) {
    setHover(i);
    setTooltip({ idx: i, x: e.clientX, y: e.clientY });
  }
  function handleMouseLeave() {
    setHover(null);
    setTooltip(null);
  }

  return (
    <div className="flex flex-col rounded-md border border-border bg-surface p-5">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className={`flex h-9 w-9 items-center justify-center rounded-md ${iconBg} ${iconColor}`}>
          <NetIcon size={18} />
        </div>
        <span className="text-xs text-text-3">Finding Churn</span>
      </div>

      {days.length === 0 ? (
        <>
          <div className="mt-3 text-sm font-medium text-text">Finding Churn</div>
          <div className="mt-2 text-xs text-text-3">No data in selected period.</div>
        </>
      ) : (
        <>
          {/* Hero metric — net drift */}
          <div className={`mt-3 text-3xl font-bold tabular-nums ${netColor}`}>
            {net > 0 ? "+" : ""}{net}
          </div>
          <div className="mt-0.5 text-xs text-text-3">Net drift this period</div>

          {/* New / Resolved secondary stats */}
          <div className="mt-3 flex items-center gap-4 text-xs">
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-full bg-rose/80" />
              <span className="text-text-3">{totalNew} new</span>
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2 w-2 rounded-full bg-emerald/80" />
              <span className="text-text-3">{totalResolved} resolved</span>
            </span>
          </div>

          {/* Grouped bar chart */}
          <div className="relative mt-4" onMouseLeave={handleMouseLeave} onMouseOut={handleMouseLeave}>
            <svg
              viewBox={`0 0 ${VW} ${VH}`}
              className="w-full"
              style={{ width: "100%", height: "auto" }}
            >
              {/* Baseline */}
              <line
                x1={pl} x2={VW - pr} y1={pt + PH} y2={pt + PH}
                stroke="rgba(255,255,255,0.08)" strokeWidth={1}
              />

              {days.map((day, i) => {
                const gx    = pl + i * (groupW + groupGap);
                const newH  = Math.max(((day.new      || 0) / maxVal) * PH, day.new      > 0 ? 3 : 0);
                const resH  = Math.max(((day.resolved || 0) / maxVal) * PH, day.resolved > 0 ? 3 : 0);
                const isHov = hover === i;

                return (
                  <g
                    key={day.date || i}
                    onMouseMove={(e) => handleMouseMove(e, i)}
                    style={{ cursor: "crosshair" }}
                  >
                    {/* Hover bg */}
                    {isHov && (
                      <rect
                        x={gx - 2} y={pt}
                        width={groupW + 4} height={PH}
                        fill="rgba(255,255,255,0.04)" rx={2}
                      />
                    )}

                    {/* New bar (rose) */}
                    <rect
                      x={gx} y={pt + PH - newH}
                      width={bw} height={newH}
                      fill="#fb7185"
                      opacity={isHov ? 0.95 : 0.72}
                      rx={2}
                    />

                    {/* Resolved bar (emerald) */}
                    <rect
                      x={gx + bw + 2} y={pt + PH - resH}
                      width={bw} height={resH}
                      fill="#34d399"
                      opacity={isHov ? 0.95 : 0.72}
                      rx={2}
                    />

                    {/* Count labels on hover */}
                    {isHov && (day.new || 0) > 0 && (
                      <text
                        x={gx + bw / 2} y={pt + PH - newH - 4}
                        textAnchor="middle" fontSize={7.5} fontWeight="600"
                        fill="rgba(251,113,133,0.9)"
                      >
                        {day.new}
                      </text>
                    )}
                    {isHov && (day.resolved || 0) > 0 && (
                      <text
                        x={gx + bw + 2 + bw / 2} y={pt + PH - resH - 4}
                        textAnchor="middle" fontSize={7.5} fontWeight="600"
                        fill="rgba(52,211,153,0.9)"
                      >
                        {day.resolved}
                      </text>
                    )}

                    {/* Date label */}
                    <text
                      x={gx + groupW / 2} y={VH - 4}
                      textAnchor="middle" fontSize={7.5}
                      fill={isHov ? "rgba(255,255,255,0.55)" : "rgba(255,255,255,0.28)"}
                    >
                      {day.date ? day.date.slice(5) : ""}
                    </text>

                    {/* Transparent wide hit area */}
                    <rect
                      x={gx - Math.min(groupGap / 2, 4)} y={pt}
                      width={groupW + Math.min(groupGap, 8)} height={PH + pb}
                      fill="transparent"
                    />
                  </g>
                );
              })}

            </svg>

            {/* Legend — HTML row, not inside SVG to avoid viewBox clipping */}
            <div className="mt-1.5 flex items-center gap-3">
              <span className="inline-flex items-center gap-1.5 text-[11px] text-text-3">
                <span className="inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: "#fb7185", opacity: 0.85 }} />
                new
              </span>
              <span className="inline-flex items-center gap-1.5 text-[11px] text-text-3">
                <span className="inline-block h-2 w-2 rounded-sm" style={{ backgroundColor: "#34d399", opacity: 0.85 }} />
                resolved
              </span>
            </div>

            {/* Tooltip rendered inside the hover zone so it's governed by onMouseLeave */}
            <ChurnTooltip tooltip={tooltip} days={days} />
          </div>
        </>
      )}
    </div>
  );
}

export default FindingChurnChart;
