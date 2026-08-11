import React, { useState } from "react";
import { BarChart3 } from "lucide-react";
import { SeverityChipRow } from "../ui/SeverityBadge.jsx";

const COLOR = {
  critical: "#fb7185",
  high:     "#fbbf24",
  medium:   "#facc15",
  low:      "#22d3ee",
};
const SEVS = ["critical", "high", "medium", "low"];

const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
function fmtDate(s) {
  if (!s) return "";
  const [, m, d] = s.split("-");
  return `${MONTHS[parseInt(m, 10) - 1]} ${parseInt(d, 10)}`;
}

function buildSegments(day, plotH, maxTotal) {
  const segments = [];
  let bottom = plotH;
  for (const sev of SEVS) {
    const v = day[sev] || 0;
    if (!v) continue;
    const h = Math.max((v / maxTotal) * plotH, 2);
    bottom -= h;
    segments.push({ sev, y: bottom, h, isTop: segments.length === 0 });
  }
  return segments;
}

function SeverityTooltip({ tooltip, days }) {
  if (!tooltip) return null;
  const day   = days[tooltip.idx];
  const total = SEVS.reduce((s, k) => s + (day[k] || 0), 0);
  const segs  = SEVS.filter(s => (day[s] || 0) > 0);

  const tipW  = 168;
  const tipH  = 130;
  const raw   = tooltip.x + 14;
  const left  = Math.min(raw, (typeof window !== "undefined" ? window.innerWidth : 1200) - tipW - 12);
  const rawTop = tooltip.y - 16;
  const top   = Math.max(8, Math.min(rawTop, (typeof window !== "undefined" ? window.innerHeight : 800) - tipH - 8));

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
      {/* Date + total */}
      <div className="flex items-center justify-between mb-2">
        <span className="text-[11px] font-semibold text-text">{fmtDate(day.date)}</span>
        <span className="text-[10px] text-text-3">{total} total</span>
      </div>

      {/* Severity rows */}
      <div className="space-y-1.5">
        {segs.map(sev => {
          const val = day[sev] || 0;
          const pct = total > 0 ? Math.round((val / total) * 100) : 0;
          return (
            <div key={sev} className="flex items-center gap-2">
              <span
                className="inline-block h-2 w-2 rounded-sm shrink-0"
                style={{ backgroundColor: COLOR[sev] }}
              />
              <span className="flex-1 text-[11px] capitalize text-text-2">{sev}</span>
              <span className="text-[11px] font-medium text-text tabular-nums">{val}</span>
              <span className="w-8 text-right text-[10px] text-text-3 tabular-nums">{pct}%</span>
            </div>
          );
        })}
      </div>

      {/* Divider + analysis line */}
      {total > 0 && (
        <>
          <div className="my-2 border-t border-border" />
          <p className="text-[10px] text-text-3 leading-snug">
            {day.critical > 0
              ? `${day.critical} critical finding${day.critical > 1 ? "s" : ""} need immediate attention`
              : day.high > 0
              ? `${day.high} high-severity finding${day.high > 1 ? "s" : ""} detected`
              : `${total} low-priority finding${total > 1 ? "s" : ""} — monitor trend`}
          </p>
        </>
      )}
    </div>
  );
}

/**
 * Tier-2 widget: SVG stacked bar chart — severity breakdown per day.
 * Rich HTML tooltip on hover with per-severity counts, %, and analysis context.
 *
 * @param {{ data: object[] | null, periodDays: number }} props
 */
