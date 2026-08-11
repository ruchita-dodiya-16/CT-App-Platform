import React from "react";
import { useNavigate } from "react-router-dom";
import { Shield, TrendingUp, TrendingDown, Minus } from "lucide-react";
import { SeverityBadge } from "../ui/SeverityBadge.jsx";

/**
 * Tier-1 widget: Organisation risk score with delta and top contributors.
 *
 * @param {{
 *   data: { score: number, delta: number, contributors: object[] } | null,
 * }} props
 */
export function RiskScoreCard({ data }) {
  const nav = useNavigate();
  if (!data) return null;

  const { score, delta, contributors = [] } = data;

  const scoreColor =
    score >= 70 ? "text-rose"
    : score >= 40 ? "text-amber"
    : "text-emerald";

  const DeltaIcon = delta > 0 ? TrendingUp : delta < 0 ? TrendingDown : Minus;
  const deltaColor = delta > 0 ? "text-rose" : delta < 0 ? "text-emerald" : "text-text-3";

  return (
    <button
      onClick={() => nav("/governance")}
      className="group flex flex-col rounded-md border border-border bg-surface p-5 text-left transition-colors hover:border-border-hover"
    >
      <div className="flex items-center justify-between">
        <div className="flex h-9 w-9 items-center justify-center rounded-md bg-rose/10 text-rose">
          <Shield size={18} />
        </div>
        <span className="text-xs text-text-3 group-hover:text-text-2">Governance →</span>
      </div>

      <div className={`mt-4 text-4xl font-bold ${scoreColor}`}>{score}</div>
      <div className="mt-0.5 flex items-center gap-1.5 text-xs">
        <DeltaIcon size={12} className={deltaColor} />
        <span className={deltaColor}>
          {delta > 0 ? "+" : ""}{delta} vs last period
        </span>
      </div>
      <div className="mt-1 text-xs text-text-3">Executive Risk Score (0–100)</div>

      {contributors.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1">
          {contributors.map((c, i) => (
            <SeverityBadge key={i} severity={c.severity} count={c.count} />
          ))}
        </div>
      )}
    </button>
  );
}

export default RiskScoreCard;
