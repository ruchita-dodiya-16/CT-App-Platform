import React from "react";
import { useNavigate } from "react-router-dom";
import { ShieldAlert } from "lucide-react";

const GATE_ROWS = [
  { key: "blocked", label: "Blocked",  color: "text-rose",    bg: "bg-rose/10",    border: "border-rose/25" },
  { key: "at_risk", label: "At Risk",  color: "text-amber",   bg: "bg-amber/10",   border: "border-amber/25" },
  { key: "ready",   label: "Ready",    color: "text-emerald", bg: "bg-emerald/10", border: "border-emerald/25" },
];

/**
 * Tier-1 widget: Release gate status — blocked / at-risk / ready project counts.
 *
 * @param {{ data: { blocked: number, at_risk: number, ready: number, blockers: object[] } | null }} props
 */
export function ReleaseGateCard({ data }) {
  const nav = useNavigate();
  if (!data) return null;

  const { blocked, at_risk, ready, blockers = [] } = data;

  return (
    <div className="flex flex-col rounded-md border border-border bg-surface p-5">
      <div className="flex items-center justify-between">
        <div className="flex h-9 w-9 items-center justify-center rounded-md bg-violet/10 text-violet">
          <ShieldAlert size={18} />
        </div>
        <span className="text-xs font-medium text-text-3">Release Gate</span>
      </div>

      <div className="mt-4 grid grid-cols-3 gap-2">
        {GATE_ROWS.map(({ key, label, color, bg, border }) => (
          <div
            key={key}
            className={`flex flex-col items-center rounded-sm border ${border} ${bg} py-2`}
          >
            <span className={`text-2xl font-bold ${color}`}>
              {data[key] ?? 0}
            </span>
            <span className="text-[10px] text-text-3">{label}</span>
          </div>
        ))}
      </div>

      {blocked > 0 && (
        <div className="mt-3 space-y-1">
          {blockers.slice(0, 3).map((b, i) => (
            <button
              key={i}
              onClick={() => nav(`/projects/${b.project_id}`)}
              className="w-full truncate rounded-sm border border-rose/20 bg-rose/5 px-2.5 py-1 text-left text-[11px] text-rose hover:border-rose/40"
            >
              {b.project_name} — {b.reason}
            </button>
          ))}
          {blockers.length > 3 && (
            <p className="text-[10px] text-text-3">+{blockers.length - 3} more blockers</p>
          )}
        </div>
      )}
    </div>
  );
}

export default ReleaseGateCard;
