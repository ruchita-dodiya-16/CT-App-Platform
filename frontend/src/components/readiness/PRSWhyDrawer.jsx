import React from "react";
import { X } from "lucide-react";

function presentationText(item) {
  if (typeof item === "string") return item;
  return item?.human_label || item?.code || "";
}

export default function PRSWhyDrawer({ open, onClose, change, presentation, loading }) {
  const summary = presentation?.summary || presentation?.evidence_summary_human;
  const topDrivers = (presentation?.top_drivers || []).map(presentationText).filter(Boolean);
  const improvementActions = (presentation?.improvement_actions || []).map(presentationText).filter(Boolean);
  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40">
      <div className="h-full w-full max-w-xl overflow-y-auto border-l border-border bg-bg p-6 shadow-xl">
        <div className="mb-4 flex items-start justify-between gap-4">
          <div>
            <div className="text-xs font-semibold uppercase tracking-wider text-text-3">Why this score</div>
            <div className="mt-1 text-lg font-semibold text-text">
              {change?.pr_number ? `PR #${change.pr_number}` : (change?.branch || "Readiness detail")}
            </div>
          </div>
          <button onClick={onClose} className="rounded p-2 text-text-3 hover:bg-surface-2 hover:text-text">
            <X size={16} />
          </button>
        </div>

        {loading ? (
          <div className="space-y-3">
            <div className="h-6 animate-pulse rounded bg-surface-2" />
            <div className="h-20 animate-pulse rounded bg-surface-2" />
            <div className="h-20 animate-pulse rounded bg-surface-2" />
          </div>
        ) : (
          <div className="space-y-5">
            <section className="rounded-md border border-border bg-surface p-4">
              <div className="text-sm font-semibold text-text">{presentation?.headline || "Readiness summary"}</div>
              <p className="mt-2 text-sm leading-6 text-text-2">
                {summary || "No explanation available."}
              </p>
            </section>

            <section className="rounded-md border border-border bg-surface p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-text-3">Gate rationale</div>
              <p className="mt-2 text-sm leading-6 text-text-2">
                {presentation?.gate_rationale || presentation?.gate_recommendation || "Needs review"}
              </p>
            </section>

            <section className="rounded-md border border-border bg-surface p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-text-3">Top drivers</div>
              <ul className="mt-2 space-y-2 text-sm text-text-2">
                {topDrivers.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>

            <section className="rounded-md border border-border bg-surface p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-text-3">What to improve</div>
              <ul className="mt-2 space-y-2 text-sm text-text-2">
                {improvementActions.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