export function SeverityTrendChart({ data, periodDays = 7 }) {
  const [hover,   setHover]   = useState(null);
  const [tooltip, setTooltip] = useState(null); // { idx, x, y }

  const days = data || [];
  const n    = days.length;

  const maxTotal = Math.max(
    1,
    ...days.map(d => SEVS.reduce((s, k) => s + (d[k] || 0), 0)),
  );
  const totals = SEVS.reduce((acc, k) => {
    acc[k] = days.reduce((s, d) => s + (d[k] || 0), 0);
    return acc;
  }, {});

  const VW = 320, VH = 140;
  const pt = 10, pr = 8, pb = 22, pl = 32;
  const PW = VW - pl - pr;
  const PH = VH - pt - pb;

  const barW   = n <= 0 ? 24 : Math.max(8, Math.min(24, Math.floor((PW - (n - 1) * 5) / n)));
  const gap    = n > 1 ? (PW - barW * n) / (n - 1) : 0;
  const yTicks = [0, Math.round(maxTotal / 2), maxTotal];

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
      <div className="flex items-center justify-between">
        <div className="flex h-9 w-9 items-center justify-center rounded-md bg-accent/10 text-accent-2">
          <BarChart3 size={18} />
        </div>
        <span className="text-xs text-text-3">Last {periodDays}d</span>
      </div>

      <div className="mt-3 text-sm font-medium text-text">Severity Trend</div>
      <div className="mt-0.5 text-xs text-text-3">Findings detected per day, by severity</div>

      {n === 0 ? (
        <p className="mt-4 text-xs text-text-3">No analysis data in this period.</p>
      ) : (
        <>
          <div className="relative mt-4" onMouseLeave={handleMouseLeave} onMouseOut={handleMouseLeave}>
            <svg
              viewBox={`0 0 ${VW} ${VH}`}
              className="w-full"
              style={{ width: "100%", height: "auto" }}
            >
              {/* Y-axis gridlines + labels */}
              {yTicks.map(tick => {
                const y = pt + PH - (tick / maxTotal) * PH;
                return (
                  <g key={tick}>
                    <line
                      x1={pl} x2={VW - pr} y1={y} y2={y}
                      stroke="rgba(255,255,255,0.06)"
                      strokeWidth={tick === 0 ? 1.5 : 1}
                    />
                    <text x={pl - 4} y={y + 3.5} textAnchor="end" fontSize={8} fill="rgba(255,255,255,0.28)">
                      {tick}
                    </text>
                  </g>
                );
              })}

              {/* Bar groups */}
              {days.map((day, i) => {
                const bx    = pl + i * (barW + gap);
                const segs  = buildSegments(day, PH, maxTotal);
                const isHov = hover === i;
                const total = SEVS.reduce((s, k) => s + (day[k] || 0), 0);

                return (
                  <g
                    key={day.date || i}
                    onMouseMove={(e) => handleMouseMove(e, i)}
                    style={{ cursor: "crosshair" }}
                  >
                    {/* Hover highlight column */}
                    {isHov && (
                      <rect
                        x={bx - 2} y={pt}
                        width={barW + 4} height={PH}
                        fill="rgba(255,255,255,0.05)" rx={2}
                      />
                    )}

                    {/* Stacked segments */}
                    {segs.map(({ sev, y, h, isTop }) => (
                      <rect
                        key={sev}
                        x={bx} y={pt + y}
                        width={barW} height={h}
                        fill={COLOR[sev]}
                        opacity={isHov ? 1 : 0.82}
                        rx={isTop ? 2 : 0}
                      />
                    ))}

                    {/* Total count badge above bar */}
                    {(isHov || n === 1) && total > 0 && (
                      <text
                        x={bx + barW / 2}
                        y={pt + PH - (total / maxTotal) * PH - 5}
                        textAnchor="middle"
                        fontSize={8}
                        fontWeight="600"
                        fill="rgba(255,255,255,0.65)"
                      >
                        {total}
                      </text>
                    )}

                    {/* X-axis date label */}
                    <text
                      x={bx + barW / 2} y={VH - 5}
                      textAnchor="middle" fontSize={7.5}
                      fill={isHov ? "rgba(255,255,255,0.55)" : "rgba(255,255,255,0.28)"}
                    >
                      {day.date ? day.date.slice(5) : ""}
                    </text>

                    {/* Invisible wide hit target */}
                    <rect
                      x={bx - Math.min(gap / 2, 4)} y={pt}
                      width={barW + Math.min(gap, 8)} height={PH + pb}
                      fill="transparent"
                    />
                  </g>
                );
              })}
            </svg>
            {/* Tooltip inside hover zone so onMouseLeave dismisses it */}
            <SeverityTooltip tooltip={tooltip} days={days} />
          </div>

          <div className="mt-2">
            <SeverityChipRow counts={totals} />
          </div>
        </>
      )}
    </div>
  );
}

export default SeverityTrendChart;
