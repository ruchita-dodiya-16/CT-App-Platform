import React from "react";
import { useNavigate } from "react-router-dom";
import { AlertCircle, Clock } from "lucide-react";
import { SeverityBadge } from "../ui/SeverityBadge.jsx";

/**
 * Tier-1 widget: Top 5 attention items ranked by severity + age.
 *
 * @param {{ data: object[] | null }} props
 */
export function AttentionQueue({ data }) {
  const nav = useNavigate();
  if (!data || data.length === 0) {
    return (
      <div className="flex flex-col rounded-md border border-border bg-surface p-5">
        <div className="flex h-9 w-9 items-center justify-center rounded-md bg-rose/10 text-rose">
          <AlertCircle size={18} />
        </div>
        <div className="mt-4 text-sm font-medium text-text">Attention Queue</div>
        <div className="mt-2 text-xs text-emerald">Nothing requires immediate attention.</div>
      </div>
    );
  }

  return (
    <div className="flex flex-col rounded-md border border-border bg-surface p-5">
      <div className="flex items-center justify-between">
        <div className="flex h-9 w-9 items-center justify-center rounded-md bg-rose/10 text-rose">
          <AlertCircle size={18} />
        </div>
        <span className="text-xs font-medium text-text-3">Attention Now</span>
      </div>

      <div className="mt-4 space-y-2">
        {data.map((item, i) => (
          <button
            key={i}
            onClick={() => nav(`/projects/${item.project_id}`)}
            className="group flex w-full items-center gap-2.5 rounded-sm border border-border bg-surface-2/30 px-3 py-2 text-left transition-colors hover:border-border-hover"
          >
            <SeverityBadge severity={item.severity} />
            <div className="min-w-0 flex-1">
              <div className="truncate text-xs font-medium text-text">
                {item.project_name}
              </div>
              <div className="truncate text-[10px] text-text-3">
                {item.pr_title}
              </div>
            </div>
            <span className="flex shrink-0 items-center gap-0.5 text-[10px] text-text-3">
              <Clock size={9} />
              {item.age_hours}h
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

export default AttentionQueue;
